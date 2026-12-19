import random

import numpy as np
import pytest
from sklearn.ensemble import RandomForestRegressor

from ml.config import (
    DEFAULT_ARTIFACTS_DIR,
    DEFAULT_MODEL_VERSION,
    FEATURE_CHANNELS,
)
from ml.inference import (
    GlucosePredictor,
    InferenceError,
    validate_ml_output,
)
from ml.models import HybridAttentionRegressor
from ml.preprocessing import ChannelScaler


def make_ml_input(signal_quality: int = 85) -> dict:
    reading_ids = [
        f"READING-SIM-DEVICE-001-20260101T000000Z-{index:06d}"
        for index in range(1, 61)
    ]
    features = []
    for time_index in range(60):
        row = {
            channel: float(time_index + channel_index * 0.01)
            for channel_index, channel in enumerate(FEATURE_CHANNELS)
        }
        row["signal_quality"] = int(signal_quality)
        features.append(row)
    return {
        "window_id": "WINDOW-SIM-DEVICE-001-TEST",
        "device_id": "SIM-DEVICE-001",
        "window_start": "2026-01-01T00:00:00Z",
        "window_end": "2026-01-01T00:04:55Z",
        "sampling_interval_seconds": 5,
        "reading_ids": reading_ids,
        "features": features,
    }


def make_predictor(random_forest: RandomForestRegressor | None = None) -> GlucosePredictor:
    torch_seed = 3
    import torch

    torch.manual_seed(torch_seed)
    rng = np.random.default_rng(3)
    preprocessing = ChannelScaler(
        channels=tuple(FEATURE_CHANNELS),
        mean=np.zeros(len(FEATURE_CHANNELS), dtype=np.float64),
        std=np.ones(len(FEATURE_CHANNELS), dtype=np.float64),
        target_mean=0.0,
        target_std=1.0,
    )
    model = HybridAttentionRegressor(
        input_channels=len(FEATURE_CHANNELS),
        channels_1=8,
        channels_2=16,
        attention_hidden_dim=8,
        kernel_size=3,
        dropout=0.0,
    )
    if random_forest is None:
        random_forest = RandomForestRegressor(n_estimators=5, random_state=0)
        attention_features = rng.normal(size=(20, 16)).astype(np.float32)
        random_forest.fit(attention_features, np.linspace(90.0, 130.0, 20))
    return GlucosePredictor(
        preprocessing=preprocessing,
        model=model,
        random_forest=random_forest,
        model_version=DEFAULT_MODEL_VERSION,
        device="cpu",
    )


def test_predict_returns_schema_valid_hybrid_output():
    predictor = make_predictor()
    payload = make_ml_input()
    output = predictor.predict(payload)
    validate_ml_output(output)
    assert output["prediction_status"] == "ok"
    assert output["input_quality"] == 85
    assert output["window_id"] == payload["window_id"]
    assert output["reading_ids"] == payload["reading_ids"]
    assert output["model_version"] == DEFAULT_MODEL_VERSION
    assert output["synthetic_data_indicator"] == "SIMULATED_ESTIMATE"
    assert 40.0 <= output["estimated_glucose_mg_dl"] <= 400.0


def test_low_signal_quality_sets_low_quality_status():
    predictor = make_predictor()
    output = predictor.predict(make_ml_input(signal_quality=10))
    validate_ml_output(output)
    assert output["input_quality"] == 10
    assert output["prediction_status"] == "low_quality"


def test_prediction_is_clamped_to_contract_range():
    high_forest = RandomForestRegressor(n_estimators=2, random_state=0)
    high_forest.fit(np.zeros((2, 16)), np.array([1000.0, 1000.0]))
    high_predictor = make_predictor(high_forest)
    high_output = high_predictor.predict(make_ml_input())
    validate_ml_output(high_output)
    assert high_output["estimated_glucose_mg_dl"] == 400.0

    low_forest = RandomForestRegressor(n_estimators=2, random_state=0)
    low_forest.fit(np.zeros((2, 16)), np.array([-100.0, -100.0]))
    low_predictor = make_predictor(low_forest)
    low_output = low_predictor.predict(make_ml_input())
    validate_ml_output(low_output)
    assert low_output["estimated_glucose_mg_dl"] == 40.0


def test_invalid_input_raises_and_safe_error_has_error_status():
    predictor = make_predictor()
    invalid = make_ml_input()
    invalid["features"] = invalid["features"][:59]
    with pytest.raises(InferenceError):
        predictor.predict(invalid)
    safe = predictor.predict_safe(invalid)
    assert safe["prediction_status"] == "error"
    assert safe["synthetic_data_indicator"] == "SIMULATED_ESTIMATE"
    assert safe["window_id"] == invalid["window_id"]
    assert "error" in safe

    leaked = make_ml_input()
    leaked["features"][0]["reference_glucose_mg_dl"] = 120.0
    with pytest.raises(InferenceError):
        predictor.predict(leaked)


def test_missing_artifact_version_raises_inference_error(tmp_path):
    with pytest.raises(InferenceError):
        GlucosePredictor.from_artifacts(version="v9.9.9", artifacts_dir=tmp_path)


def test_trained_artifacts_predict_if_present():
    manifest = DEFAULT_ARTIFACTS_DIR / DEFAULT_MODEL_VERSION / "manifest.json"
    if not manifest.exists():
        pytest.skip("trained model artifacts have not been generated")
    predictor = GlucosePredictor.from_artifacts(
        version=DEFAULT_MODEL_VERSION,
        artifacts_dir=DEFAULT_ARTIFACTS_DIR,
        device="cpu",
    )
    output = predictor.predict(make_ml_input())
    validate_ml_output(output)
    assert output["prediction_status"] in {"ok", "low_quality"}
    assert output["synthetic_data_indicator"] == "SIMULATED_ESTIMATE"
