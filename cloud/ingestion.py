import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker


_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_SCHEMA_PATH = _PROJECT_ROOT / "contracts" / "sensor_data.schema.json"
_TOPIC_PATTERN = re.compile(r"glucose/simulator/(SIM-[A-Z0-9-]+)/readings")
_TIMESTAMP_FRACTION_PATTERN = re.compile(
    r"T\d{2}:\d{2}:\d{2}\.(\d+)(?:Z|[+-]\d{2}:\d{2})$"
)

with _SCHEMA_PATH.open(encoding="utf-8") as schema_file:
    _SENSOR_SCHEMA = json.load(schema_file)

Draft202012Validator.check_schema(_SENSOR_SCHEMA)
_SENSOR_VALIDATOR = Draft202012Validator(
    _SENSOR_SCHEMA,
    format_checker=FormatChecker(),
)


class IngestionValidationError(ValueError):
    """Raised when an IoT Rule event does not match the ingestion contract."""


def validate_iot_event(event: Any) -> dict[str, Any]:
    """Validate an IoT Rule event and return its canonical sensor reading."""
    if not isinstance(event, dict):
        raise IngestionValidationError("IoT Rule event must be a JSON object")

    topic = event.get("topic")
    if not isinstance(topic, str):
        raise IngestionValidationError("IoT Rule event must include a string topic")

    topic_match = _TOPIC_PATTERN.fullmatch(topic)
    if topic_match is None:
        raise IngestionValidationError(
            "topic must match glucose/simulator/<device_id>/readings"
        )

    reading = {key: value for key, value in event.items() if key != "topic"}
    errors = sorted(
        _SENSOR_VALIDATOR.iter_errors(reading),
        key=lambda error: tuple(str(part) for part in error.absolute_path),
    )
    if errors:
        error = errors[0]
        location = ".".join(str(part) for part in error.absolute_path) or "<root>"
        raise IngestionValidationError(
            f"invalid sensor payload at {location}: {error.message}"
        )

    if reading["device_id"] != topic_match.group(1):
        raise IngestionValidationError(
            "topic device_id must match payload device_id"
        )

    timestamp = reading["timestamp"]
    try:
        parsed_timestamp = datetime.fromisoformat(
            timestamp[:-1] + "+00:00" if timestamp.endswith("Z") else timestamp
        )
    except ValueError as error:
        raise IngestionValidationError(
            "timestamp must be an ISO-8601 UTC date-time"
        ) from error

    if (
        parsed_timestamp.tzinfo is None
        or parsed_timestamp.utcoffset() is None
        or parsed_timestamp.utcoffset().total_seconds() != 0
        or timestamp.endswith("-00:00")
    ):
        raise IngestionValidationError(
            "timestamp must identify UTC using Z or a zero UTC offset"
        )

    fraction_match = _TIMESTAMP_FRACTION_PATTERN.search(timestamp)
    if fraction_match is not None:
        fraction = fraction_match.group(1)
        if len(fraction) > 6 and any(digit != "0" for digit in fraction[6:]):
            raise IngestionValidationError(
                "timestamp precision must not exceed microseconds"
            )

    canonical_timestamp = (
        parsed_timestamp.astimezone(timezone.utc)
        .isoformat(timespec="microseconds")
        .replace("+00:00", "Z")
    )
    canonical_reading = dict(reading)
    canonical_reading["timestamp"] = canonical_timestamp
    return canonical_reading
