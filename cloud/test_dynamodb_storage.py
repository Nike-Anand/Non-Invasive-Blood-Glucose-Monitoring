import copy
import io
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from cloud.dynamodb_storage import (
    DynamoDBIngestionConflictError,
    build_dynamodb_keys,
    persist_validated_reading,
)
from cloud.ingestion import IngestionValidationError, validate_iot_event
from cloud.lambda_handler import handler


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


def reading():
    return validate_iot_event(valid_event())


class FakeDynamoDBError(Exception):
    def __init__(self, code="ConditionalCheckFailedException"):
        super().__init__(code)
        self.response = {"Error": {"Code": code}}


class FakeDynamoDBTable:
    def __init__(self, calls=None):
        self.items = {}
        self.put_requests = []
        self.get_requests = []
        self.successful_puts = 0
        self.fail_put = None
        self.fail_after_write = None
        self.get_failure = None
        self.calls = calls

    def put_item(self, *, Item, ConditionExpression):
        if self.calls is not None:
            self.calls.append("dynamodb.put")
        self.put_requests.append(
            {"Item": copy.deepcopy(Item), "ConditionExpression": ConditionExpression}
        )
        if self.fail_put is not None:
            error = self.fail_put
            self.fail_put = None
            raise error

        key = (Item["PK"], Item["SK"])
        if key in self.items:
            raise FakeDynamoDBError()

        self.items[key] = copy.deepcopy(Item)
        self.successful_puts += 1
        if self.fail_after_write is not None:
            error = self.fail_after_write
            self.fail_after_write = None
            raise error
        return {}

    def get_item(self, *, Key, ConsistentRead):
        if self.calls is not None:
            self.calls.append("dynamodb.get")
        self.get_requests.append(
            {"Key": dict(Key), "ConsistentRead": ConsistentRead}
        )
        if self.get_failure is not None:
            raise self.get_failure
        item = self.items.get((Key["PK"], Key["SK"]))
        return {"Item": copy.deepcopy(item)} if item is not None else {}

    def query(self, **kwargs):
        if self.calls is not None:
            self.calls.append("dynamodb.query")
        values = kwargs["ExpressionAttributeValues"]
        return {
            "Items": [
                copy.deepcopy(item)
                for item in self.items.values()
                if item["PK"] == values[":pk"]
                and values[":start"] <= item["SK"] <= values[":end"]
            ]
        }


class FakeS3Error(Exception):
    response = {
        "Error": {"Code": "PreconditionFailed"},
        "ResponseMetadata": {"HTTPStatusCode": 412},
    }


class FakeS3Client:
    def __init__(self, calls):
        self.objects = {}
        self.calls = calls
        self.successful_puts = 0

    def put_object(self, **kwargs):
        self.calls.append("s3.put")
        key = (kwargs["Bucket"], kwargs["Key"])
        if key in self.objects:
            raise FakeS3Error()
        self.objects[key] = kwargs["Body"]
        self.successful_puts += 1
        return {}

    def get_object(self, *, Bucket, Key):
        self.calls.append("s3.get")
        return {"Body": io.BytesIO(self.objects[(Bucket, Key)])}


class FakeSQSClient:
    def __init__(self):
        self.messages = []
        self.send_attempts = 0
        self.fail_before_send_number = None
        self.fail_after_send = None

    def send_message(self, **kwargs):
        self.send_attempts += 1
        if self.fail_before_send_number == self.send_attempts:
            self.fail_before_send_number = None
            raise TimeoutError("SQS send failed before acceptance")
        self.messages.append(copy.deepcopy(kwargs))
        if self.fail_after_send is not None:
            error = self.fail_after_send
            self.fail_after_send = None
            raise error
        return {"MessageId": f"message-{len(self.messages)}"}


def test_builds_contract_keys_and_persists_sensor_fields_with_ttl(monkeypatch):
    monkeypatch.setenv("DYNAMODB_TABLE_NAME", "test-table")
    table = FakeDynamoDBTable()
    sensor_reading = reading()
    keys = build_dynamodb_keys(sensor_reading)

    outcome = persist_validated_reading(
        sensor_reading,
        dynamodb_table=table,
        now_epoch=1_000_000,
    )

    assert keys == {
        "PK": "DEVICE#SIM-DEVICE-001",
        "SK": (
            "READING#2026-12-18T10:30:00.000000Z#"
            "READING-SIM-DEVICE-001-20261218T103000Z-000001"
        ),
    }
    item = next(iter(table.items.values()))
    assert outcome == "created"
    assert {key: item[key] for key in ("PK", "SK")} == keys
    for key, value in sensor_reading.items():
        expected = Decimal(str(value)) if isinstance(value, float) else value
        assert item[key] == expected
    assert item["ingestion_status"] == "stored"
    assert item["ttl"] == 1_000_000 + 30 * 24 * 60 * 60
    assert table.put_requests[0]["ConditionExpression"] == (
        "attribute_not_exists(PK) AND attribute_not_exists(SK)"
    )


@pytest.mark.parametrize("now_epoch", [0, 86_399, 2_147_483_647])
def test_ttl_is_exactly_30_days_after_epoch_boundary(now_epoch):
    table = FakeDynamoDBTable()

    persist_validated_reading(
        reading(),
        dynamodb_table=table,
        now_epoch=now_epoch,
    )

    item = next(iter(table.items.values()))
    assert item["ttl"] - now_epoch == 30 * 24 * 60 * 60
    assert isinstance(item["ttl"], int)


def test_identical_key_and_sensor_data_is_replayed_without_overwrite():
    table = FakeDynamoDBTable()
    sensor_reading = reading()

    assert persist_validated_reading(
        sensor_reading,
        dynamodb_table=table,
        now_epoch=100,
    ) == "created"
    original_item = copy.deepcopy(next(iter(table.items.values())))
    assert persist_validated_reading(
        sensor_reading,
        dynamodb_table=table,
        now_epoch=200,
    ) == "replayed"

    assert table.successful_puts == 1
    assert len(table.get_requests) == 1
    assert table.get_requests[0]["ConsistentRead"] is True
    assert next(iter(table.items.values())) == original_item


def test_different_sensor_content_at_same_key_raises_conflict():
    table = FakeDynamoDBTable()
    sensor_reading = reading()
    persist_validated_reading(sensor_reading, dynamodb_table=table, now_epoch=100)
    original_item = copy.deepcopy(next(iter(table.items.values())))
    conflicting_reading = dict(sensor_reading, signal_quality=91)

    with pytest.raises(DynamoDBIngestionConflictError, match="different sensor content"):
        persist_validated_reading(
            conflicting_reading,
            dynamodb_table=table,
            now_epoch=200,
        )

    assert table.successful_puts == 1
    assert next(iter(table.items.values())) == original_item


def test_non_conditional_dynamodb_errors_propagate():
    table = FakeDynamoDBTable()
    failure = RuntimeError("DynamoDB unavailable")
    table.fail_put = failure

    with pytest.raises(RuntimeError, match="DynamoDB unavailable") as caught:
        persist_validated_reading(reading(), dynamodb_table=table, now_epoch=100)

    assert caught.value is failure
    assert table.get_requests == []
    assert table.successful_puts == 0


def test_conditional_failure_with_missing_item_propagates_original_error():
    table = FakeDynamoDBTable()
    failure = FakeDynamoDBError()
    table.fail_put = failure

    with pytest.raises(FakeDynamoDBError) as caught:
        persist_validated_reading(reading(), dynamodb_table=table, now_epoch=100)

    assert caught.value is failure
    assert table.get_requests == [
        {
            "Key": {
                "PK": "DEVICE#SIM-DEVICE-001",
                "SK": (
                    "READING#2026-12-18T10:30:00.000000Z#"
                    "READING-SIM-DEVICE-001-20261218T103000Z-000001"
                ),
            },
            "ConsistentRead": True,
        }
    ]
    assert table.successful_puts == 0


@pytest.mark.parametrize(
    "failure",
    [
        FakeDynamoDBError("AccessDeniedException"),
        TimeoutError("temporary DynamoDB read failure"),
    ],
)
def test_dynamodb_read_failures_propagate_without_replay_success(failure):
    table = FakeDynamoDBTable()
    sensor_reading = reading()
    persist_validated_reading(sensor_reading, dynamodb_table=table, now_epoch=100)
    table.get_failure = failure

    with pytest.raises(type(failure)) as caught:
        persist_validated_reading(
            sensor_reading,
            dynamodb_table=table,
            now_epoch=200,
        )

    assert caught.value is failure
    assert table.successful_puts == 1
    assert len(table.get_requests) == 1
    assert table.get_requests[0]["ConsistentRead"] is True


def test_invalid_reading_does_not_reach_dynamodb():
    table = FakeDynamoDBTable()
    invalid_reading = dict(reading(), signal_quality=101)

    with pytest.raises(IngestionValidationError):
        persist_validated_reading(invalid_reading, dynamodb_table=table)

    assert table.put_requests == []
    assert table.get_requests == []


def test_handler_retries_after_s3_success_and_dynamodb_failure():
    calls = []
    s3_client = FakeS3Client(calls)
    dynamodb_table = FakeDynamoDBTable(calls)
    ddb_failure = RuntimeError("temporary DynamoDB failure")
    dynamodb_table.fail_put = ddb_failure

    with pytest.raises(RuntimeError, match="temporary DynamoDB failure"):
        handler(
            valid_event(),
            s3_client=s3_client,
            bucket_name="test-bucket",
            dynamodb_table=dynamodb_table,
            table_name="test-table",
        )

    assert s3_client.successful_puts == 2
    assert dynamodb_table.successful_puts == 0
    assert calls == ["s3.put", "s3.put", "dynamodb.put"]

    result = handler(
        valid_event(),
        s3_client=s3_client,
        bucket_name="test-bucket",
        dynamodb_table=dynamodb_table,
        table_name="test-table",
    )

    assert result == {
        "status": "persisted",
        "reading_id": "READING-SIM-DEVICE-001-20261218T103000Z-000001",
        "s3_outcome": "replayed",
        "dynamodb_outcome": "created",
        "ready_windows": [],
    }
    assert calls == [
        "s3.put",
        "s3.put",
        "dynamodb.put",
        "s3.put",
        "s3.get",
        "s3.put",
        "s3.get",
        "dynamodb.put",
        "dynamodb.query",
    ]
    assert s3_client.successful_puts == 2
    assert dynamodb_table.successful_puts == 1


def test_handler_replays_dynamodb_after_write_commits_but_response_fails():
    calls = []
    s3_client = FakeS3Client(calls)
    dynamodb_table = FakeDynamoDBTable(calls)
    dynamodb_table.fail_after_write = TimeoutError(
        "DynamoDB write response was lost"
    )

    with pytest.raises(TimeoutError, match="response was lost"):
        handler(
            valid_event(),
            s3_client=s3_client,
            bucket_name="test-bucket",
            dynamodb_table=dynamodb_table,
            table_name="test-table",
        )

    result = handler(
        valid_event(),
        s3_client=s3_client,
        bucket_name="test-bucket",
        dynamodb_table=dynamodb_table,
        table_name="test-table",
    )

    assert result["status"] == "persisted"
    assert result["s3_outcome"] == "replayed"
    assert result["dynamodb_outcome"] == "replayed"
    assert result["ready_windows"] == []
    assert calls == [
        "s3.put",
        "s3.put",
        "dynamodb.put",
        "s3.put",
        "s3.get",
        "s3.put",
        "s3.get",
        "dynamodb.put",
        "dynamodb.get",
        "dynamodb.query",
    ]
    assert s3_client.successful_puts == 2
    assert dynamodb_table.successful_puts == 1


def test_equivalent_timestamp_forms_share_s3_body_and_dynamodb_sort_key():
    calls = []
    s3_client = FakeS3Client(calls)
    dynamodb_table = FakeDynamoDBTable(calls)
    first_event = valid_event()
    equivalent_event = valid_event()
    equivalent_event["timestamp"] = "2026-12-18T10:30:00+00:00"

    first_result = handler(
        first_event,
        s3_client=s3_client,
        bucket_name="test-bucket",
        dynamodb_table=dynamodb_table,
        table_name="test-table",
    )
    second_result = handler(
        equivalent_event,
        s3_client=s3_client,
        bucket_name="test-bucket",
        dynamodb_table=dynamodb_table,
        table_name="test-table",
    )

    assert first_result["s3_outcome"] == "created"
    assert first_result["dynamodb_outcome"] == "created"
    assert second_result["s3_outcome"] == "replayed"
    assert second_result["dynamodb_outcome"] == "replayed"
    assert first_result["ready_windows"] == []
    assert second_result["ready_windows"] == []
    history_object = next(
        (key, body)
        for key, body in s3_client.objects.items()
        if key[1].startswith("sensor-history/")
    )
    object_key, body = history_object
    assert "/2026-12-18T10:30:00.000000Z/" in object_key[1]
    assert json.loads(body)["timestamp"] == "2026-12-18T10:30:00.000000Z"
    stored_item = next(iter(dynamodb_table.items.values()))
    assert stored_item["timestamp"] == "2026-12-18T10:30:00.000000Z"
    assert stored_item["SK"] == (
        "READING#2026-12-18T10:30:00.000000Z#"
        "READING-SIM-DEVICE-001-20261218T103000Z-000001"
    )
    assert dynamodb_table.successful_puts == 1


def test_handler_returns_window_after_the_sixtieth_persisted_reading():
    calls = []
    s3_client = FakeS3Client(calls)
    dynamodb_table = FakeDynamoDBTable(calls)
    sqs_client = FakeSQSClient()
    first_timestamp = datetime(2026, 12, 18, 10, 30, tzinfo=timezone.utc)
    events = []

    for index in range(60):
        event = valid_event()
        event["reading_id"] = (
            f"READING-SIM-DEVICE-001-20261218T103000Z-{index + 1:06d}"
        )
        event["timestamp"] = (
            first_timestamp + timedelta(seconds=index * 5)
        ).strftime("%Y-%m-%dT%H:%M:%SZ")
        events.append(event)
        if index < 59:
            persist_validated_reading(
                validate_iot_event(event),
                dynamodb_table=dynamodb_table,
                now_epoch=100,
            )

    result = handler(
        events[-1],
        s3_client=s3_client,
        bucket_name="test-bucket",
        dynamodb_table=dynamodb_table,
        table_name="test-table",
        sqs_client=sqs_client,
        window_queue_url="https://sqs.example/window-queue",
    )

    assert len(result["ready_windows"]) == 1
    ready_window = result["ready_windows"][0]
    assert ready_window["reading_ids"] == [
        event["reading_id"] for event in events
    ]
    assert ready_window["window_start"] == "2026-12-18T10:30:00.000000Z"
    assert ready_window["window_end"] == "2026-12-18T10:34:55.000000Z"
    assert dynamodb_table.successful_puts == 60
    assert len(sqs_client.messages) == 1
    assert sqs_client.messages[0]["QueueUrl"] == (
        "https://sqs.example/window-queue"
    )
    assert json.loads(sqs_client.messages[0]["MessageBody"]) == ready_window


def test_window_delivery_failure_propagates_and_retry_resends_same_logical_window():
    calls = []
    s3_client = FakeS3Client(calls)
    dynamodb_table = FakeDynamoDBTable(calls)
    sqs_client = FakeSQSClient()
    first_timestamp = datetime(2026, 12, 18, 10, 30, tzinfo=timezone.utc)
    events = []

    for index in range(60):
        event = valid_event()
        event["reading_id"] = (
            f"READING-SIM-DEVICE-001-20261218T103000Z-{index + 1:06d}"
        )
        event["timestamp"] = (
            first_timestamp + timedelta(seconds=index * 5)
        ).strftime("%Y-%m-%dT%H:%M:%SZ")
        events.append(event)
        if index < 59:
            persist_validated_reading(
                validate_iot_event(event),
                dynamodb_table=dynamodb_table,
                now_epoch=100,
            )

    sqs_client.fail_after_send = TimeoutError("SQS acknowledgement lost")
    handler_kwargs = {
        "s3_client": s3_client,
        "bucket_name": "test-bucket",
        "dynamodb_table": dynamodb_table,
        "table_name": "test-table",
        "sqs_client": sqs_client,
        "window_queue_url": "https://sqs.example/window-queue",
    }

    with pytest.raises(TimeoutError, match="acknowledgement lost"):
        handler(events[-1], **handler_kwargs)

    result = handler(events[-1], **handler_kwargs)

    assert result["status"] == "persisted"
    assert result["dynamodb_outcome"] == "replayed"
    assert len(sqs_client.messages) == 2
    first_message = json.loads(sqs_client.messages[0]["MessageBody"])
    second_message = json.loads(sqs_client.messages[1]["MessageBody"])
    assert first_message["window_id"] == second_message["window_id"]
    assert first_message == second_message


def test_partial_multi_window_delivery_retries_with_stable_deduplicable_ids():
    calls = []
    s3_client = FakeS3Client(calls)
    dynamodb_table = FakeDynamoDBTable(calls)
    sqs_client = FakeSQSClient()
    first_timestamp = datetime(2026, 12, 18, 10, 30, tzinfo=timezone.utc)
    events = []

    for index in range(61):
        event = valid_event()
        event["reading_id"] = (
            f"READING-SIM-DEVICE-001-20261218T103000Z-{index + 1:06d}"
        )
        event["timestamp"] = (
            first_timestamp + timedelta(seconds=index * 5)
        ).strftime("%Y-%m-%dT%H:%M:%SZ")
        events.append(event)
        persist_validated_reading(
            validate_iot_event(event),
            dynamodb_table=dynamodb_table,
            now_epoch=100,
        )

    sqs_client.fail_before_send_number = 2
    handler_kwargs = {
        "s3_client": s3_client,
        "bucket_name": "test-bucket",
        "dynamodb_table": dynamodb_table,
        "table_name": "test-table",
        "sqs_client": sqs_client,
        "window_queue_url": "https://sqs.example/window-queue",
    }

    with pytest.raises(TimeoutError, match="before acceptance"):
        handler(events[30], **handler_kwargs)

    assert len(sqs_client.messages) == 1
    first_accepted = json.loads(sqs_client.messages[0]["MessageBody"])

    result = handler(events[30], **handler_kwargs)

    assert result["status"] == "persisted"
    assert len(result["ready_windows"]) == 2
    assert sqs_client.send_attempts == 4
    delivered = [
        json.loads(message["MessageBody"])
        for message in sqs_client.messages
    ]
    assert [window["window_id"] for window in delivered] == [
        first_accepted["window_id"],
        result["ready_windows"][0]["window_id"],
        result["ready_windows"][1]["window_id"],
    ]
    assert delivered[0] == delivered[1]
    assert all(len(window["reading_ids"]) == 60 for window in delivered)

    deduplicated_by_id = {
        window["window_id"]: window
        for window in delivered
    }
    assert set(deduplicated_by_id) == {
        window["window_id"] for window in result["ready_windows"]
    }
    assert deduplicated_by_id[first_accepted["window_id"]] == first_accepted
