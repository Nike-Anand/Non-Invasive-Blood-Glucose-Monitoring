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
