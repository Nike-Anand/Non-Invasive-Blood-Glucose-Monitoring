import numpy as np
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

from ml.config import GLUCOSE_MAX, GLUCOSE_MIN


def clamp_predictions(values: np.ndarray) -> np.ndarray:
    return np.clip(np.asarray(values, dtype=np.float64), GLUCOSE_MIN, GLUCOSE_MAX)


def regression_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, float]:
    truth = np.asarray(y_true, dtype=np.float64)
    prediction = clamp_predictions(y_pred)
    if truth.shape != prediction.shape:
        raise ValueError("y_true and y_pred shapes must match")
    mae = float(mean_absolute_error(truth, prediction))
    rmse = float(np.sqrt(mean_squared_error(truth, prediction)))
    nonzero = np.abs(truth) > 1e-12
    if not np.all(nonzero):
        raise ValueError("MAPE is undefined for zero reference glucose values")
    mape = float(np.mean(np.abs((truth - prediction) / truth)) * 100.0)
    r2 = float(r2_score(truth, prediction))
    return {
        "mae": round(mae, 6),
        "rmse": round(rmse, 6),
        "mape": round(mape, 6),
        "r2": round(r2, 6),
        "sample_count": int(truth.shape[0]),
    }


def grouped_metrics(y_true: np.ndarray, y_pred: np.ndarray, groups: list[str]) -> dict[str, dict[str, float]]:
    truth = np.asarray(y_true, dtype=np.float64)
    prediction = clamp_predictions(y_pred)
    labels = np.asarray(groups)
    result: dict[str, dict[str, float]] = {}
    for group in sorted(set(groups)):
        mask = labels == group
        if np.any(mask):
            result[group] = regression_metrics(truth[mask], prediction[mask])
    return result


def per_scenario_metrics(y_true: np.ndarray, y_pred: np.ndarray, scenarios: list[str]) -> dict[str, dict[str, float]]:
    return grouped_metrics(y_true, y_pred, scenarios)

