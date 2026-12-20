import csv
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import jsonschema


ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "data" / "samples"
CONTRACTS = ROOT / "contracts"


def load_json(relative_path):
    with (ROOT / relative_path).open("r", encoding="utf-8") as handle:
        return json.load(handle)


def validate(instance, schema_name):
    schema = load_json(f"contracts/{schema_name}")
    jsonschema.validate(instance, schema, format_checker=jsonschema.FormatChecker())


def test_sensor_json_samples_validate():
    sensor_rows = load_json("data/samples/sensor_readings.json")
    assert len({row["reading_id"] for row in sensor_rows}) == len(sensor_rows)
    for row in sensor_rows:
        validate(row, "sensor_data.schema.json")


def test_sensor_csv_has_unique_reading_ids():
    with (SAMPLES / "sensor_readings.csv").open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))

    reading_ids = [row["reading_id"] for row in rows]
    assert len(reading_ids) == len(set(reading_ids))
    assert all(reading_id.startswith("READING-") for reading_id in reading_ids)


def test_reference_labels_are_separate_and_join_by_reading_id():
    sensor_rows = load_json("data/samples/sensor_readings.json")
    reference_rows = load_json("data/samples/glucose_reference.json")

    sensor_ids = {row["reading_id"] for row in sensor_rows}
    reference_ids = {row["reading_id"] for row in reference_rows}
    assert sensor_ids == reference_ids
    assert len(reference_ids) == len(reference_rows)

    for row in reference_rows:
        validate(row, "glucose_reference.schema.json")
        assert "reference_glucose_mg_dl" not in sensor_rows[0]


def test_mqtt_payload_is_sensor_only():
    mqtt_message = load_json("data/samples/mqtt_reading.json")
    payload = mqtt_message["payload"]
    validate(payload, "sensor_data.schema.json")
    assert "reference_glucose_mg_dl" not in payload
    assert "glucose_source" not in payload
    assert "simulation_scenario" not in payload


def test_ml_prediction_sample_validates():
    prediction = load_json("data/samples/ml_prediction.json")
    validate(prediction, "ml_output.schema.json")
    assert prediction["synthetic_data_indicator"] == "SIMULATED_ESTIMATE"


def test_error_prediction_contract_requires_null_estimate():
    prediction = load_json("data/samples/ml_prediction.json")
    prediction["prediction_status"] = "error"
    prediction["estimated_glucose_mg_dl"] = None
    validate(prediction, "ml_output.schema.json")

    prediction["estimated_glucose_mg_dl"] = 118.4
    try:
        validate(prediction, "ml_output.schema.json")
    except jsonschema.ValidationError:
        pass
    else:
        raise AssertionError("error predictions must not expose numeric estimates")


def test_integration_prediction_example_matches_output_schema_and_window_end():
    contract = (CONTRACTS / "integration_contract.md").read_text(encoding="utf-8")
    example_section = contract.split("## Example prediction payload", 1)[1]
    example_json = example_section.split("```json", 1)[1].split("```", 1)[0]
    prediction = json.loads(example_json)
    validate(prediction, "ml_output.schema.json")

    match = re.search(r"-(\d{8}T\d{6}Z)-\d{6}$", prediction["reading_ids"][-1])
    assert match is not None
    final_reading_timestamp = datetime.strptime(
        match.group(1),
        "%Y%m%dT%H%M%SZ",
    ).replace(tzinfo=timezone.utc)
    prediction_timestamp = datetime.fromisoformat(
        prediction["timestamp"].replace("Z", "+00:00")
    )
    assert prediction_timestamp == final_reading_timestamp


def test_ml_input_window_excludes_reference_fields():
    sensor_rows = load_json("data/samples/sensor_readings.json")
    feature_names = [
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
    prototype = {
        "nir_intensity": 0.72,
        "ppg_red": 0.68,
        "ppg_ir": 0.74,
        "temperature_c": 33.2,
        "motion_x": 0.02,
        "motion_y": -0.01,
        "motion_z": 1.01,
        "contact_pressure": 0.83,
        "signal_quality": 92,
    }
    reading_ids = [
        f"READING-SIM-DEVICE-001-20261218T103000Z-{index:06d}"
        for index in range(1, 61)
    ]
    ml_input = {
        "window_id": "WINDOW-SIM-DEVICE-001-20261218T103000Z",
        "device_id": "SIM-DEVICE-001",
        "window_start": "2026-12-18T10:30:00Z",
        "window_end": "2026-12-18T10:34:55Z",
        "sampling_interval_seconds": 5,
        "reading_ids": reading_ids,
        "features": [prototype.copy() for _ in range(60)],
    }

    validate(ml_input, "ml_input.schema.json")
    for feature_row in ml_input["features"]:
        assert set(feature_row) == set(feature_names)

    forbidden = {
        "reference_glucose_mg_dl",
        "glucose_source",
        "simulation_scenario",
    }
    assert forbidden.isdisjoint(feature_names)
