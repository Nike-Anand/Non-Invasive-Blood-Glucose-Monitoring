import argparse
import json
import sys
from pathlib import Path

import joblib
import jsonschema
import numpy as np
import torch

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


def _load_json(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _validator(schema_path: Path):
    schema = _load_json(schema_path)
    return jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker())


def validate_ml_input(payload: dict) -> None:
    errors = sorted(_validator(ML_INPUT_SCHEMA_PATH).iter_errors(payload), key=lambda item: list(item.absolute_path))
    if errors:
        first = errors[0]
        location = "/".join(str(part) for part in first.absolute_path) or "<root>"
        raise InferenceError(f"invalid ML input at {location}: {first.message}")
    feature_keys = set(payload["features"][0].keys())
    if feature_keys != set(FEATURE_CHANNELS):
        raise InferenceError("ML input feature columns do not match the predictor allowlist")


def validate_ml_output(payload: dict) -> None:
    errors = sorted(_validator(ML_OUTPUT_SCHEMA_PATH).iter_errors(payload), key=lambda item: list(item.absolute_path))
    if errors:
        first = errors[0]
        location = "/".join(str(part) for part in first.absolute_path) or "<root>"
        raise InferenceError(f"invalid ML output at {location}: {first.message}")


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
        artifact_path = Path(artifacts_dir) / version
        manifest_path = artifact_path / "manifest.json"
        if not manifest_path.exists():
            raise InferenceError(f"model artifacts unavailable for version {version}")
        manifest = _load_json(manifest_path)
        architecture = manifest["architectures"]["cnn_attention_random_forest"]
        preprocessing = load_preprocessing(artifact_path / manifest["artifacts"]["preprocessing"])
        model = HybridAttentionRegressor(
            input_channels=len(FEATURE_CHANNELS),
            channels_1=int(architecture["conv_channels"][0]),
            channels_2=int(architecture["conv_channels"][1]),
            attention_hidden_dim=int(architecture["attention_hidden_dim"]),
            kernel_size=int(architecture["kernel_size"]),
            dropout=float(architecture["dropout"]),
        )
        state_dict = torch.load(
            artifact_path / manifest["artifacts"]["hybrid_encoder"],
            map_location="cpu",
            weights_only=True,
        )
        model.load_state_dict(state_dict)
        random_forest_path = artifact_path / manifest["artifacts"]["hybrid_random_forest"]
        if not random_forest_path.exists():
            raise InferenceError(f"model artifacts unavailable for version {version}")
        random_forest = joblib.load(random_forest_path)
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
        scaled = self.preprocessing.transform(matrix)
        tensor = torch.from_numpy(scaled).unsqueeze(0).to(self.device)
        try:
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
            "prediction_id": f"pred-{payload['window_id']}",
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

    def predict_safe(self, payload) -> dict:
        try:
            return self.predict(payload)
        except InferenceError as exc:
            error_payload = {
                "prediction_status": "error",
                "error": str(exc),
                "synthetic_data_indicator": "SIMULATED_ESTIMATE",
            }
            if isinstance(payload, dict):
                if "window_id" in payload:
                    error_payload["window_id"] = payload["window_id"]
                if "reading_ids" in payload:
                    error_payload["reading_ids"] = payload["reading_ids"]
            return error_payload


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
        result = {
            "prediction_status": "error",
            "error": str(exc),
            "synthetic_data_indicator": "SIMULATED_ESTIMATE",
        }
    text = json.dumps(result, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    print(text)
    if result.get("prediction_status") == "error":
        sys.exit(2)


if __name__ == "__main__":
    main()
