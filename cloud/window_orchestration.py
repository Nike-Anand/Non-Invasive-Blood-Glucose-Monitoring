import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Mapping, Sequence

from jsonschema import Draft202012Validator, FormatChecker

from cloud.dynamodb_storage import build_dynamodb_keys
from cloud.ingestion import IngestionValidationError, validate_iot_event


_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_SENSOR_SCHEMA_PATH = _PROJECT_ROOT / "contracts" / "sensor_data.schema.json"
_ML_INPUT_SCHEMA_PATH = _PROJECT_ROOT / "contracts" / "ml_input.schema.json"
_SENSOR_SCHEMA = json.loads(_SENSOR_SCHEMA_PATH.read_text(encoding="utf-8"))
_ML_INPUT_SCHEMA = json.loads(_ML_INPUT_SCHEMA_PATH.read_text(encoding="utf-8"))
Draft202012Validator.check_schema(_ML_INPUT_SCHEMA)
_ML_INPUT_VALIDATOR = Draft202012Validator(
    _ML_INPUT_SCHEMA,
    format_checker=FormatChecker(),
)

WINDOW_SIZE = 60
SAMPLE_INTERVAL_SECONDS = 5
WINDOW_CONTEXT_SECONDS = (WINDOW_SIZE - 1) * SAMPLE_INTERVAL_SECONDS
DEFAULT_QUERY_MAX_RECORDS = 119
MIN_QUERY_MAX_RECORDS = WINDOW_SIZE
MAX_QUERY_MAX_RECORDS = 1000
_SENSOR_FIELDS = tuple(_SENSOR_SCHEMA["properties"])
_ALLOWED_STORED_FIELDS = frozenset(
    (*_SENSOR_FIELDS, "PK", "SK", "ttl", "ingestion_status")
)
_FEATURE_FIELDS = tuple(
    _ML_INPUT_SCHEMA["properties"]["features"]["items"]["required"]
)


class WindowOrchestrationError(ValueError):
    """Raised when stored readings cannot form a valid ML input window."""


class ReadingConflictError(WindowOrchestrationError):
    """Raised when one reading ID refers to conflicting sensor payloads."""


def _json_number(value: Any) -> Any:
    if isinstance(value, Decimal):
        try:
            converted = float(value)
            round_trip = Decimal(str(converted))
        except (InvalidOperation, OverflowError, ValueError) as error:
            raise WindowOrchestrationError(
                "stored numeric value cannot be represented safely"
            ) from error
        if not round_trip.is_finite() or round_trip != value:
            raise WindowOrchestrationError(
                "stored numeric value cannot be represented without precision loss"
            )
        return converted
    return value


def _validate_stored_reading(record: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(record, Mapping):
        raise WindowOrchestrationError("DynamoDB reading must be an object")
    extra_fields = set(record) - _ALLOWED_STORED_FIELDS
    if extra_fields:
        raise WindowOrchestrationError(
            f"unexpected DynamoDB reading attributes: {sorted(extra_fields)}"
        )
    ttl = record.get("ttl")
    if isinstance(ttl, Decimal) and not ttl.is_finite():
        raise WindowOrchestrationError(
            "DynamoDB ttl must be Unix epoch seconds"
        )
    if (
        isinstance(ttl, bool)
        or not isinstance(ttl, (int, Decimal))
        or ttl < 0
        or ttl != int(ttl)
    ):
        raise WindowOrchestrationError("DynamoDB ttl must be Unix epoch seconds")
    if record.get("ingestion_status") != "stored":
        raise WindowOrchestrationError(
            "DynamoDB ingestion_status must be 'stored'"
        )

    sensor_payload = {
        field: _json_number(record[field])
        for field in _SENSOR_FIELDS
        if field in record
    }
    event = {
        **sensor_payload,
        "topic": (
            f"glucose/simulator/{sensor_payload.get('device_id')}/readings"
        ),
    }
    try:
        reading = validate_iot_event(event)
    except IngestionValidationError as error:
        raise WindowOrchestrationError(
            f"invalid stored sensor reading: {error}"
        ) from error

    expected_keys = build_dynamodb_keys(reading)
    if record.get("PK") != expected_keys["PK"] or record.get("SK") != expected_keys["SK"]:
        raise WindowOrchestrationError(
            f"stored DynamoDB keys do not match reading {reading['reading_id']}"
        )
    return reading


def _same_value(left: Any, right: Any) -> bool:
    if isinstance(left, (int, float, Decimal)) and not isinstance(left, bool):
        if not isinstance(right, (int, float, Decimal)) or isinstance(right, bool):
            return False
        return Decimal(str(left)) == Decimal(str(right))
    return left == right


def _same_reading(left: Mapping[str, Any], right: Mapping[str, Any]) -> bool:
    return all(
        field in right and _same_value(value, right[field])
        for field, value in left.items()
    ) and len(left) == len(right)


def _parse_canonical_timestamp(timestamp: str) -> datetime:
    return datetime.fromisoformat(timestamp[:-1] + "+00:00")


def _format_canonical_timestamp(timestamp: datetime) -> str:
    return (
        timestamp.astimezone(timezone.utc)
        .isoformat(timespec="microseconds")
        .replace("+00:00", "Z")
    )


def _make_window(
    device_id: str,
    readings: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    reading_ids = [reading["reading_id"] for reading in readings]
    window_id = window_id_for_readings(device_id, reading_ids)
    window = {
        "window_id": window_id,
        "device_id": device_id,
        "window_start": readings[0]["timestamp"],
        "window_end": readings[-1]["timestamp"],
        "sampling_interval_seconds": SAMPLE_INTERVAL_SECONDS,
        "reading_ids": reading_ids,
        "features": [
            {field: reading[field] for field in _FEATURE_FIELDS}
            for reading in readings
        ],
    }
    errors = sorted(
        _ML_INPUT_VALIDATOR.iter_errors(window),
        key=lambda error: tuple(str(part) for part in error.absolute_path),
    )
    if errors:
        error = errors[0]
        location = ".".join(str(part) for part in error.absolute_path) or "<root>"
        raise WindowOrchestrationError(
            f"generated ML input is invalid at {location}: {error.message}"
        )
    return window


def window_id_for_readings(
    device_id: str,
    reading_ids: Sequence[str],
) -> str:
    if not isinstance(device_id, str) or not device_id:
        raise WindowOrchestrationError("window device ID is invalid")
    if (
        not isinstance(reading_ids, Sequence)
        or isinstance(reading_ids, (str, bytes))
        or len(reading_ids) != WINDOW_SIZE
        or len(set(reading_ids)) != WINDOW_SIZE
    ):
        raise WindowOrchestrationError(
            "window must contain exactly 60 unique reading IDs"
        )
    identity = json.dumps(
        [device_id, reading_ids],
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    return f"WINDOW-{device_id}-{hashlib.sha256(identity).hexdigest()}"


def build_windows(
    records: Sequence[Mapping[str, Any]],
    *,
    device_id: str | None = None,
    containing_reading_id: str | None = None,
    trigger_timestamp: str | None = None,
) -> list[dict[str, Any]]:
    """Build every complete rolling window present in stored reading records."""
    trigger_time = None
    if trigger_timestamp is not None:
        try:
            trigger_time = _parse_canonical_timestamp(trigger_timestamp)
        except (TypeError, ValueError) as error:
            raise WindowOrchestrationError(
                "trigger timestamp must use canonical UTC microsecond format"
            ) from error

    unique_readings: dict[str, dict[str, Any]] = {}
    for record in records:
        reading = _validate_stored_reading(record)
        if device_id is not None and reading["device_id"] != device_id:
            raise WindowOrchestrationError(
                "all readings in a window must belong to the requested device"
            )
        existing = unique_readings.get(reading["reading_id"])
        if existing is not None:
            if not _same_reading(existing, reading):
                raise ReadingConflictError(
                    f"conflicting payloads for reading {reading['reading_id']}"
                )
            continue
        unique_readings[reading["reading_id"]] = reading

    if not unique_readings:
        return []

    device_ids = {reading["device_id"] for reading in unique_readings.values()}
    if len(device_ids) != 1:
        raise WindowOrchestrationError(
            "all readings in a window must belong to the same device"
        )
    resolved_device_id = next(iter(device_ids))

    ordered = sorted(
        unique_readings.values(),
        key=lambda reading: (
            _parse_canonical_timestamp(reading["timestamp"]),
            reading["reading_id"],
        ),
    )
    timestamps = [
        _parse_canonical_timestamp(reading["timestamp"])
        for reading in ordered
    ]
    for index in range(1, len(ordered)):
        if timestamps[index] == timestamps[index - 1]:
            raise WindowOrchestrationError(
                "distinct reading IDs share the same timestamp"
            )

    windows = []
    for start in range(max(0, len(ordered) - WINDOW_SIZE + 1)):
        end = start + WINDOW_SIZE
        candidate = ordered[start:end]
        if containing_reading_id is not None and not any(
            reading["reading_id"] == containing_reading_id
            for reading in candidate
        ):
            continue
        candidate_timestamps = timestamps[start:end]
        if (
            trigger_time is not None
            and candidate_timestamps[-1] > trigger_time
        ):
            continue
        if any(
            current - previous != timedelta(seconds=SAMPLE_INTERVAL_SECONDS)
            for previous, current in zip(
                candidate_timestamps,
                candidate_timestamps[1:],
            )
        ):
            continue
        windows.append(_make_window(resolved_device_id, candidate))
    return windows


def query_readings_for_window(
    dynamodb_table: Any,
    device_id: str,
    center_timestamp: str,
    *,
    max_records: int | None = None,
) -> list[dict[str, Any]]:
    """Query this device's stored readings in the maximum window time span."""
    if max_records is None:
        configured_limit = os.environ.get(
            "WINDOW_MAX_RECORDS",
            str(DEFAULT_QUERY_MAX_RECORDS),
        )
        try:
            max_records = int(configured_limit)
        except (TypeError, ValueError) as error:
            raise WindowOrchestrationError(
                "WINDOW_MAX_RECORDS must be an integer"
            ) from error
    if (
        not isinstance(max_records, int)
        or isinstance(max_records, bool)
        or not MIN_QUERY_MAX_RECORDS <= max_records <= MAX_QUERY_MAX_RECORDS
    ):
        raise WindowOrchestrationError(
            f"query limit must be between {MIN_QUERY_MAX_RECORDS} "
            f"and {MAX_QUERY_MAX_RECORDS}"
        )
    center = _parse_canonical_timestamp(center_timestamp)
    start = _format_canonical_timestamp(
        center - timedelta(seconds=WINDOW_CONTEXT_SECONDS)
    )
    end = _format_canonical_timestamp(
        center + timedelta(seconds=WINDOW_CONTEXT_SECONDS)
    )
    query = {
        "KeyConditionExpression": (
            "#pk = :pk AND #sk BETWEEN :start AND :end"
        ),
        "ExpressionAttributeNames": {"#pk": "PK", "#sk": "SK"},
        "ExpressionAttributeValues": {
            ":pk": f"DEVICE#{device_id}",
            ":start": f"READING#{start}#",
            ":end": f"READING#{end}#\uffff",
        },
        "ConsistentRead": True,
        "ScanIndexForward": True,
    }
    records = []
    while True:
        query["Limit"] = min(max_records - len(records) + 1, 1000)
        response = dynamodb_table.query(**query)
        if not isinstance(response, Mapping):
            raise WindowOrchestrationError(
                "DynamoDB query response must be an object"
            )
        if "Items" not in response:
            raise WindowOrchestrationError(
                "DynamoDB query response is missing Items"
            )
        items = response["Items"]
        if not isinstance(items, list):
            raise WindowOrchestrationError(
                "DynamoDB query Items must be a list"
            )
        records.extend(items)
        if len(records) > max_records:
            raise WindowOrchestrationError(
                f"DynamoDB query exceeded the {max_records}-record limit"
            )
        last_key = response.get("LastEvaluatedKey")
        if not last_key:
            return records
        if query.get("ExclusiveStartKey") == last_key:
            raise WindowOrchestrationError(
                "DynamoDB query returned a repeated pagination key"
            )
        query["ExclusiveStartKey"] = last_key


def orchestrate_windows_for_reading(
    dynamodb_table: Any,
    reading: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Build rolling windows containing a newly persisted or replayed reading."""
    event = {
        **reading,
        "topic": f"glucose/simulator/{reading.get('device_id')}/readings",
    }
    trigger = validate_iot_event(event)
    records = query_readings_for_window(
        dynamodb_table,
        trigger["device_id"],
        trigger["timestamp"],
    )
    return build_windows(
        records,
        device_id=trigger["device_id"],
        containing_reading_id=trigger["reading_id"],
        trigger_timestamp=trigger["timestamp"],
    )
