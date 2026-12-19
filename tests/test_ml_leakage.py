from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from ml.config import FEATURE_CHANNELS, FORBIDDEN_FEATURE_FIELDS
from ml.data import LabeledReading, build_ml_input_from_window, build_session_windows
from ml.features import (
    extract_summary_features,
    summary_feature_names,
    validate_feature_allowlist,
)
from ml.preprocessing import ChannelScaler


def make_readings(labels: list[float] | None = None) -> list[LabeledReading]:
    readings = []
    for index in range(60):
        timestamp = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=5 * index)
        readings.append(
            LabeledReading(
                reading_id=f"READING-SIM-DEVICE-001-20260101T000000Z-TEST-{index + 1:06d}",
                device_id="SIM-DEVICE-001",
                timestamp=timestamp.isoformat().replace("+00:00", "Z"),
                timestamp_utc=timestamp,
                features=tuple(float(index + channel) for channel in range(len(FEATURE_CHANNELS))),
                label=float(labels[index] if labels is not None else 100.0),
                scenario="normal",
                session_id="SESSION-TEST-01",
            )
        )
    return readings


def test_feature_channels_match_contract_and_exclude_labels():
    expected = [
        "nir_intensity",
        "ppg_red",
        "ppg_ir",
        "temperature_c",
        "motion_x",
        "motion_y",
        "motion_z",
        "contact_pressure",
        "signal_quality",
    ]
    assert list(FEATURE_CHANNELS) == expected
    assert set(FEATURE_CHANNELS).isdisjoint(FORBIDDEN_FEATURE_FIELDS)


def test_summary_features_use_only_allowlisted_names():
    names = summary_feature_names()
    assert len(names) == 72
    validate_feature_allowlist(names)
    assert set(names).intersection(FORBIDDEN_FEATURE_FIELDS) == set()
    assert not any(
        forbidden in name for name in names for forbidden in FORBIDDEN_FEATURE_FIELDS
    )


def test_feature_allowlist_rejects_label_and_scenario_fields():
    with pytest.raises(ValueError):
        validate_feature_allowlist(["reference_glucose_mg_dl"])
    with pytest.raises(ValueError):
        validate_feature_allowlist(["simulation_scenario"])
    with pytest.raises(ValueError):
        validate_feature_allowlist(["glucose_source"])


def test_window_tensor_is_independent_of_reference_labels():
    first = make_readings(labels=[100.0] * 60)
    second = make_readings(labels=[300.0] * 60)
    first_window = build_session_windows(first, "SESSION-TEST-01", "normal", stride=1)
    second_window = build_session_windows(second, "SESSION-TEST-01", "normal", stride=1)
    assert np.array_equal(first_window.windows, second_window.windows)
    assert first_window.targets[0] == pytest.approx(100.0)
    assert second_window.targets[0] == pytest.approx(300.0)


def test_ml_input_builder_contains_only_feature_allowlist():
    readings = make_readings()
    dataset = build_session_windows(readings, "SESSION-TEST-01", "normal", stride=1)
    payload = build_ml_input_from_window(dataset, 0)
    for row in payload["features"]:
        assert set(row) == set(FEATURE_CHANNELS)
        assert set(row).isdisjoint(FORBIDDEN_FEATURE_FIELDS)


def test_scaler_is_fit_on_training_windows_only():
    rng = np.random.default_rng(0)
    train_windows = (2.0 + 0.1 * rng.standard_normal((8, 9, 60))).astype(np.float32)
    test_windows = (100.0 + 0.1 * rng.standard_normal((4, 9, 60))).astype(np.float32)
    train_targets = np.full((8,), 120.0, dtype=np.float32)
    test_targets = np.full((4,), 300.0, dtype=np.float32)
    scaler = ChannelScaler.fit(train_windows, train_targets)
    assert np.allclose(scaler.mean, train_windows.mean(axis=(0, 2)), atol=1e-6)
    assert scaler.target_mean == pytest.approx(120.0)
    transformed_test = scaler.transform(test_windows)
    assert transformed_test.mean() > 50.0
    transformed_train = scaler.transform(train_windows)
    assert abs(float(transformed_train.mean())) < 0.1
    assert test_targets.shape == test_windows.shape[:1]


def test_summary_feature_extractor_shape():
    windows = np.random.default_rng(1).normal(size=(3, 9, 60)).astype(np.float32)
    features = extract_summary_features(windows)
    assert features.shape == (3, 72)
    single = extract_summary_features(windows[0])
    assert single.shape == (72,)
    assert np.allclose(features[0], single)
