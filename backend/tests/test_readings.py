import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.repositories.mock_repository import MockRepository


class MismatchedLatestRepository:
    def __init__(self, field):
        self.repository = MockRepository()
        self.field = field

    def get_reading_latest(self, device_id):
        result = self.repository.get_reading_latest(device_id)
        replacements = {
            "reading_id": "READING-SIM-DEVICE-001-MISMATCH",
            "device_id": "SIM-OTHER-DEVICE",
            "timestamp": "2026-12-18T10:35:55Z",
        }
        result[self.field] = replacements[self.field]
        return result

    def get_readings(self, device_id, start, end, limit):
        return self.repository.get_readings(device_id, start, end, limit)

    def get_prediction_latest(self, device_id):
        return self.repository.get_prediction_latest(device_id)

    def get_predictions(self, device_id, start, end, limit):
        return self.repository.get_predictions(device_id, start, end, limit)

    def get_evaluation(self):
        return self.repository.get_evaluation()


class DifferentDeviceLatestRepository(MismatchedLatestRepository):
    def __init__(self):
        super().__init__("device_id")

    def get_reading_latest(self, device_id):
        result = self.repository.get_reading_latest(device_id)
        reading = result["reading"]
        reading["device_id"] = "SIM-OTHER-DEVICE"
        reading["reading_id"] = "READING-SIM-OTHER-DEVICE-20261218T103550Z-000071"
        result["device_id"] = reading["device_id"]
        result["reading_id"] = reading["reading_id"]
        result["timestamp"] = reading["timestamp"]
        result["prediction"] = None
        return result


def test_latest_reading_contract_shape(client):
    response = client.get("/api/v1/readings/latest")
    assert response.status_code == 200
    body = response.json()
    assert body["device_id"] == "SIM-DEVICE-001"
    assert body["reading_id"] == body["reading"]["reading_id"]
    assert body["timestamp"] == body["reading"]["timestamp"]
    assert body["synthetic_data_indicator"] == "SIMULATED_ESTIMATE"
    assert body["prediction"] is not None


@pytest.mark.parametrize("field", ["reading_id", "device_id", "timestamp"])
def test_latest_reading_rejects_mismatched_wrapper_fields(field):
    app = create_app(repository=MismatchedLatestRepository(field))
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/api/v1/readings/latest")

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"
    assert response.json()["error"]["request_id"]


def test_latest_reading_rejects_consistent_data_for_another_device():
    app = create_app(repository=DifferentDeviceLatestRepository())
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get(
            "/api/v1/readings/latest",
            params={"device_id": "SIM-DEVICE-001"},
        )

    assert response.status_code == 500
    error = response.json()["error"]
    assert set(error) == {"code", "message", "request_id"}
    assert error["code"] == "INTERNAL_ERROR"
    assert error["message"] == "An unexpected server error occurred"
    assert error["request_id"]


def test_latest_reading_allows_missing_prediction(client, app):
    app.state.repository = MockRepository(predictions=[])

    response = client.get("/api/v1/readings/latest")

    assert response.status_code == 200
    assert response.json()["prediction"] is None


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
