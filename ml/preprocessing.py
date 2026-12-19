import json
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import numpy as np

from ml.config import (
    FEATURE_CHANNELS,
    PREPROCESSING_VERSION,
    SAMPLING_INTERVAL_SECONDS,
    WINDOW_SIZE,
)


@dataclass(frozen=True)
class ChannelScaler:
    channels: tuple[str, ...]
    mean: np.ndarray
    std: np.ndarray
    target_mean: float
    target_std: float

    @classmethod
    def fit(cls, windows: np.ndarray, targets: np.ndarray) -> "ChannelScaler":
        if windows.ndim != 3 or windows.shape[1] != len(FEATURE_CHANNELS):
            raise ValueError(f"expected windows shaped [N, {len(FEATURE_CHANNELS)}, T]")
        if windows.shape[0] == 0:
            raise ValueError("cannot fit preprocessing on empty training windows")
        mean = windows.astype(np.float64).mean(axis=(0, 2))
        std = windows.astype(np.float64).std(axis=(0, 2))
        std = np.where(std < 1e-8, 1.0, std)
        target_values = np.asarray(targets, dtype=np.float64)
        target_mean = float(target_values.mean())
        target_std = float(target_values.std())
        if target_std < 1e-8:
            target_std = 1.0
        return cls(
            channels=tuple(FEATURE_CHANNELS),
            mean=mean.astype(np.float64),
            std=std.astype(np.float64),
            target_mean=target_mean,
            target_std=target_std,
        )

    def transform(self, windows: np.ndarray) -> np.ndarray:
        array = np.asarray(windows, dtype=np.float32)
        if array.ndim < 2 or array.shape[-2] != len(self.channels):
            raise ValueError(f"expected channel axis of size {len(self.channels)}")
        view_shape = (1,) * (array.ndim - 2) + (len(self.channels), 1)
        mean = self.mean.astype(np.float32).reshape(view_shape)
        std = self.std.astype(np.float32).reshape(view_shape)
        return ((array - mean) / std).astype(np.float32)

    def transform_target(self, targets: np.ndarray) -> np.ndarray:
        values = np.asarray(targets, dtype=np.float32)
        return ((values - self.target_mean) / self.target_std).astype(np.float32)

    def inverse_transform_target(self, values: np.ndarray) -> np.ndarray:
        array = np.asarray(values, dtype=np.float32)
        return (array * self.target_std + self.target_mean).astype(np.float32)

    def to_artifact(self, fit_session_ids: Sequence[str], fit_window_count: int) -> dict:
        return {
            "preprocessing_version": PREPROCESSING_VERSION,
            "feature_channels": list(self.channels),
            "window_size": WINDOW_SIZE,
            "sampling_interval_seconds": SAMPLING_INTERVAL_SECONDS,
            "channel_mean": [float(value) for value in self.mean],
            "channel_std": [float(value) for value in self.std],
            "target_mean": float(self.target_mean),
            "target_std": float(self.target_std),
            "fit_session_ids": list(fit_session_ids),
            "fit_window_count": int(fit_window_count),
        }

    @classmethod
    def from_artifact(cls, payload: dict) -> "ChannelScaler":
        channels = tuple(payload["feature_channels"])
        if channels != tuple(FEATURE_CHANNELS):
            raise ValueError("preprocessing artifact feature channels do not match contract")
        return cls(
            channels=channels,
            mean=np.asarray(payload["channel_mean"], dtype=np.float64),
            std=np.asarray(payload["channel_std"], dtype=np.float64),
            target_mean=float(payload["target_mean"]),
            target_std=float(payload["target_std"]),
        )


def save_preprocessing(
    scaler: ChannelScaler,
    path: Path,
    fit_session_ids: Sequence[str],
    fit_window_count: int,
) -> dict:
    payload = scaler.to_artifact(fit_session_ids, fit_window_count)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def load_preprocessing(path: Path) -> ChannelScaler:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    return ChannelScaler.from_artifact(payload)
