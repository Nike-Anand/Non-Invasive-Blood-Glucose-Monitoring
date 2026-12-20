import json
from pathlib import Path

import jsonschema


ROOT = Path(__file__).resolve().parents[2]


def validate(instance, contract_name):
    schema = json.loads(
        (ROOT / "contracts" / contract_name).read_text(encoding="utf-8")
    )
    jsonschema.validate(instance, schema, format_checker=jsonschema.FormatChecker())


def test_latest_reading_nested_payload_matches_sensor_contract(client):
    response = client.get("/api/v1/readings/latest")
    assert response.status_code == 200
    validate(response.json()["reading"], "sensor_data.schema.json")


def test_reading_history_matches_sensor_contract(client):
    response = client.get("/api/v1/readings/history", params={"limit": 20})
    assert response.status_code == 200
    for reading in response.json():
        validate(reading, "sensor_data.schema.json")


def test_predictions_match_ml_output_contract(client):
    latest = client.get("/api/v1/predictions/latest")
    assert latest.status_code == 200
    validate(latest.json(), "ml_output.schema.json")

    history = client.get("/api/v1/predictions/history", params={"limit": 12})
    assert history.status_code == 200
    for prediction in history.json():
        validate(prediction, "ml_output.schema.json")


def test_evaluation_matches_evaluation_contract(client):
    response = client.get("/api/v1/evaluation")
    assert response.status_code == 200
    validate(response.json(), "evaluation.schema.json")
