import io
import json
from copy import deepcopy

import pytest

from cloud.ingestion import IngestionValidationError, validate_iot_event
from cloud.lambda_handler import WindowDeliveryConfigurationError, handler


def valid_event():
    return {
        "topic": "glucose/simulator/SIM-DEVICE-001/readings",
        "reading_id": "READING-SIM-DEVICE-001-20261218T103000Z-000001",
        "device_id": "SIM-DEVICE-001",
        "timestamp": "2026-12-18T10:30:00Z",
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


def test_valid_iot_rule_event_returns_sensor_payload():
    event = valid_event()
    expected = {key: value for key, value in event.items() if key != "topic"}
    expected["timestamp"] = "2026-12-18T10:30:00.000000Z"

    assert validate_iot_event(event) == expected


def test_validation_does_not_mutate_the_original_event():
    event = valid_event()
    original = deepcopy(event)

    validate_iot_event(event)

    assert event == original


def test_lambda_handler_reports_success_only_after_s3_persistence():
    class S3Client:
        def put_object(self, **kwargs):
            self.put_request = kwargs

    class DynamoDBTable:
        def __init__(self):
            self.items = []

        def put_item(self, **kwargs):
            self.put_request = kwargs
            self.items.append(kwargs["Item"])

        def query(self, **kwargs):
            self.query_request = kwargs
            return {"Items": self.items}

    s3_client = S3Client()
    dynamodb_table = DynamoDBTable()
    assert handler(
        valid_event(),
        s3_client=s3_client,
        bucket_name="test-bucket",
        dynamodb_table=dynamodb_table,
    ) == {
        "status": "persisted",
        "reading_id": "READING-SIM-DEVICE-001-20261218T103000Z-000001",
        "s3_outcome": "created",
        "dynamodb_outcome": "created",
        "ready_windows": [],
    }
    assert s3_client.put_request["IfNoneMatch"] == "*"
    assert dynamodb_table.put_request["ConditionExpression"] == (
        "attribute_not_exists(PK) AND attribute_not_exists(SK)"
    )


def test_lambda_handler_reports_replay_only_after_existing_object_verification():
    class S3ClientError(Exception):
        response = {
            "Error": {"Code": "PreconditionFailed"},
            "ResponseMetadata": {"HTTPStatusCode": 412},
        }

    class S3Client:
        def __init__(self):
            self.calls = []

        def put_object(self, **kwargs):
            self.calls.append("put_object")
            raise S3ClientError()

        def get_object(self, **kwargs):
            self.calls.append("get_object")
            sensor_reading = validate_iot_event(valid_event())
            return {
                "Body": io.BytesIO(
                    json.dumps(sensor_reading).encode("utf-8")
                )
            }

    class DynamoDBTable:
        def __init__(self):
            self.items = []

        def put_item(self, **kwargs):
            self.put_request = kwargs
            self.items.append(kwargs["Item"])

        def query(self, **kwargs):
            return {"Items": self.items}

    s3_client = S3Client()
    dynamodb_table = DynamoDBTable()
    result = handler(
        valid_event(),
        s3_client=s3_client,
        bucket_name="test-bucket",
        dynamodb_table=dynamodb_table,
    )

    assert result == {
        "status": "persisted",
        "reading_id": "READING-SIM-DEVICE-001-20261218T103000Z-000001",
        "s3_outcome": "replayed",
        "dynamodb_outcome": "created",
        "ready_windows": [],
    }
    assert s3_client.calls == [
        "put_object",
        "get_object",
        "put_object",
        "get_object",
    ]
    assert dynamodb_table.put_request["ConditionExpression"] == (
        "attribute_not_exists(PK) AND attribute_not_exists(SK)"
    )


def test_lambda_handler_propagates_409_without_success_response():
    class S3ClientError(Exception):
        response = {
            "Error": {"Code": "ConditionalRequestConflict"},
            "ResponseMetadata": {"HTTPStatusCode": 409},
        }

    class S3Client:
        def __init__(self):
            self.calls = []
            self.error = S3ClientError()

        def put_object(self, **kwargs):
            self.calls.append("put_object")
            raise self.error

        def get_object(self, **kwargs):
            self.calls.append("get_object")
            raise AssertionError("409 must not be treated as an existing object")

    class DynamoDBTable:
        def put_item(self, **kwargs):
            raise AssertionError("DynamoDB must not run after S3 failure")

    s3_client = S3Client()
    with pytest.raises(S3ClientError) as caught:
        handler(
            valid_event(),
            s3_client=s3_client,
            bucket_name="test-bucket",
            dynamodb_table=DynamoDBTable(),
        )

    assert caught.value is s3_client.error
    assert s3_client.calls == ["put_object"]


def test_lambda_handler_does_not_store_invalid_events():
    class S3Client:
        def put_object(self, **kwargs):
            raise AssertionError("invalid event reached S3")

    event = valid_event()
    event["device_id"] = "invalid"

    with pytest.raises(IngestionValidationError):
        handler(
            event,
            s3_client=S3Client(),
            bucket_name="test-bucket",
            dynamodb_table=object(),
        )


def test_handler_does_not_report_success_when_ready_window_cannot_be_queued(
    monkeypatch,
):
    class S3Client:
        def put_object(self, **kwargs):
            return {}

    class DynamoDBTable:
        def put_item(self, **kwargs):
            return {}

    monkeypatch.delenv("WINDOW_QUEUE_URL", raising=False)
    monkeypatch.setattr(
        "cloud.lambda_handler.orchestrate_windows_for_reading",
        lambda table, reading: [{"window_id": "WINDOW-test"}],
    )

    with pytest.raises(WindowDeliveryConfigurationError, match="WINDOW_QUEUE_URL"):
        handler(
            valid_event(),
            s3_client=S3Client(),
            bucket_name="test-bucket",
            dynamodb_table=DynamoDBTable(),
        )


@pytest.mark.parametrize("event", [None, [], "not-an-event"])
def test_rejects_non_object_events(event):
    with pytest.raises(IngestionValidationError, match="JSON object"):
        validate_iot_event(event)


def test_rejects_missing_topic():
    event = valid_event()
    del event["topic"]

    with pytest.raises(IngestionValidationError, match="string topic"):
        validate_iot_event(event)


def test_rejects_missing_sensor_field():
    event = valid_event()
    del event["ppg_ir"]

    with pytest.raises(IngestionValidationError, match="ppg_ir"):
        validate_iot_event(event)


@pytest.mark.parametrize(
    ("field", "value"),
    [("nir_intensity", 1.01), ("signal_quality", 101)],
)
def test_rejects_values_outside_the_sensor_schema(field, value):
    event = valid_event()
    event[field] = value

    with pytest.raises(IngestionValidationError, match=field):
        validate_iot_event(event)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("nir_intensity", 0),
        ("nir_intensity", 1),
        ("ppg_red", 0),
        ("ppg_red", 1),
        ("ppg_ir", 0),
        ("ppg_ir", 1),
        ("temperature_c", 20),
        ("temperature_c", 45),
        ("motion_x", -16),
        ("motion_x", 16),
        ("motion_y", -16),
        ("motion_y", 16),
        ("motion_z", -16),
        ("motion_z", 16),
        ("contact_pressure", 0),
        ("contact_pressure", 1),
        ("signal_quality", 0),
        ("signal_quality", 100),
    ],
)
def test_accepts_inclusive_numeric_boundaries(field, value):
    event = valid_event()
    event[field] = value

    assert validate_iot_event(event)[field] == value


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("nir_intensity", True),
        ("nir_intensity", "0.5"),
        ("signal_quality", True),
        ("signal_quality", 92.5),
    ],
)
def test_rejects_wrong_json_types(field, value):
    event = valid_event()
    event[field] = value

    with pytest.raises(IngestionValidationError, match=field):
        validate_iot_event(event)


@pytest.mark.parametrize(
    "extra_field",
    ["unexpected", "reference_glucose_mg_dl", "simulation_scenario"],
)
def test_rejects_extra_and_synthetic_fields(extra_field):
    event = valid_event()
    event[extra_field] = 123

    with pytest.raises(IngestionValidationError, match="Additional properties"):
        validate_iot_event(event)


@pytest.mark.parametrize(
    "timestamp",
    [
        "not-a-timestamp",
        "2026-12-18T10:30:00",
        "2026-12-18T16:00:00+05:30",
        "2026-12-18T10:30:00-00:00",
        "2026-02-30T10:30:00Z",
    ],
)
def test_rejects_invalid_or_non_utc_timestamps(timestamp):
    event = valid_event()
    event["timestamp"] = timestamp

    with pytest.raises(IngestionValidationError, match="timestamp"):
        validate_iot_event(event)


def test_accepts_explicit_zero_utc_offset():
    event = valid_event()
    event["timestamp"] = "2026-12-18T10:30:00+00:00"

    assert validate_iot_event(event)["timestamp"] == "2026-12-18T10:30:00.000000Z"


@pytest.mark.parametrize(
    ("timestamp", "canonical"),
    [
        ("2026-12-18T10:30:00Z", "2026-12-18T10:30:00.000000Z"),
        ("2026-12-18T10:30:00.1Z", "2026-12-18T10:30:00.100000Z"),
        (
            "2026-12-18T10:30:00.123456000+00:00",
            "2026-12-18T10:30:00.123456Z",
        ),
    ],
)
def test_canonicalizes_utc_timestamps_to_microseconds(timestamp, canonical):
    event = valid_event()
    event["timestamp"] = timestamp

    assert validate_iot_event(event)["timestamp"] == canonical


def test_rejects_timestamp_precision_beyond_microseconds():
    event = valid_event()
    event["timestamp"] = "2026-12-18T10:30:00.1234561Z"

    with pytest.raises(IngestionValidationError, match="precision"):
        validate_iot_event(event)


def test_rejects_invalid_reading_id_using_schema_pattern():
    event = valid_event()
    event["reading_id"] = "reading-lowercase"

    with pytest.raises(IngestionValidationError, match="reading_id"):
        validate_iot_event(event)


def test_rejects_newline_suffixed_reading_id():
    event = valid_event()
    event["reading_id"] += "\n"

    with pytest.raises(IngestionValidationError, match="reading_id"):
        validate_iot_event(event)


def test_rejects_newline_suffixed_device_id():
    event = valid_event()
    event["device_id"] += "\n"
    event["topic"] = "glucose/simulator/" + event["device_id"] + "/readings"

    with pytest.raises(IngestionValidationError, match="device_id"):
        validate_iot_event(event)


@pytest.mark.parametrize(
    "topic",
    [
        "glucose/SIM-DEVICE-001/readings",
        "glucose/simulator/SIM-DEVICE-001",
        "glucose/simulator/a/b/readings",
    ],
)
def test_rejects_invalid_topics(topic):
    event = valid_event()
    event["topic"] = topic

    with pytest.raises(IngestionValidationError, match="topic"):
        validate_iot_event(event)


def test_rejects_newline_suffixed_topic():
    event = valid_event()
    event["topic"] += "\n"

    with pytest.raises(IngestionValidationError, match="topic"):
        validate_iot_event(event)


def test_rejects_topic_and_payload_device_mismatch():
    event = valid_event()
    event["topic"] = "glucose/simulator/SIM-DEVICE-002/readings"

    with pytest.raises(IngestionValidationError, match="must match"):
        validate_iot_event(event)
