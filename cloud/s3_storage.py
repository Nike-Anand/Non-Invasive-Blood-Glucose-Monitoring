import json
import os
import re
from datetime import datetime
from typing import Any, Mapping

from cloud.ingestion import IngestionValidationError, validate_iot_event


S3_BUCKET_ENV_VAR = "S3_BUCKET_NAME"
READING_IDENTITY_PREFIX = "reading-id-registry"
_TIMESTAMP_PATTERN = re.compile(
    r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z"
)


class S3ConfigurationError(RuntimeError):
    """Raised when the S3 bucket configuration is missing or invalid."""


class IngestionConflictError(RuntimeError):
    """Raised when an existing S3 object has different sensor content."""


class ReadingIdentityConflictError(IngestionConflictError):
    """Raised when a globally registered reading ID is reused inconsistently."""

    code = "READING_ID_CONFLICT"

    def __init__(self, reading_id: str):
        self.reading_id = reading_id
        super().__init__(
            f"Reading ID {reading_id} is already registered to different sensor content"
        )


class _DuplicateJsonKeyError(ValueError):
    pass


def build_reading_identity_key(reading: Mapping[str, Any]) -> str:
    """Build the global, timestamp-independent reading identity key."""
    return f"{READING_IDENTITY_PREFIX}/{reading['reading_id']}.json"


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateJsonKeyError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def build_s3_object_key(reading: Mapping[str, Any]) -> str:
    """Build the contract key using the canonical UTC timestamp component."""
    timestamp = reading["timestamp"]
    if _TIMESTAMP_PATTERN.fullmatch(timestamp) is None:
        raise ValueError("timestamp must use canonical UTC microsecond format")

    utc_timestamp = datetime.fromisoformat(timestamp[:-1] + "+00:00")

    return (
        f"sensor-history/year={utc_timestamp.year:04d}/"
        f"month={utc_timestamp.month:02d}/day={utc_timestamp.day:02d}/"
        f"device={reading['device_id']}/{timestamp}/"
        f"{reading['reading_id']}.json"
    )


def _resolve_bucket_name(bucket_name: str | None) -> str:
    configured_name = (
        os.environ.get(S3_BUCKET_ENV_VAR) if bucket_name is None else bucket_name
    )
    if (
        not isinstance(configured_name, str)
        or not configured_name
        or not configured_name.strip()
        or configured_name != configured_name.strip()
    ):
        raise S3ConfigurationError(
            f"Set a valid bucket name using {S3_BUCKET_ENV_VAR}"
        )
    return configured_name


def _create_s3_client():
    import boto3

    return boto3.client("s3")


def _canonical_json(value: Any) -> bytes:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def _conditional_put_failed(error: Exception) -> bool:
    response = getattr(error, "response", None)
    if not isinstance(response, Mapping):
        return False

    error_details = response.get("Error", {})
    metadata = response.get("ResponseMetadata", {})
    code = error_details.get("Code") if isinstance(error_details, Mapping) else None
    status = metadata.get("HTTPStatusCode") if isinstance(metadata, Mapping) else None
    return code in {"PreconditionFailed", "412"} or status == 412


def _existing_object_matches(
    s3_client: Any,
    bucket_name: str,
    object_key: str,
    reading: Mapping[str, Any],
) -> bool:
    response = s3_client.get_object(Bucket=bucket_name, Key=object_key)
    body = response["Body"]
    try:
        existing = json.load(body, object_pairs_hook=_reject_duplicate_json_keys)
    except (
        json.JSONDecodeError,
        UnicodeDecodeError,
        TypeError,
        RecursionError,
        _DuplicateJsonKeyError,
    ):
        return False
    finally:
        close = getattr(body, "close", None)
        if callable(close):
            close()

    try:
        return _canonical_json(existing) == _canonical_json(dict(reading))
    except (TypeError, ValueError):
        return False


def _claim_reading_identity(
    s3_client: Any,
    bucket_name: str,
    reading: Mapping[str, Any],
    readable_body: bytes,
) -> str:
    identity_key = build_reading_identity_key(reading)
    try:
        s3_client.put_object(
            Bucket=bucket_name,
            Key=identity_key,
            Body=readable_body,
            ContentType="application/json",
            IfNoneMatch="*",
        )
    except Exception as error:
        if not _conditional_put_failed(error):
            raise
        if _existing_object_matches(
            s3_client,
            bucket_name,
            identity_key,
            reading,
        ):
            return "replayed"
        raise ReadingIdentityConflictError(reading["reading_id"]) from error
    return "created"


def persist_validated_reading(
    reading: Mapping[str, Any],
    *,
    s3_client: Any = None,
    bucket_name: str | None = None,
) -> str:
    """Validate and persist a sensor payload without overwriting."""
    if not isinstance(reading, Mapping):
        validate_iot_event(reading)
        raise IngestionValidationError("sensor payload must be a JSON object")
    if "topic" in reading:
        raise IngestionValidationError("sensor payload must not include topic")

    reading_event = dict(reading)
    reading_event["topic"] = (
        f"glucose/simulator/{reading_event.get('device_id')}/readings"
    )
    validated_reading = validate_iot_event(reading_event)
    resolved_bucket = _resolve_bucket_name(bucket_name)
    client = s3_client if s3_client is not None else _create_s3_client()
    readable_body = (
        json.dumps(
            validated_reading,
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
            allow_nan=False,
        )
        + "\n"
    ).encode("utf-8")

    _claim_reading_identity(
        client,
        resolved_bucket,
        validated_reading,
        readable_body,
    )
    object_key = build_s3_object_key(validated_reading)
    try:
        client.put_object(
            Bucket=resolved_bucket,
            Key=object_key,
            Body=readable_body,
            ContentType="application/json",
            IfNoneMatch="*",
        )
    except Exception as error:
        if not _conditional_put_failed(error):
            raise
        if _existing_object_matches(
            client,
            resolved_bucket,
            object_key,
            validated_reading,
        ):
            return "replayed"
        raise IngestionConflictError(
            f"Existing S3 object has different sensor content: {object_key}"
        ) from error

    return "created"
