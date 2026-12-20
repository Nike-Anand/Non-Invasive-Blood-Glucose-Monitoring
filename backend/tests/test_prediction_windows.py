from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.repositories.mock_repository import MockRepository


class CustomRepository:
    def __init__(self, repository):
        self.repository = repository

    def get_reading_latest(self, device_id):
        return self.repository.get_reading_latest(device_id)

    def get_readings(self, device_id, start, end, limit):
        return self.repository.get_readings(device_id, start, end, limit)

    def get_prediction_latest(self, device_id):
        return self.repository.get_prediction_latest(device_id)

    def get_predictions(self, device_id, start, end, limit):
        return self.repository.get_predictions(device_id, start, end, limit)

    def get_evaluation(self):
        return self.repository.get_evaluation()


def _client(readings=None, predictions=None):
    repository = MockRepository(readings=readings, predictions=predictions)
    return TestClient(
        create_app(CustomRepository(repository)),
        raise_server_exceptions=False,
    )


def test_generated_predictions_reference_complete_ordered_windows():
    repository = MockRepository()
    readings_by_id = {reading["reading_id"]: reading for reading in repository.readings}

    assert len(repository.predictions) == 12
    for prediction in repository.predictions:
        reading_ids = prediction["reading_ids"]
        assert len(reading_ids) == 60
        assert len(set(reading_ids)) == 60
        window = [readings_by_id[reading_id] for reading_id in reading_ids]
        assert {reading["device_id"] for reading in window} == {"SIM-DEVICE-001"}
        timestamps = [
            datetime.fromisoformat(reading["timestamp"].replace("Z", "+00:00"))
            for reading in window
        ]
        assert all(
            current - previous == timedelta(seconds=5)
            for previous, current in zip(timestamps, timestamps[1:])
        )
        prediction_timestamp = datetime.fromisoformat(
            prediction["timestamp"].replace("Z", "+00:00")
        )
        assert timestamps[-1] == prediction_timestamp


def test_incomplete_custom_readings_do_not_generate_predictions():
    source = MockRepository()
    repository = MockRepository(readings=source.readings[:59])

    assert repository.predictions == []


def test_conflicting_duplicate_stored_reading_is_rejected():
    source = MockRepository()
    duplicate = dict(source.readings[0])
    duplicate["ppg_red"] += 0.01

    with pytest.raises(ValueError, match="conflicting duplicate reading ID"):
        MockRepository(readings=source.readings + [duplicate], predictions=[])


@pytest.mark.parametrize(
    "invalid_case",
    [
        "short",
        "duplicate",
        "missing",
        "mixed_device",
        "out_of_order",
        "gap",
        "misaligned",
    ],
)
def test_invalid_custom_repository_windows_return_structured_500(invalid_case):
    source = MockRepository()
    readings = [dict(reading) for reading in source.readings]
    prediction = dict(source.predictions[-1])
    prediction["reading_ids"] = list(prediction["reading_ids"])

    if invalid_case == "short":
        prediction["reading_ids"].pop()
    elif invalid_case == "duplicate":
        prediction["reading_ids"][1] = prediction["reading_ids"][0]
    elif invalid_case == "missing":
        readings = [
            reading
            for reading in readings
            if reading["reading_id"] != prediction["reading_ids"][-1]
        ]
    elif invalid_case == "mixed_device":
        target_id = prediction["reading_ids"][-1]
        next(reading for reading in readings if reading["reading_id"] == target_id)[
            "device_id"
        ] = "SIM-OTHER-DEVICE"
    elif invalid_case == "out_of_order":
        prediction["reading_ids"][0], prediction["reading_ids"][1] = (
            prediction["reading_ids"][1],
            prediction["reading_ids"][0],
        )
    elif invalid_case == "gap":
        target_id = prediction["reading_ids"][30]
        reading = next(item for item in readings if item["reading_id"] == target_id)
        timestamp = datetime.fromisoformat(
            reading["timestamp"].replace("Z", "+00:00")
        ) + timedelta(seconds=1)
        reading["timestamp"] = timestamp.isoformat().replace("+00:00", "Z")
    elif invalid_case == "misaligned":
        timestamp = datetime.fromisoformat(
            prediction["timestamp"].replace("Z", "+00:00")
        ) - timedelta(seconds=5)
        prediction["timestamp"] = timestamp.isoformat().replace("+00:00", "Z")

    with _client(readings, [prediction]) as client:
        response = client.get(
            "/api/v1/predictions/latest",
            params={"device_id": "SIM-DEVICE-001"},
        )

    assert response.status_code == 500
    assert set(response.json()["error"]) == {"code", "message", "request_id"}
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"


def test_invalid_nested_prediction_is_rejected_by_latest_reading_endpoint():
    source = MockRepository()
    prediction = dict(source.predictions[-1])
    prediction["reading_ids"] = list(prediction["reading_ids"])
    prediction["reading_ids"][1] = prediction["reading_ids"][0]

    with _client(source.readings, [prediction]) as client:
        response = client.get(
            "/api/v1/readings/latest",
            params={"device_id": "SIM-DEVICE-001"},
        )

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"


def test_custom_repository_accepts_equivalent_offset_timestamps():
    source = MockRepository()
    readings = [dict(reading) for reading in source.readings]
    prediction = dict(source.predictions[-1])
    prediction["reading_ids"] = list(prediction["reading_ids"])

    for reading in readings:
        utc = datetime.fromisoformat(reading["timestamp"].replace("Z", "+00:00"))
        reading["timestamp"] = utc.astimezone(
            timezone(timedelta(hours=3))
        ).isoformat()
    end = datetime.fromisoformat(
        prediction["timestamp"].replace("Z", "+00:00")
    )
    prediction["timestamp"] = end.astimezone(
        timezone(-timedelta(hours=5))
    ).isoformat()

    with _client(readings, [prediction]) as client:
        prediction_response = client.get(
            "/api/v1/predictions/latest",
            params={"device_id": "SIM-DEVICE-001"},
        )
        reading_response = client.get(
            "/api/v1/readings/latest",
            params={"device_id": "SIM-DEVICE-001"},
        )
        history_response = client.get(
            "/api/v1/readings/history",
            params={"device_id": "SIM-DEVICE-001", "limit": 1},
        )

    expected_timestamp = end.isoformat().replace("+00:00", "Z")
    assert prediction_response.status_code == 200
    assert prediction_response.json()["timestamp"] == expected_timestamp
    assert reading_response.status_code == 200
    reading_body = reading_response.json()
    assert reading_body["timestamp"] == expected_timestamp
    assert reading_body["reading"]["timestamp"] == expected_timestamp
    assert reading_body["reading_id"] == reading_body["reading"]["reading_id"]
    assert reading_body["device_id"] == reading_body["reading"]["device_id"]
    assert history_response.status_code == 200
    assert history_response.json()[0]["timestamp"] == expected_timestamp
