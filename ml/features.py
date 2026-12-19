import numpy as np

from ml.config import FEATURE_CHANNELS, FORBIDDEN_FEATURE_FIELDS, WINDOW_SIZE

STAT_NAMES = ("mean", "std", "min", "max", "first", "last", "delta", "slope")


def summary_feature_names() -> list[str]:
    return [f"{channel}_{stat}" for channel in FEATURE_CHANNELS for stat in STAT_NAMES]


def validate_feature_allowlist(names: list[str] | tuple[str, ...]) -> None:
    allowed = set(summary_feature_names())
    unknown = sorted(set(names) - allowed)
    if unknown:
        raise ValueError(f"unexpected predictor feature names: {', '.join(unknown)}")
    forbidden = sorted(
        name
        for name in names
        if any(part in name for part in FORBIDDEN_FEATURE_FIELDS)
    )
    if forbidden:
        raise ValueError(f"forbidden predictor feature names: {', '.join(forbidden)}")


def extract_summary_features(windows: np.ndarray) -> np.ndarray:
    array = np.asarray(windows, dtype=np.float32)
    single = array.ndim == 2
    if single:
        array = array[None, ...]
    if array.ndim != 3 or array.shape[1] != len(FEATURE_CHANNELS):
        raise ValueError(f"expected windows shaped [N, {len(FEATURE_CHANNELS)}, T]")
    if array.shape[2] != WINDOW_SIZE:
        raise ValueError(f"expected window length {WINDOW_SIZE}")

    time_steps = np.arange(array.shape[2], dtype=np.float32)
    centered = time_steps - time_steps.mean()
    denominator = float((centered**2).sum())

    mean = array.mean(axis=2)
    std = array.std(axis=2)
    minimum = array.min(axis=2)
    maximum = array.max(axis=2)
    first = array[:, :, 0]
    last = array[:, :, -1]
    delta = last - first
    slope = (array * centered.reshape(1, 1, -1)).sum(axis=2) / denominator

    stacked = np.stack(
        [mean, std, minimum, maximum, first, last, delta, slope],
        axis=2,
    ).astype(np.float32)
    flattened = stacked.reshape(array.shape[0], -1)
    validate_feature_allowlist(summary_feature_names())
    return flattened[0] if single else flattened
