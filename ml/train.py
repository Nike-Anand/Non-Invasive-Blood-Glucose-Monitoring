import argparse
import copy
import csv
import json
import random
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import torch
import torch.nn as nn

from ml.config import (
    ATTENTION_HIDDEN_DIM,
    CONV_CHANNELS_1,
    CONV_CHANNELS_2,
    DEFAULT_ARTIFACTS_DIR,
    DEFAULT_DATASET_DIR,
    DEFAULT_MODEL_VERSION,
    FEATURE_CHANNELS,
    KERNEL_SIZE,
    PREPROCESSING_VERSION,
    SAMPLING_INTERVAL_SECONDS,
    SYNTHETIC_DATA_DISCLAIMER,
    WINDOW_SIZE,
    WINDOW_STRIDE_EVAL,
    WINDOW_STRIDE_TRAIN,
)
from ml.data import (
    WindowDataset,
    build_windows_for_split,
    load_dataset,
    split_sessions,
)
from ml.features import extract_summary_features, summary_feature_names
from ml.metrics import grouped_metrics, regression_metrics
from ml.models import (
    CNNRegressor,
    HybridAttentionRegressor,
    build_random_forest,
    random_forest_parameters,
)
from ml.preprocessing import ChannelScaler, save_preprocessing

VERSION_PATTERN = re.compile(r"^v[0-9]+\.[0-9]+\.[0-9]+$")


@dataclass
class TrainingConfig:
    epochs: int = 80
    batch_size: int = 32
    learning_rate: float = 1e-3
    weight_decay: float = 1e-4
    patience: int = 12
    seed: int = 42
    device: str | None = None


def set_seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)
    torch.backends.cudnn.deterministic = True
    torch.backends.cudnn.benchmark = False


def resolve_device(preferred: str | None = None) -> torch.device:
    if preferred:
        return torch.device(preferred)
    return torch.device("cuda" if torch.cuda.is_available() else "cpu")


def _cpu_state_dict(model: nn.Module) -> dict[str, torch.Tensor]:
    return {key: value.detach().cpu().clone() for key, value in model.state_dict().items()}


def predict_torch_model(
    model: nn.Module,
    inputs: np.ndarray,
    device: torch.device,
    batch_size: int = 64,
    encode: bool = False,
) -> np.ndarray:
    model.eval()
    outputs: list[np.ndarray] = []
    with torch.no_grad():
        for start in range(0, len(inputs), batch_size):
            batch = torch.from_numpy(np.asarray(inputs[start : start + batch_size], dtype=np.float32)).to(device)
            if encode:
                context, _ = model.encode(batch)
                output = context
            else:
                output = model(batch)
            outputs.append(output.detach().cpu().numpy())
    stacked = np.concatenate(outputs, axis=0)
    if encode:
        return stacked.astype(np.float32)
    return stacked.reshape(-1).astype(np.float32)


def train_torch_model(
    model: nn.Module,
    train_x: np.ndarray,
    train_y_scaled: np.ndarray,
    val_x: np.ndarray,
    val_y_scaled: np.ndarray,
    config: TrainingConfig,
) -> tuple[nn.Module, dict]:
    device = resolve_device(config.device)
    model = model.to(device)
    optimizer = torch.optim.AdamW(
        model.parameters(),
        lr=config.learning_rate,
        weight_decay=config.weight_decay,
    )
    scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(
        optimizer,
        mode="min",
        factor=0.5,
        patience=4,
    )
    loss_fn = nn.MSELoss()

    train_x_tensor = torch.from_numpy(np.asarray(train_x, dtype=np.float32))
    train_y_tensor = torch.from_numpy(np.asarray(train_y_scaled, dtype=np.float32))
    val_x_array = np.asarray(val_x, dtype=np.float32)
    val_y_array = np.asarray(val_y_scaled, dtype=np.float32)

    best_val_mae = float("inf")
    best_epoch = 0
    best_state: dict[str, torch.Tensor] | None = None
    epochs_without_improvement = 0
    history: list[dict] = []

    for epoch in range(config.epochs):
        model.train()
        generator = torch.Generator().manual_seed(config.seed + epoch)
        permutation = torch.randperm(train_x_tensor.shape[0], generator=generator)
        epoch_losses: list[float] = []
        for start in range(0, train_x_tensor.shape[0], config.batch_size):
            indices = permutation[start : start + config.batch_size]
            batch_x = train_x_tensor[indices].to(device)
            batch_y = train_y_tensor[indices].to(device)
            optimizer.zero_grad()
            predictions = model(batch_x).reshape(-1)
            loss = loss_fn(predictions, batch_y)
            loss.backward()
            optimizer.step()
            epoch_losses.append(float(loss.detach().cpu().item()))

        val_predictions = predict_torch_model(
            model,
            val_x_array,
            device=device,
            batch_size=max(config.batch_size, 64),
        )
        val_mae = float(np.mean(np.abs(val_predictions - val_y_array)))
        scheduler.step(val_mae)
        history.append(
            {
                "epoch": epoch + 1,
                "train_mse": round(float(np.mean(epoch_losses)), 6),
                "val_mae_scaled": round(val_mae, 6),
                "learning_rate": round(float(optimizer.param_groups[0]["lr"]), 8),
            }
        )

        if val_mae < best_val_mae - 1e-6:
            best_val_mae = val_mae
            best_epoch = epoch + 1
            best_state = copy.deepcopy(_cpu_state_dict(model))
            epochs_without_improvement = 0
        else:
            epochs_without_improvement += 1
            if epochs_without_improvement >= config.patience:
                break

    if best_state is not None:
        model.load_state_dict(best_state)
    model.eval()
    return model, {
        "best_epoch": best_epoch,
        "best_val_mae_scaled": round(best_val_mae, 6),
        "epochs_run": len(history),
        "history": history,
    }


def _save_state_dict(model: nn.Module, path: Path) -> None:
    torch.save(_cpu_state_dict(model), path)


def _write_predictions(
    path: Path,
    datasets: dict[str, WindowDataset],
    predictions: dict[str, dict[str, np.ndarray]],
) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "model",
                "split",
                "session_id",
                "scenario",
                "window_id",
                "y_true",
                "y_pred",
            ]
        )
        for model_name, split_predictions in predictions.items():
            for split_name, values in split_predictions.items():
                dataset = datasets[split_name]
                for index in range(len(dataset)):
                    writer.writerow(
                        [
                            model_name,
                            split_name,
                            dataset.session_ids[index],
                            dataset.scenarios[index],
                            dataset.window_ids[index],
                            f"{float(dataset.targets[index]):.6f}",
                            f"{float(values[index]):.6f}",
                        ]
                    )


def train_pipeline(
    dataset_dir: Path = DEFAULT_DATASET_DIR,
    artifacts_dir: Path = DEFAULT_ARTIFACTS_DIR,
    model_version: str = DEFAULT_MODEL_VERSION,
    config: TrainingConfig | None = None,
    train_stride: int = WINDOW_STRIDE_TRAIN,
    eval_stride: int = WINDOW_STRIDE_EVAL,
) -> dict:
    if not VERSION_PATTERN.match(model_version):
        raise ValueError("model_version must match vMAJOR.MINOR.PATCH")
    config = config or TrainingConfig()
    dataset_dir = Path(dataset_dir)
    artifacts_dir = Path(artifacts_dir) / model_version
    artifacts_dir.mkdir(parents=True, exist_ok=True)

    readings, session_manifest, metadata = load_dataset(dataset_dir, validate=True)
    split = split_sessions(session_manifest)
    datasets = build_windows_for_split(
        readings,
        split,
        window_size=WINDOW_SIZE,
        train_stride=train_stride,
        eval_stride=eval_stride,
        interval_seconds=SAMPLING_INTERVAL_SECONDS,
    )
    train_dataset = datasets["train"]
    validation_dataset = datasets["validation"]
    test_dataset = datasets["test"]
    if any(dataset.is_empty() for dataset in datasets.values()):
        raise ValueError("train, validation, and test window sets must be non-empty")

    scaler = ChannelScaler.fit(train_dataset.windows, train_dataset.targets)
    save_preprocessing(
        scaler,
        artifacts_dir / "preprocessing.json",
        fit_session_ids=split.train,
        fit_window_count=len(train_dataset),
    )
    train_x = scaler.transform(train_dataset.windows)
    validation_x = scaler.transform(validation_dataset.windows)
    test_x = scaler.transform(test_dataset.windows)
    train_y_scaled = scaler.transform_target(train_dataset.targets)
    validation_y_scaled = scaler.transform_target(validation_dataset.targets)
    test_y_scaled = scaler.transform_target(test_dataset.targets)

    device = resolve_device(config.device)

    set_seed(config.seed)
    cnn_model = CNNRegressor(
        input_channels=len(FEATURE_CHANNELS),
        channels_1=CONV_CHANNELS_1,
        channels_2=CONV_CHANNELS_2,
        kernel_size=KERNEL_SIZE,
    )
    cnn_model, cnn_training = train_torch_model(
        cnn_model,
        train_x,
        train_y_scaled,
        validation_x,
        validation_y_scaled,
        config,
    )
    cnn_validation_scaled = predict_torch_model(cnn_model, validation_x, device=device)
    cnn_test_scaled = predict_torch_model(cnn_model, test_x, device=device)
    cnn_validation_predictions = scaler.inverse_transform_target(cnn_validation_scaled)
    cnn_test_predictions = scaler.inverse_transform_target(cnn_test_scaled)
    _save_state_dict(cnn_model, artifacts_dir / "cnn_regression.pt")

    rf_baseline = build_random_forest(seed=config.seed)
    rf_baseline.fit(extract_summary_features(train_dataset.windows), train_dataset.targets)
    rf_validation_predictions = rf_baseline.predict(extract_summary_features(validation_dataset.windows))
    rf_test_predictions = rf_baseline.predict(extract_summary_features(test_dataset.windows))
    joblib.dump(rf_baseline, artifacts_dir / "random_forest_baseline.joblib", compress=3)

    set_seed(config.seed)
    hybrid_model = HybridAttentionRegressor(
        input_channels=len(FEATURE_CHANNELS),
        channels_1=CONV_CHANNELS_1,
        channels_2=CONV_CHANNELS_2,
        attention_hidden_dim=ATTENTION_HIDDEN_DIM,
        kernel_size=KERNEL_SIZE,
    )
    hybrid_model, hybrid_training = train_torch_model(
        hybrid_model,
        train_x,
        train_y_scaled,
        validation_x,
        validation_y_scaled,
        config,
    )
    _save_state_dict(hybrid_model, artifacts_dir / "hybrid_encoder.pt")
    hybrid_train_features = predict_torch_model(hybrid_model, train_x, device=device, encode=True)
    hybrid_validation_features = predict_torch_model(
        hybrid_model, validation_x, device=device, encode=True
    )
    hybrid_test_features = predict_torch_model(hybrid_model, test_x, device=device, encode=True)
    rf_hybrid = build_random_forest(seed=config.seed)
    rf_hybrid.fit(hybrid_train_features, train_dataset.targets)
    hybrid_validation_predictions = rf_hybrid.predict(hybrid_validation_features)
    hybrid_test_predictions = rf_hybrid.predict(hybrid_test_features)
    joblib.dump(rf_hybrid, artifacts_dir / "hybrid_random_forest.joblib", compress=3)

    model_predictions = {
        "cnn_regression": {
            "validation": np.asarray(cnn_validation_predictions, dtype=np.float64),
            "test": np.asarray(cnn_test_predictions, dtype=np.float64),
        },
        "random_forest_baseline": {
            "validation": np.asarray(rf_validation_predictions, dtype=np.float64),
            "test": np.asarray(rf_test_predictions, dtype=np.float64),
        },
        "cnn_attention_random_forest": {
            "validation": np.asarray(hybrid_validation_predictions, dtype=np.float64),
            "test": np.asarray(hybrid_test_predictions, dtype=np.float64),
        },
    }

    model_metrics: dict[str, dict] = {}
    for model_name, split_predictions in model_predictions.items():
        validation_metrics = regression_metrics(
            validation_dataset.targets, split_predictions["validation"]
        )
        test_metrics = regression_metrics(test_dataset.targets, split_predictions["test"])
        test_per_scenario = grouped_metrics(
            test_dataset.targets, split_predictions["test"], test_dataset.scenarios
        )
        test_per_session = grouped_metrics(
            test_dataset.targets, split_predictions["test"], test_dataset.session_ids
        )
        model_metrics[model_name] = {
            "validation": validation_metrics,
            "test": test_metrics,
            "test_per_scenario": test_per_scenario,
            "test_per_session": test_per_session,
        }

    metric_payload = {
        "model_version": model_version,
        "preprocessing_version": PREPROCESSING_VERSION,
        "held_out_test_session_ids": list(split.test),
        "validation_session_ids": list(split.validation),
        "train_session_ids": list(split.train),
        "synthetic_data_disclaimer": SYNTHETIC_DATA_DISCLAIMER,
        "models": model_metrics,
        "training": {
            "cnn_regression": {
                "best_epoch": cnn_training["best_epoch"],
                "epochs_run": cnn_training["epochs_run"],
                "best_val_mae_scaled": cnn_training["best_val_mae_scaled"],
            },
            "cnn_attention_random_forest": {
                "best_epoch": hybrid_training["best_epoch"],
                "epochs_run": hybrid_training["epochs_run"],
                "best_val_mae_scaled": hybrid_training["best_val_mae_scaled"],
            },
        },
    }
    (artifacts_dir / "metrics.json").write_text(
        json.dumps(metric_payload, indent=2), encoding="utf-8"
    )

    datasets = {
        "train": train_dataset,
        "validation": validation_dataset,
        "test": test_dataset,
    }
    _write_predictions(artifacts_dir / "predictions.csv", datasets, model_predictions)

    manifest = {
        "model_version": model_version,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "dataset_dir": str(dataset_dir),
        "generator_version": metadata.get("generator_version"),
        "dataset_metadata": metadata,
        "preprocessing": {
            "version": PREPROCESSING_VERSION,
            "file": "preprocessing.json",
            "feature_channels": list(FEATURE_CHANNELS),
            "window_size": WINDOW_SIZE,
            "sampling_interval_seconds": SAMPLING_INTERVAL_SECONDS,
            "normalization": "per-channel z-score fit on training sessions only",
            "fit_session_ids": list(split.train),
            "fit_window_count": len(train_dataset),
            "target_mean": float(scaler.target_mean),
            "target_std": float(scaler.target_std),
        },
        "split": {
            "train_session_ids": list(split.train),
            "validation_session_ids": list(split.validation),
            "test_session_ids": list(split.test),
        },
        "window_config": {
            "window_size": WINDOW_SIZE,
            "train_stride": train_stride,
            "eval_stride": eval_stride,
            "sampling_interval_seconds": SAMPLING_INTERVAL_SECONDS,
            "train_window_count": len(train_dataset),
            "validation_window_count": len(validation_dataset),
            "test_window_count": len(test_dataset),
        },
        "architectures": {
            "cnn_regression": cnn_model.architecture(),
            "cnn_attention_random_forest": hybrid_model.architecture(),
        },
        "random_forest": {
            "baseline_feature_names": summary_feature_names(),
            "baseline_feature_count": len(summary_feature_names()),
            "baseline_parameters": random_forest_parameters(seed=config.seed),
            "hybrid_input_dim": CONV_CHANNELS_2,
            "hybrid_parameters": random_forest_parameters(seed=config.seed),
        },
        "training_config": {
            "epochs": config.epochs,
            "batch_size": config.batch_size,
            "learning_rate": config.learning_rate,
            "weight_decay": config.weight_decay,
            "patience": config.patience,
            "seed": config.seed,
        },
        "artifacts": {
            "preprocessing": "preprocessing.json",
            "cnn_regression": "cnn_regression.pt",
            "random_forest_baseline": "random_forest_baseline.joblib",
            "hybrid_encoder": "hybrid_encoder.pt",
            "hybrid_random_forest": "hybrid_random_forest.joblib",
            "metrics": "metrics.json",
            "predictions": "predictions.csv",
        },
        "evaluation": {
            "metrics_file": "metrics.json",
            "held_out_test_session_ids": list(split.test),
            "test_metrics": {
                name: values["test"] for name, values in model_metrics.items()
            },
        },
        "synthetic_data_indicator": "SIMULATED_ESTIMATE",
        "synthetic_data_disclaimer": SYNTHETIC_DATA_DISCLAIMER,
    }
    (artifacts_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )
    return manifest


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Train baseline and hybrid glucose models")
    parser.add_argument("--dataset-dir", type=Path, default=DEFAULT_DATASET_DIR)
    parser.add_argument("--artifacts-dir", type=Path, default=DEFAULT_ARTIFACTS_DIR)
    parser.add_argument("--version", default=DEFAULT_MODEL_VERSION)
    parser.add_argument("--epochs", type=int, default=80)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--learning-rate", type=float, default=1e-3)
    parser.add_argument("--weight-decay", type=float, default=1e-4)
    parser.add_argument("--patience", type=int, default=12)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--device", default=None)
    parser.add_argument("--train-stride", type=int, default=WINDOW_STRIDE_TRAIN)
    parser.add_argument("--eval-stride", type=int, default=WINDOW_STRIDE_EVAL)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    config = TrainingConfig(
        epochs=args.epochs,
        batch_size=args.batch_size,
        learning_rate=args.learning_rate,
        weight_decay=args.weight_decay,
        patience=args.patience,
        seed=args.seed,
        device=args.device,
    )
    manifest = train_pipeline(
        dataset_dir=args.dataset_dir,
        artifacts_dir=args.artifacts_dir,
        model_version=args.version,
        config=config,
        train_stride=args.train_stride,
        eval_stride=args.eval_stride,
    )
    print(json.dumps(manifest["evaluation"], indent=2))


if __name__ == "__main__":
    main()
