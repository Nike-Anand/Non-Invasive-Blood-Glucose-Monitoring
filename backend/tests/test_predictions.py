from fastapi.testclient import TestClient


def test_latest_prediction(client):
    response = client.get(
        "/api/v1/predictions/latest",
        params={"device_id": "SIM-DEVICE-001"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["model_version"] == "v0.1.0"
    assert body["prediction_status"] == "ok"
    assert body["synthetic_data_indicator"] == "SIMULATED_ESTIMATE"
    assert len(body["reading_ids"]) == 60


def test_prediction_history(client):
    response = client.get(
        "/api/v1/predictions/history",
        params={"device_id": "SIM-DEVICE-001", "limit": 5},
    )
    assert response.status_code == 200
    body = response.json()
    assert len(body) == 5
    timestamps = [item["timestamp"] for item in body]
    assert timestamps == sorted(timestamps, reverse=True)


def test_prediction_history_accepts_equivalent_offset_instants(client):
    positive = client.get(
        "/api/v1/predictions/history",
        params={
            "device_id": "SIM-DEVICE-001",
            "start": "2026-12-18T12:35:00+02:00",
            "end": "2026-12-18T12:35:00+02:00",
        },
    )
    utc = client.get(
        "/api/v1/predictions/history",
        params={
            "device_id": "SIM-DEVICE-001",
            "start": "2026-12-18T10:35:00Z",
            "end": "2026-12-18T10:35:00Z",
        },
    )
    assert positive.status_code == 200
    assert utc.status_code == 200
    assert positive.json() == utc.json()
    assert len(positive.json()) >= 1


def test_prediction_missing_device(client):
    response = client.get(
        "/api/v1/predictions/latest",
        params={"device_id": "SIM-NO-DATA"},
    )
    assert response.status_code == 404


def test_error_prediction_is_returned_without_a_fabricated_estimate(client, app):
    repository = app.state.repository
    prediction = repository.predictions[-1]
    prediction["prediction_status"] = "error"
    prediction["estimated_glucose_mg_dl"] = None

    response = client.get(
        "/api/v1/predictions/latest",
        params={"device_id": "SIM-DEVICE-001"},
    )

    assert response.status_code == 200
    assert response.json()["prediction_status"] == "error"
    assert response.json()["estimated_glucose_mg_dl"] is None


def test_error_prediction_with_numeric_estimate_is_rejected(app):
    repository = app.state.repository
    prediction = repository.predictions[-1]
    prediction["prediction_status"] = "error"

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get(
            "/api/v1/predictions/latest",
            params={"device_id": "SIM-DEVICE-001"},
        )

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"
