import io
import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from cloud.ingestion import IngestionValidationError, validate_iot_event
from cloud.s3_storage import (
    IngestionConflictError,
    ReadingIdentityConflictError,
    S3ConfigurationError,
    build_s3_object_key,
    build_reading_identity_key,
    persist_validated_reading,
)


def valid_event(timestamp="2026-12-18T10:30:00Z"):
    return {
        "topic": "glucose/simulator/SIM-DEVICE-001/readings",
        "reading_id": "READING-SIM-DEVICE-001-20261218T103000Z-000001",
        "device_id": "SIM-DEVICE-001",
        "timestamp": timestamp,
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


class FakeS3Error(Exception):
    def __init__(self, code="PreconditionFailed", status=412):
        super().__init__(code)
        self.response = {
            "Error": {"Code": code},
            "ResponseMetadata": {"HTTPStatusCode": status},
        }


class FakeS3Client:
    def __init__(self):
        self.objects = {}
        self.put_requests = []
        self.get_requests = []
        self.successful_puts = 0
        self.fail_before_write = None
        self.fail_before_write_key = None
        self.fail_after_write = False
        self.fail_after_write_key = None
        self.get_object_failure = None
        self._lock = threading.Lock()

    def put_object(self, **kwargs):
        with self._lock:
            self.put_requests.append(kwargs)
            key = (kwargs["Bucket"], kwargs["Key"])
            should_fail_before = self.fail_before_write is not None and (
                self.fail_before_write_key is None
                or kwargs["Key"] == self.fail_before_write_key
            )
            if should_fail_before:
                error = self.fail_before_write
                self.fail_before_write = None
                raise error
            if key in self.objects:
                raise FakeS3Error()

            self.objects[key] = kwargs["Body"]
            self.successful_puts += 1
            should_fail_after = self.fail_after_write and (
                self.fail_after_write_key is None
                or kwargs["Key"] == self.fail_after_write_key
            )
            if should_fail_after:
                self.fail_after_write = False
                raise TimeoutError("simulated lost S3 response")
        return {"ETag": '"test-etag"'}

    def get_object(self, *, Bucket, Key):
        with self._lock:
            self.get_requests.append({"Bucket": Bucket, "Key": Key})
            if self.get_object_failure is not None:
                raise self.get_object_failure
            return {"Body": io.BytesIO(self.objects[(Bucket, Key)])}

    def history_objects(self):
        return {
            key: body
            for key, body in self.objects.items()
            if key[1].startswith("sensor-history/")
        }


def reading(timestamp="2026-12-18T10:30:00Z"):
    event = valid_event(timestamp)
    return validate_iot_event(event)


def test_builds_key_with_utc_date_partitions_and_canonical_timestamp():
    before_boundary = reading("2026-12-31T23:59:59.125000Z")
    after_boundary = reading("2027-01-01T00:00:00.000+00:00")

    assert build_s3_object_key(before_boundary) == (
        "sensor-history/year=2026/month=12/day=31/"
        "device=SIM-DEVICE-001/2026-12-31T23:59:59.125000Z/"
        "READING-SIM-DEVICE-001-20261218T103000Z-000001.json"
    )
    assert build_s3_object_key(after_boundary) == (
        "sensor-history/year=2027/month=01/day=01/"
        "device=SIM-DEVICE-001/2027-01-01T00:00:00.000000Z/"
        "READING-SIM-DEVICE-001-20261218T103000Z-000001.json"
    )


def test_writes_original_sensor_payload_as_readable_json():
    sensor_reading = reading()
    client = FakeS3Client()

    outcome = persist_validated_reading(
        sensor_reading,
        s3_client=client,
        bucket_name="test-bucket",
    )

    request = next(
        request
        for request in client.put_requests
        if request["Key"].startswith("sensor-history/")
    )
    body = request["Body"].decode("utf-8")
    assert outcome == "created"
    assert request["Bucket"] == "test-bucket"
    assert request["IfNoneMatch"] == "*"
    assert request["ContentType"] == "application/json"
    assert body.startswith("{\n  ")
    assert body.endswith("\n")
    assert json.loads(body) == sensor_reading
    assert "reference_glucose_mg_dl" not in json.loads(body)
    assert "simulation_scenario" not in json.loads(body)


def test_invalid_direct_storage_call_never_invokes_s3():
    client = FakeS3Client()
    invalid_reading = reading()
    invalid_reading["signal_quality"] = 101

    with pytest.raises(IngestionValidationError, match="signal_quality"):
        persist_validated_reading(
            invalid_reading,
            s3_client=client,
            bucket_name="test-bucket",
        )

    assert client.put_requests == []
    assert client.get_requests == []


def test_first_write_creates_identity_and_history_objects():
    client = FakeS3Client()
    sensor_reading = reading()

    assert persist_validated_reading(
        sensor_reading,
        s3_client=client,
        bucket_name="test-bucket",
    ) == "created"
    assert len(client.history_objects()) == 1
    assert len(client.objects) == 2
    assert client.successful_puts == 2
    assert all(
        request["IfNoneMatch"] == "*"
        for request in client.put_requests
    )


def test_identical_replay_does_not_create_another_object():
    client = FakeS3Client()
    sensor_reading = reading()
    kwargs = {"s3_client": client, "bucket_name": "test-bucket"}

    assert persist_validated_reading(sensor_reading, **kwargs) == "created"
    assert persist_validated_reading(sensor_reading, **kwargs) == "replayed"
    assert len(client.put_requests) == 4
    assert client.successful_puts == 2
    assert len(client.history_objects()) == 1
    assert len(client.objects) == 2


def test_conflicting_duplicate_raises_without_overwriting():
    client = FakeS3Client()
    original = reading()
    conflicting_event = valid_event()
    conflicting_event["signal_quality"] = 91
    conflict = validate_iot_event(conflicting_event)
    kwargs = {"s3_client": client, "bucket_name": "test-bucket"}

    persist_validated_reading(original, **kwargs)
    original_objects = dict(client.objects)

    with pytest.raises(ReadingIdentityConflictError, match="already registered"):
        persist_validated_reading(conflict, **kwargs)

    assert client.successful_puts == 2
    assert client.objects == original_objects


@pytest.mark.parametrize(
    "conflicting_event",
    [
        valid_event("2026-12-18T10:30:05Z"),
        {
            **valid_event(),
            "device_id": "SIM-DEVICE-002",
            "topic": "glucose/simulator/SIM-DEVICE-002/readings",
        },
    ],
)
def test_global_reading_id_conflicts_are_detected_before_history_write(
    conflicting_event,
):
    client = FakeS3Client()
    original = reading()
    conflict = validate_iot_event(conflicting_event)
    kwargs = {"s3_client": client, "bucket_name": "test-bucket"}
    persist_validated_reading(original, **kwargs)
    history_before = dict(client.history_objects())

    with pytest.raises(ReadingIdentityConflictError) as caught:
        persist_validated_reading(conflict, **kwargs)

    assert caught.value.code == "READING_ID_CONFLICT"
    assert caught.value.reading_id == original["reading_id"]
    assert client.history_objects() == history_before


def test_conditional_request_conflict_propagates_without_reading_or_success():
    client = FakeS3Client()
    failure = FakeS3Error("ConditionalRequestConflict", 409)
    client.fail_before_write = failure

    with pytest.raises(FakeS3Error, match="ConditionalRequestConflict") as caught:
        persist_validated_reading(
            reading(),
            s3_client=client,
            bucket_name="test-bucket",
        )

    assert caught.value is failure
    assert client.get_requests == []
    assert client.successful_puts == 0


def test_missing_object_after_precondition_failure_propagates():
    client = FakeS3Client()
    precondition_failure = FakeS3Error("PreconditionFailed", 412)
    missing_object = FakeS3Error("NoSuchKey", 404)
    client.fail_before_write = precondition_failure
    client.get_object_failure = missing_object

    with pytest.raises(FakeS3Error, match="NoSuchKey") as caught:
        persist_validated_reading(
            reading(),
            s3_client=client,
            bucket_name="test-bucket",
        )

    assert caught.value is missing_object
    assert len(client.get_requests) == 1
    assert client.successful_puts == 0


@pytest.mark.parametrize(
    "failure",
    [
        FakeS3Error("AccessDenied", 403),
        TimeoutError("temporary GetObject timeout"),
    ],
)
def test_get_object_permission_and_transient_failures_propagate(failure):
    client = FakeS3Client()
    sensor_reading = reading()
    persist_validated_reading(
        sensor_reading,
        s3_client=client,
        bucket_name="test-bucket",
    )
    client.get_object_failure = failure

    with pytest.raises(type(failure)) as caught:
        persist_validated_reading(
            sensor_reading,
            s3_client=client,
            bucket_name="test-bucket",
        )

    assert caught.value is failure
    assert client.successful_puts == 2


def test_malformed_existing_json_is_an_ingestion_conflict():
    client = FakeS3Client()
    sensor_reading = reading()
    object_key = build_s3_object_key(sensor_reading)
    client.objects[("test-bucket", object_key)] = b"{not-json"

    with pytest.raises(IngestionConflictError, match="different sensor content"):
        persist_validated_reading(
            sensor_reading,
            s3_client=client,
            bucket_name="test-bucket",
        )


def test_existing_json_with_duplicate_keys_is_an_ingestion_conflict():
    client = FakeS3Client()
    sensor_reading = reading()
    object_key = build_s3_object_key(sensor_reading)
    body = json.dumps(sensor_reading, indent=2, sort_keys=True)
    body = body.replace(
        '"signal_quality": 92',
        '"signal_quality": 91,\n  "signal_quality": 92',
    )
    client.objects[("test-bucket", object_key)] = (body + "\n").encode("utf-8")

    with pytest.raises(IngestionConflictError, match="different sensor content"):
        persist_validated_reading(
            sensor_reading,
            s3_client=client,
            bucket_name="test-bucket",
        )


def test_transient_s3_failure_propagates_unchanged():
    client = FakeS3Client()
    failure = TimeoutError("temporary S3 timeout")
    client.fail_before_write = failure

    with pytest.raises(TimeoutError, match="temporary S3 timeout") as caught:
        persist_validated_reading(
            reading(),
            s3_client=client,
            bucket_name="test-bucket",
        )

    assert caught.value is failure
    assert client.successful_puts == 0


def test_retry_after_uncertain_history_write_verifies_existing_object():
    client = FakeS3Client()
    client.fail_after_write = True
    sensor_reading = reading()
    client.fail_after_write_key = build_s3_object_key(sensor_reading)
    kwargs = {"s3_client": client, "bucket_name": "test-bucket"}

    with pytest.raises(TimeoutError, match="lost S3 response"):
        persist_validated_reading(sensor_reading, **kwargs)

    assert persist_validated_reading(sensor_reading, **kwargs) == "replayed"
    assert client.successful_puts == 2
    assert len(client.history_objects()) == 1


def test_failure_after_identity_reservation_is_retryable():
    client = FakeS3Client()
    sensor_reading = reading()
    client.fail_after_write = True
    client.fail_after_write_key = build_reading_identity_key(sensor_reading)
    kwargs = {"s3_client": client, "bucket_name": "test-bucket"}

    with pytest.raises(TimeoutError, match="lost S3 response"):
        persist_validated_reading(sensor_reading, **kwargs)

    assert len(client.history_objects()) == 0
    assert persist_validated_reading(sensor_reading, **kwargs) == "created"
    assert len(client.history_objects()) == 1
    assert client.successful_puts == 2


def test_concurrent_conflicting_reading_id_claim_has_one_winner():
    client = FakeS3Client()
    events = (valid_event(), valid_event("2026-12-18T10:30:05Z"))

    def persist(event):
        try:
            return persist_validated_reading(
                validate_iot_event(event),
                s3_client=client,
                bucket_name="test-bucket",
            )
        except ReadingIdentityConflictError:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(persist, events))

    assert sorted(results) == ["conflict", "created"]
    assert len(client.history_objects()) == 1


def test_missing_bucket_configuration_fails_before_s3_call(monkeypatch):
    monkeypatch.delenv("S3_BUCKET_NAME", raising=False)
    client = FakeS3Client()

    with pytest.raises(S3ConfigurationError, match="S3_BUCKET_NAME"):
        persist_validated_reading(reading(), s3_client=client)

    assert client.put_requests == []
