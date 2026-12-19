def test_latest_reading_contract_shape(client):
    response = client.get("/api/v1/readings/latest")
    assert response.status_code == 200
    body = response.json()
    assert body["device_id"] == "SIM-DEVICE-001"
    assert body["reading_id"] == body["reading"]["reading_id"]
    assert body["timestamp"] == body["reading"]["timestamp"]
    assert body["synthetic_data_indicator"] == "SIMULATED_ESTIMATE"
    assert body["prediction"] is not None


def test_reading_history_order_limit_and_filter(client):
    response = client.get(
        "/api/v1/readings/history",
        params={
            "device_id": "SIM-DEVICE-001",
            "limit": 10,
            "start": "2026-12-18T10:30:00Z",
            "end": "2026-12-18T10:34:55Z",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert len(body) == 10
    timestamps = [item["timestamp"] for item in body]
    assert timestamps == sorted(timestamps, reverse=True)
    assert len({item["reading_id"] for item in body}) == len(body)


def test_reading_history_accepts_positive_and_negative_offsets(client):
    positive = client.get(
        "/api/v1/readings/history",
        params={
            "device_id": "SIM-DEVICE-001",
            "start": "2026-12-18T12:30:00+02:00",
            "end": "2026-12-18T12:30:00+02:00",
        },
    )
    negative = client.get(
        "/api/v1/readings/history",
        params={
            "device_id": "SIM-DEVICE-001",
            "start": "2026-12-18T05:30:00-05:00",
            "end": "2026-12-18T05:30:00-05:00",
        },
    )
    assert positive.status_code == 200
    assert negative.status_code == 200
    assert len(positive.json()) == 1
    assert len(negative.json()) == 1
    assert positive.json()[0]["timestamp"] == "2026-12-18T10:30:00Z"
    assert negative.json()[0]["timestamp"] == positive.json()[0]["timestamp"]


def test_reading_history_empty_for_unknown_device(client):
    response = client.get(
        "/api/v1/readings/history",
        params={"device_id": "SIM-UNKNOWN", "limit": 100},
    )
    assert response.status_code == 200
    assert response.json() == []


def test_latest_reading_unknown_device_uses_not_found(client):
    response = client.get(
        "/api/v1/readings/latest",
        params={"device_id": "SIM-NO-DATA"},
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"
    assert "request_id" in response.json()["error"]
