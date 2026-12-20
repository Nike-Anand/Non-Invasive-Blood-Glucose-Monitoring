import io
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from botocore.exceptions import ClientError

from app.repositories.cloud_repository import (
    CloudRepository,
    CloudRepositoryDataError,
    CloudRepositoryUnavailableError,
)
from app.main import create_app
from app.repositories.mock_repository import MockRepository
from cloud.prediction_storage import prediction_id_for_window
from cloud.window_orchestration import window_id_for_readings
from fastapi.testclient import TestClient


class FakeDynamoDBTable:
    def __init__(self, query_pages=None, *, failure=None):
        self.query_pages = list(query_pages or [])
        self.failure = failure
        self.requests = []

    def query(self, **kwargs):
        self.requests.append(kwargs)
        if self.failure is not None:
            raise self.failure
        return self.query_pages.pop(0)

    def get_item(self, **kwargs):
        self.get_request = kwargs
        return {}


class FakeS3:
    def __init__(self, objects=None, *, failure=None):
        self.objects = objects or {}
        self.failure = failure
        self.requests = []

    def get_object(self, **kwargs):
        self.requests.append(kwargs)
        if self.failure is not None:
            raise self.failure
        return {"Body": io.BytesIO(self.objects[kwargs["Key"]])}


def stored_reading(reading):
    timestamp = datetime.fromisoformat(
        reading["timestamp"].replace("Z", "+00:00")
    ).isoformat(timespec="microseconds").replace("+00:00", "Z")
    item = {
        "PK": f"DEVICE#{reading['device_id']}",
        "SK": f"READING#{timestamp}#{reading['reading_id']}",
        **{
            key: (
                timestamp
                if key == "timestamp"
                else Decimal(str(value))
                if isinstance(value, float)
                else value
            )
            for key, value in reading.items()
        },
        "ttl": Decimal("1900000000"),
        "ingestion_status": "stored",
    }
    item["timestamp"] = timestamp
    return item


def stored_prediction(prediction, device_id):
    window_end = datetime.fromisoformat(
        prediction["timestamp"].replace("Z", "+00:00")
    )
    timestamp = window_end.isoformat(timespec="microseconds").replace(
        "+00:00",
        "Z",
    )
    window_start = (window_end - timedelta(seconds=295)).isoformat(
        timespec="microseconds"
    ).replace("+00:00", "Z")
    window_id = window_id_for_readings(device_id, prediction["reading_ids"])
    prediction_id = prediction_id_for_window(window_id, prediction["model_version"])
    return {
        "PK": f"DEVICE#{device_id}",
        "SK": f"PREDICTION#{timestamp}#{prediction_id}",
        **{
            key: (
                timestamp
                if key == "timestamp"
                else window_id
                if key == "window_id"
                else prediction_id
                if key == "prediction_id"
                else value
            )
            for key, value in prediction.items()
        },
        "device_id": device_id,
        "window_start": window_start,
        "window_end": timestamp,
        "ttl": Decimal("1900000000"),
    }


def repository(*, table=None, s3=None):
    return CloudRepository(
        dynamodb_table=table or FakeDynamoDBTable(),
        s3_client=s3 or FakeS3(),
        bucket_name="test-artifacts",
    )


def test_reading_history_paginates_and_normalizes_dynamodb_numbers():
    source = MockRepository()
    newest = stored_reading(source.readings[-1])
    older = stored_reading(source.readings[-2])
    table = FakeDynamoDBTable(
        [
            {"Items": [newest], "LastEvaluatedKey": {"PK": newest["PK"], "SK": newest["SK"]}},
            {"Items": [older]},
        ]
    )
    cloud = repository(table=table)

    readings = cloud.get_readings(
        "SIM-DEVICE-001",
        None,
        None,
        2,
    )

    assert [reading["reading_id"] for reading in readings] == [
        source.readings[-1]["reading_id"],
        source.readings[-2]["reading_id"],
    ]
    assert readings[0]["nir_intensity"] == source.readings[-1]["nir_intensity"]
    assert table.requests[0]["Limit"] == 2
    assert table.requests[1]["Limit"] == 1
    assert table.requests[1]["ExclusiveStartKey"] == {
        "PK": newest["PK"],
        "SK": newest["SK"],
    }


def test_cloud_repository_rejects_malformed_persisted_reading():
    source = MockRepository()
    item = stored_reading(source.readings[-1])
    item["unexpected"] = True
    table = FakeDynamoDBTable([{"Items": [item]}])

    with pytest.raises(CloudRepositoryDataError, match="attributes"):
        repository(table=table).get_readings(
            "SIM-DEVICE-001",
            None,
            None,
            1,
        )


def test_cloud_repository_rejects_noncanonical_persisted_timestamps():
    source = MockRepository()
    item = stored_reading(source.readings[-1])
    item["timestamp"] = source.readings[-1]["timestamp"]
    item["SK"] = f"READING#{item['timestamp']}#{item['reading_id']}"
    table = FakeDynamoDBTable([{"Items": [item]}])

    with pytest.raises(CloudRepositoryDataError, match="canonical UTC"):
        repository(table=table).get_readings(
            "SIM-DEVICE-001",
            None,
            None,
            1,
        )


def test_cloud_repository_validates_prediction_storage_and_returns_api_shape():
    source = MockRepository()
    prediction = source.predictions[-1]
    item = stored_prediction(prediction, "SIM-DEVICE-001")
    readings = [
        stored_reading(reading)
        for reading in source.readings
        if reading["reading_id"] in prediction["reading_ids"]
    ]
    table = FakeDynamoDBTable([
        {"Items": [item]},
        {"Items": readings},
    ])

    result = repository(table=table).get_prediction_latest("SIM-DEVICE-001")

    assert result["window_id"] == item["window_id"]
    assert result["prediction_id"] == item["prediction_id"]
    assert result["reading_ids"] == prediction["reading_ids"]
    assert "PK" not in result
    assert "window_start" not in result


@pytest.mark.parametrize(
    ("mutation", "match"),
    [
        ("prediction_id", "prediction ID"),
        ("window_id", "window ID"),
        ("model_version", "model version"),
        ("PK", "keys"),
        ("SK", "keys"),
        ("window_start", "window start"),
        ("missing_window_id", "attributes"),
    ],
)
def test_cloud_repository_rejects_malformed_prediction_identity(mutation, match):
    source = MockRepository()
    prediction = source.predictions[-1]
    item = stored_prediction(prediction, "SIM-DEVICE-001")
    readings = [
        stored_reading(reading)
        for reading in source.readings
        if reading["reading_id"] in prediction["reading_ids"]
    ]
    if mutation == "prediction_id":
        item["prediction_id"] = "pred-v0.1.0-WRONG"
        item["SK"] = f"PREDICTION#{item['timestamp']}#pred-v0.1.0-WRONG"
    elif mutation == "window_id":
        item["window_id"] = "WINDOW-SIM-DEVICE-001-WRONG"
    elif mutation == "model_version":
        item["model_version"] = "v9.9.9"
    elif mutation == "PK":
        item["PK"] = "DEVICE#SIM-DEVICE-002"
    elif mutation == "SK":
        item["SK"] = "PREDICTION#wrong#wrong"
    elif mutation == "window_start":
        item["window_start"] = "2026-12-18T10:29:00.000000Z"
    elif mutation == "missing_window_id":
        del item["window_id"]

    table = FakeDynamoDBTable([
        {"Items": [item]},
        {"Items": readings},
    ])
    with pytest.raises(CloudRepositoryDataError, match=match):
        repository(table=table).get_prediction_latest("SIM-DEVICE-001")


def test_cloud_repository_accepts_valid_error_prediction():
    source = MockRepository()
    prediction = dict(source.predictions[-1])
    prediction["estimated_glucose_mg_dl"] = None
    prediction["prediction_status"] = "error"
    item = stored_prediction(prediction, "SIM-DEVICE-001")
    readings = [
        stored_reading(reading)
        for reading in source.readings
        if reading["reading_id"] in prediction["reading_ids"]
    ]
    table = FakeDynamoDBTable([
        {"Items": [item]},
        {"Items": readings},
    ])

    result = repository(table=table).get_prediction_latest("SIM-DEVICE-001")

    assert result["prediction_status"] == "error"
    assert result["estimated_glucose_mg_dl"] is None


def test_cloud_repository_loads_evaluation_and_manifest_from_s3_artifacts():
    root = Path(__file__).resolve().parents[2]
    version = "v0.1.0"
    metrics = (root / "ml" / "artifacts" / version / "metrics.json").read_bytes()
    manifest = (root / "ml" / "artifacts" / version / "manifest.json").read_bytes()
    s3 = FakeS3(
        {
            f"evaluation/{version}/metrics.json": metrics,
            f"models/{version}/manifest.json": manifest,
        }
    )

    result = repository(s3=s3).get_evaluation()

    assert result["model_version"] == version
    assert result["models"]["cnn_attention_random_forest"]["test"]["sample_count"] > 0
    assert result["synthetic_data_indicator"] == "SIMULATED_ESTIMATE"
    assert len(s3.requests) == 2


def test_cloud_health_does_not_claim_worker_connectivity():
    version = "v0.1.0"
    root = Path(__file__).resolve().parents[2]
    s3 = FakeS3(
        {
            f"evaluation/{version}/metrics.json": (
                root / "ml" / "artifacts" / version / "metrics.json"
            ).read_bytes(),
            f"models/{version}/manifest.json": (
                root / "ml" / "artifacts" / version / "manifest.json"
            ).read_bytes(),
        }
    )
    table = FakeDynamoDBTable()

    health = repository(table=table, s3=s3).get_health()

    assert health["status"] == "ok"
    assert health["aws_connected"] is True
    assert health["ml_inference_connected"] is False
    assert table.get_request["ConsistentRead"] is True


def test_aws_client_errors_are_explicit_unavailable_errors():
    failure = ClientError(
        {"Error": {"Code": "AccessDenied", "Message": "denied"}},
        "Query",
    )
    table = FakeDynamoDBTable(failure=failure)

    with pytest.raises(CloudRepositoryUnavailableError):
        repository(table=table).get_readings(
            "SIM-DEVICE-001",
            datetime.now(timezone.utc),
            None,
            1,
        )


def test_cloud_api_returns_structured_503_without_mock_fallback():
    failure = ClientError(
        {"Error": {"Code": "AccessDenied", "Message": "denied"}},
        "Query",
    )
    cloud = repository(table=FakeDynamoDBTable(failure=failure))
    with TestClient(create_app(repository=cloud)) as client:
        response = client.get(
            "/api/v1/readings/history",
            params={"device_id": "SIM-DEVICE-001", "limit": 1},
        )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SERVICE_UNAVAILABLE"
    assert response.json()["error"]["request_id"]


def test_invalid_s3_evaluation_json_is_not_replaced_with_mock_data():
    s3 = FakeS3(
        {
            "evaluation/v0.1.0/metrics.json": b"not-json",
        }
    )

    with pytest.raises(CloudRepositoryDataError, match="valid JSON"):
        repository(s3=s3).get_evaluation()
