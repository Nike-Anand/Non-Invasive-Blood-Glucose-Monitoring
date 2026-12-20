import argparse
import json
import math
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

import joblib
import jsonschema
import numpy as np
import torch
import sklearn

from ml.config import (
    ATTENTION_HIDDEN_DIM,
    CONV_CHANNELS_1,
    CONV_CHANNELS_2,
    DEFAULT_ARTIFACTS_DIR,
    DEFAULT_MODEL_VERSION,
    FEATURE_CHANNELS,
    GLUCOSE_MAX,
    GLUCOSE_MIN,
    KERNEL_SIZE,
    LOW_QUALITY_THRESHOLD,
    ML_INPUT_SCHEMA_PATH,
    ML_OUTPUT_SCHEMA_PATH,
)
from ml.models import HybridAttentionRegressor
from ml.preprocessing import ChannelScaler, load_preprocessing


class InferenceError(RuntimeError):
    pass


MODEL_VERSION_PATTERN = re.compile(r"^v[0-9]+\.[0-9]+\.[0-9]+$")
ARTIFACT_SKLEARN_VERSION = "1.4.1.post1"


def validate_sklearn_runtime() -> None:
    runtime_version = getattr(sklearn, "__version__", None)
    if runtime_version != ARTIFACT_SKLEARN_VERSION:
        raise InferenceError(
            "scikit-learn runtime version "
            f"{runtime_version or '<unknown>'} is incompatible with model artifacts "
            f"built with scikit-learn {ARTIFACT_SKLEARN_VERSION}"
        )


def _load_json(path: Path) -> dict:
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise InferenceError(f"model artifact must contain a JSON object: {path.name}")
    return value


def _validator(schema_path: Path):
    schema = _load_json(schema_path)
    return jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker())


def validate_ml_input(payload: dict) -> None:
    if not isinstance(payload, dict):
        raise InferenceError("ML input must be a JSON object")
    errors = sorted(_validator(ML_INPUT_SCHEMA_PATH).iter_errors(payload), key=lambda item: list(item.absolute_path))
    if errors:
        first = errors[0]
        location = "/".join(str(part) for part in first.absolute_path) or "<root>"
        raise InferenceError(f"invalid ML input at {location}: {first.message}")
    if len(set(payload["reading_ids"])) != 60:
        raise InferenceError("ML input must contain 60 unique reading IDs")
    if any(set(row) != set(FEATURE_CHANNELS) for row in payload["features"]):
        raise InferenceError("ML input feature columns do not match the predictor allowlist")
    try:
        if any(
            not math.isfinite(row[channel])
            for row in payload["features"]
            for channel in FEATURE_CHANNELS
        ):
            raise InferenceError("ML input features must contain only finite numbers")
    except (OverflowError, TypeError, ValueError) as exc:
        raise InferenceError("ML input features must contain only finite numbers") from exc

    try:
        start = _parse_timestamp(payload["window_start"])
        end = _parse_timestamp(payload["window_end"])
    except (TypeError, ValueError) as exc:
        raise InferenceError("ML window timestamps must be valid UTC date-times") from exc
    if end - start != timedelta(seconds=5 * 59):
        raise InferenceError("ML window must span exactly 295 seconds")
    for field, timestamp in (("window_start", start), ("window_end", end)):
        canonical = timestamp.isoformat(timespec="microseconds").replace(
            "+00:00",
            "Z",
        )
        if payload[field] != canonical:
            raise InferenceError(f"{field} must use canonical UTC microsecond format")


def validate_ml_output(payload: dict) -> None:
    errors = sorted(_validator(ML_OUTPUT_SCHEMA_PATH).iter_errors(payload), key=lambda item: list(item.absolute_path))
    if errors:
        first = errors[0]
        location = "/".join(str(part) for part in first.absolute_path) or "<root>"
        raise InferenceError(f"invalid ML output at {location}: {first.message}")


def _parse_timestamp(value: str) -> datetime:
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timestamp must include a timezone")
    if parsed.utcoffset().total_seconds() != 0:
        raise ValueError("timestamp must be UTC")
    return parsed


def build_error_prediction(payload: dict, model_version: str) -> dict:
    if not MODEL_VERSION_PATTERN.fullmatch(model_version):
        raise InferenceError("configured model version is invalid")
    validate_ml_input(payload)
    quality = int(round(sum(row["signal_quality"] for row in payload["features"]) / 60))
    result = {
        "prediction_id": f"pred-{model_version}-{payload['window_id']}",
        "timestamp": payload["window_end"],
        "window_id": payload["window_id"],
        "reading_ids": list(payload["reading_ids"]),
        "estimated_glucose_mg_dl": None,
        "model_version": model_version,
        "input_quality": max(0, min(100, quality)),
        "prediction_status": "error",
        "synthetic_data_indicator": "SIMULATED_ESTIMATE",
    }
    validate_ml_output(result)
    return result


class GlucosePredictor:
    def __init__(
        self,
        preprocessing: ChannelScaler,
        model: HybridAttentionRegressor,
        random_forest,
        model_version: str,
        device: str = "cpu",
    ) -> None:
        self.preprocessing = preprocessing
        self.model = model
        self.random_forest = random_forest
        self.model_version = model_version
        self.device = torch.device(device)
        self.model.to(self.device)
        self.model.eval()

    @classmethod
    def from_artifacts(
        cls,
        version: str = DEFAULT_MODEL_VERSION,
        artifacts_dir: Path = DEFAULT_ARTIFACTS_DIR,
        device: str = "cpu",
    ) -> "GlucosePredictor":
        if not isinstance(version, str) or not MODEL_VERSION_PATTERN.fullmatch(version):
            raise InferenceError("configured model version is invalid")
        validate_sklearn_runtime()
        artifact_path = Path(artifacts_dir) / version
        manifest_path = artifact_path / "manifest.json"
        if not manifest_path.exists():
            raise InferenceError(f"model artifacts unavailable for version {version}")
        try:
            manifest = _load_json(manifest_path)
            if manifest.get("model_version") != version:
                raise InferenceError("model artifact version does not match the requested version")
            preprocessing_manifest = manifest["preprocessing"]
            window_config = manifest["window_config"]
            architecture = manifest["architectures"]["cnn_attention_random_forest"]
            artifacts = manifest["artifacts"]
            if (
                architecture["input_channels"] != len(FEATURE_CHANNELS)
                or architecture["input_window"] != 60
                or architecture["attention_output_dim"]
                != architecture["conv_channels"][1]
                or manifest["random_forest"]["hybrid_input_dim"]
                != architecture["conv_channels"][1]
                or preprocessing_manifest["feature_channels"]
                != list(FEATURE_CHANNELS)
                or preprocessing_manifest["window_size"] != 60
                or preprocessing_manifest["sampling_interval_seconds"] != 5
                or window_config["window_size"] != 60
                or window_config["sampling_interval_seconds"] != 5
            ):
                raise InferenceError("model artifact dimensions do not match the inference contract")
            artifact_files = {}
            for name in ("preprocessing", "hybrid_encoder", "hybrid_random_forest"):
                artifact_name = artifacts[name]
                if (
                    not isinstance(artifact_name, str)
                    or not artifact_name
                    or Path(artifact_name).is_absolute()
                    or len(Path(artifact_name).parts) != 1
                    or artifact_name in {".", ".."}
                ):
                    raise InferenceError(
                        f"model artifact path is invalid for {name}"
                    )
                artifact_files[name] = artifact_path / artifact_name
            missing = [path.name for path in artifact_files.values() if not path.is_file()]
            if missing:
                raise InferenceError(
                    f"model artifacts unavailable for version {version}: {', '.join(missing)}"
                )
            preprocessing = load_preprocessing(artifact_files["preprocessing"])
            if (
                preprocessing.channels != tuple(FEATURE_CHANNELS)
                or preprocessing.mean.shape != (len(FEATURE_CHANNELS),)
                or preprocessing.std.shape != (len(FEATURE_CHANNELS),)
                or not np.isfinite(preprocessing.mean).all()
                or not np.isfinite(preprocessing.std).all()
                or (preprocessing.std <= 0).any()
                or not np.isfinite(preprocessing.target_mean)
                or not np.isfinite(preprocessing.target_std)
                or preprocessing.target_std <= 0
            ):
                raise InferenceError(
                    "preprocessing artifact values do not match the inference contract"
                )
            model = HybridAttentionRegressor(
                input_channels=len(FEATURE_CHANNELS),
                channels_1=int(architecture["conv_channels"][0]),
                channels_2=int(architecture["conv_channels"][1]),
                attention_hidden_dim=int(architecture["attention_hidden_dim"]),
                kernel_size=int(architecture["kernel_size"]),
                dropout=float(architecture["dropout"]),
            )
            state_dict = torch.load(
                artifact_files["hybrid_encoder"],
                map_location="cpu",
                weights_only=True,
            )
            model.load_state_dict(state_dict)
            random_forest = joblib.load(artifact_files["hybrid_random_forest"])
            expected_features = int(manifest["random_forest"]["hybrid_input_dim"])
            if getattr(random_forest, "n_features_in_", None) != expected_features:
                raise InferenceError("random forest feature count does not match the model manifest")
        except InferenceError:
            raise
        except (KeyError, OSError, TypeError, ValueError, RuntimeError, EOFError) as exc:
            raise InferenceError(f"model artifacts are incompatible for version {version}") from exc
        return cls(
            preprocessing=preprocessing,
            model=model,
            random_forest=random_forest,
            model_version=manifest["model_version"],
            device=device,
        )

    def _window_matrix(self, payload: dict) -> tuple[np.ndarray, int]:
        validate_ml_input(payload)
        features = payload["features"]
        matrix = np.asarray(
            [[float(row[channel]) for row in features] for channel in FEATURE_CHANNELS],
            dtype=np.float32,
        )
        if matrix.shape != (len(FEATURE_CHANNELS), 60):
            raise InferenceError(f"unexpected input tensor shape {matrix.shape}")
        quality_values = [float(row["signal_quality"]) for row in features]
        input_quality = int(round(float(np.mean(quality_values))))
        input_quality = max(0, min(100, input_quality))
        return matrix, input_quality

    def predict(self, payload: dict) -> dict:
        matrix, input_quality = self._window_matrix(payload)
        try:
            scaled = self.preprocessing.transform(matrix)
            tensor = torch.from_numpy(scaled).unsqueeze(0).to(self.device)
            self.model.eval()
            with torch.no_grad():
                context, _ = self.model.encode(tensor)
            estimate = float(self.random_forest.predict(context.detach().cpu().numpy())[0])
        except Exception as exc:
            raise InferenceError(f"model inference failed: {exc}") from exc
        if not np.isfinite(estimate):
            raise InferenceError("model returned a non-finite estimate")
        estimate = float(np.clip(estimate, GLUCOSE_MIN, GLUCOSE_MAX))
        status = "ok" if input_quality >= LOW_QUALITY_THRESHOLD else "low_quality"
        output = {
            "prediction_id": f"pred-{self.model_version}-{payload['window_id']}",
            "timestamp": payload["window_end"],
            "window_id": payload["window_id"],
            "reading_ids": list(payload["reading_ids"]),
            "estimated_glucose_mg_dl": round(estimate, 3),
            "model_version": self.model_version,
            "input_quality": input_quality,
            "prediction_status": status,
            "synthetic_data_indicator": "SIMULATED_ESTIMATE",
        }
        validate_ml_output(output)
        return output

    def predict_safe(self, payload: dict) -> dict:
        validate_ml_input(payload)
        try:
            return self.predict(payload)
        except InferenceError:
            return build_error_prediction(payload, self.model_version)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run hybrid glucose inference on an ML input window")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--version", default=DEFAULT_MODEL_VERSION)
    parser.add_argument("--artifacts-dir", type=Path, default=DEFAULT_ARTIFACTS_DIR)
    parser.add_argument("--device", default="cpu")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    payload = _load_json(args.input)
    try:
        predictor = GlucosePredictor.from_artifacts(
            version=args.version,
            artifacts_dir=args.artifacts_dir,
            device=args.device,
        )
        result = predictor.predict_safe(payload)
    except InferenceError as exc:
        try:
            result = build_error_prediction(payload, args.version)
        except InferenceError:
            print(f"inference failed: {exc}", file=sys.stderr)
            sys.exit(2)
    text = json.dumps(result, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    print(text)
    if result.get("prediction_status") == "error":
        sys.exit(2)


if __name__ == "__main__":
    main()
