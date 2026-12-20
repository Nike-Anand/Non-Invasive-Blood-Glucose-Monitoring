import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jsonschema
import numpy as np
import pytest

from ml.config import FEATURE_CHANNELS, ML_INPUT_SCHEMA_PATH, WINDOW_SIZE
from ml.data import (
    DataValidationError,
    LabeledReading,
    WindowValidationError,
    build_ml_input_from_window,
    build_session_windows,
    build_windows_for_split,
    coerce_csv_reference_rows,
    coerce_csv_sensor_rows,
    join_sensor_and_reference,
    load_csv_rows,
    load_dataset,
    load_json,
    load_reading_session_manifest,
    load_session_manifest,
    split_sessions,
    validate_reference_records,
    validate_sensor_records,
)

ROOT = Path(__file__).resolve().parents[1]


def make_reading(index: int, session_id: str = "SESSION-TEST-01", label: float | None = None) -> LabeledReading:
    timestamp = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=5 * index)
    fraction = index / 59
    features = (
        0.70 + 0.01 * fraction,
        0.66 + 0.01 * fraction,
        0.72 + 0.01 * fraction,
        33.2 + 0.1 * fraction,
        0.02 * (1 - fraction),
        -0.01 * (1 - fraction),
        1.0 + 0.005 * fraction,
        0.83 - 0.02 * fraction,
        92.0,
    )
    return LabeledReading(
        reading_id=f"READING-SIM-DEVICE-001-20260101T000000Z-TEST-{index + 1:06d}",
        device_id="SIM-DEVICE-001",
        timestamp=timestamp.isoformat().replace("+00:00", "Z"),
        timestamp_utc=timestamp,
        features=features,
        label=float(label if label is not None else 100.0 + index),
        scenario="normal",
        session_id=session_id,
    )


def test_sample_sensor_and_reference_csv_json_validate():
    sensor_json = load_json(ROOT / "data" / "samples" / "sensor_readings.json")
    reference_json = load_json(ROOT / "data" / "samples" / "glucose_reference.json")
    validate_sensor_records(sensor_json)
    validate_reference_records(reference_json)

    sensor_csv = coerce_csv_sensor_rows(load_csv_rows(ROOT / "data" / "samples" / "sensor_readings.csv"))
    reference_csv = coerce_csv_reference_rows(
        load_csv_rows(ROOT / "data" / "samples" / "glucose_reference.csv")
    )
    validate_sensor_records(sensor_csv)
    validate_reference_records(reference_csv)
    assert {row["reading_id"] for row in sensor_json} == {row["reading_id"] for row in reference_json}


def test_join_rejects_missing_and_duplicate_reading_ids():
    sensor_json = load_json(ROOT / "data" / "samples" / "sensor_readings.json")
    reference_json = load_json(ROOT / "data" / "samples" / "glucose_reference.json")

    with pytest.raises(DataValidationError):
        join_sensor_and_reference(sensor_json, reference_json[:1])
    with pytest.raises(DataValidationError):
        join_sensor_and_reference(sensor_json + [sensor_json[0]], reference_json)
    with pytest.raises(DataValidationError):
        join_sensor_and_reference(sensor_json, reference_json + [reference_json[0]])


def test_join_keeps_label_separate_from_feature_tuple():
    sensor_json = load_json(ROOT / "data" / "samples" / "sensor_readings.json")
    reference_json = load_json(ROOT / "data" / "samples" / "glucose_reference.json")
    joined = join_sensor_and_reference(sensor_json, reference_json)
    assert len(joined) == 2
    assert all(len(reading.features) == len(FEATURE_CHANNELS) for reading in joined)
    assert joined[0].label == reference_json[0]["reference_glucose_mg_dl"]


def test_session_split_is_disjoint_and_stratified():
    session_manifest = load_session_manifest(ROOT / "data" / "multi_session_full")
    split = split_sessions(session_manifest)
    train, validation, test = set(split.train), set(split.validation), set(split.test)
    assert train.isdisjoint(validation)
    assert train.isdisjoint(test)
    assert validation.isdisjoint(test)
    assert len(test) == 6
    assert all(session_id.endswith("-03") for session_id in split.test)
    assert all(session_id.endswith("-02") for session_id in split.validation)
    assert all(session_id.endswith("-01") for session_id in split.train)


def test_full_dataset_windows_are_session_disjoint():
    readings, session_manifest, _ = load_dataset(ROOT / "data" / "multi_session_full")
    split = split_sessions(session_manifest)
    windows = build_windows_for_split(readings, split, train_stride=5, eval_stride=5)
    train_sessions = set(windows["train"].session_ids)
    validation_sessions = set(windows["validation"].session_ids)
    test_sessions = set(windows["test"].session_ids)
    assert train_sessions == set(split.train)
    assert validation_sessions == set(split.validation)
    assert test_sessions == set(split.test)
    assert train_sessions.isdisjoint(validation_sessions)
    assert train_sessions.isdisjoint(test_sessions)
    assert validation_sessions.isdisjoint(test_sessions)
    assert windows["train"].windows.shape[1:] == (len(FEATURE_CHANNELS), WINDOW_SIZE)
    test_reading_ids = {rid for ids in windows["test"].reading_ids for rid in ids}
    train_reading_ids = {rid for ids in windows["train"].reading_ids for rid in ids}
    assert test_reading_ids.isdisjoint(train_reading_ids)


def test_fifty_nine_readings_produce_no_window():
    readings = [make_reading(index) for index in range(59)]
    dataset = build_session_windows(readings, "SESSION-TEST-01", "normal", stride=1)
    assert dataset.is_empty()
    assert dataset.windows.shape == (0, len(FEATURE_CHANNELS), WINDOW_SIZE)


def test_sixty_contiguous_readings_produce_valid_window():
    readings = [make_reading(index) for index in range(60)]
    dataset = build_session_windows(readings, "SESSION-TEST-01", "normal", stride=1)
    assert len(dataset) == 1
    assert dataset.windows.shape == (1, 9, 60)
    assert dataset.targets[0] == pytest.approx(readings[-1].label)
    assert list(dataset.reading_ids[0]) == [reading.reading_id for reading in readings]
    assert dataset.session_ids == ["SESSION-TEST-01"]
    assert dataset.window_start_timestamps == [readings[0].timestamp]
    assert dataset.window_end_timestamps == [readings[-1].timestamp]


def test_out_of_order_readings_are_sorted_before_window_building():
    readings = [make_reading(index) for index in range(60)]
    shuffled = list(reversed(readings))
    dataset = build_session_windows(shuffled, "SESSION-TEST-01", "normal", stride=1)
    assert len(dataset) == 1
    assert list(dataset.reading_ids[0]) == [reading.reading_id for reading in readings]


def test_gap_in_window_is_rejected():
    readings = [make_reading(index) for index in range(60)]
    gap_time = readings[30].timestamp_utc + timedelta(seconds=5)
    readings[30] = LabeledReading(
        reading_id=readings[30].reading_id,
        device_id=readings[30].device_id,
        timestamp=gap_time.isoformat().replace("+00:00", "Z"),
        timestamp_utc=gap_time,
        features=readings[30].features,
        label=readings[30].label,
        scenario=readings[30].scenario,
        session_id=readings[30].session_id,
    )
    with pytest.raises(WindowValidationError):
        build_session_windows(readings, "SESSION-TEST-01", "normal", stride=1)


def test_duplicate_reading_id_in_session_is_rejected():
    readings = [make_reading(index) for index in range(60)]
    readings[10] = LabeledReading(
        reading_id=readings[9].reading_id,
        device_id=readings[10].device_id,
        timestamp=readings[10].timestamp,
        timestamp_utc=readings[10].timestamp_utc,
        features=readings[10].features,
        label=readings[10].label,
        scenario=readings[10].scenario,
        session_id=readings[10].session_id,
    )
    with pytest.raises(WindowValidationError):
        build_session_windows(readings, "SESSION-TEST-01", "normal", stride=1)


def test_ml_input_builder_matches_contract():
    readings = [make_reading(index) for index in range(60)]
    dataset = build_session_windows(readings, "SESSION-TEST-01", "normal", stride=1)
    payload = build_ml_input_from_window(dataset, 0)
    schema = load_json(ML_INPUT_SCHEMA_PATH)
    jsonschema.validate(payload, schema, format_checker=jsonschema.FormatChecker())
    assert payload["reading_ids"] == [reading.reading_id for reading in readings]
    assert payload["features"][0]["nir_intensity"] == pytest.approx(
        readings[0].features[0]
    )
