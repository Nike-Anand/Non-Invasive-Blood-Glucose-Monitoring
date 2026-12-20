import os
import time
from decimal import Decimal
from typing import Any, Mapping

from cloud.ingestion import IngestionValidationError, validate_iot_event


DYNAMODB_TABLE_ENV_VAR = "DYNAMODB_TABLE_NAME"
DEFAULT_DYNAMODB_TABLE_NAME = "GlucoseOperational"
TTL_ATTRIBUTE_NAME = "ttl"
TTL_SECONDS = 30 * 24 * 60 * 60
INGESTION_STATUS_ATTRIBUTE = "ingestion_status"
INGESTION_STATUS_VALUE = "stored"


class DynamoDBConfigurationError(RuntimeError):
    """Raised when the DynamoDB table name configuration is invalid."""


class DynamoDBIngestionConflictError(RuntimeError):
    """Raised when an existing DynamoDB key contains different sensor data."""


def build_dynamodb_keys(reading: Mapping[str, Any]) -> dict[str, str]:
    return {
        "PK": f"DEVICE#{reading['device_id']}",
        "SK": (
            f"READING#{reading['timestamp']}#{reading['reading_id']}"
        ),
    }


def _validate_reading(reading: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(reading, Mapping):
        validate_iot_event(reading)
        raise IngestionValidationError("sensor payload must be a JSON object")
    if "topic" in reading:
        raise IngestionValidationError("sensor payload must not include topic")

    reading_event = dict(reading)
    reading_event["topic"] = (
        f"glucose/simulator/{reading_event.get('device_id')}/readings"
    )
    return validate_iot_event(reading_event)


def _resolve_table_name(table_name: str | None) -> str:
    if table_name is None:
        configured_name = os.environ.get(
            DYNAMODB_TABLE_ENV_VAR,
            DEFAULT_DYNAMODB_TABLE_NAME,
        )
    else:
        configured_name = table_name

    if (
        not isinstance(configured_name, str)
        or not configured_name
        or not configured_name.strip()
        or configured_name != configured_name.strip()
    ):
        raise DynamoDBConfigurationError(
            f"Set a valid table name using {DYNAMODB_TABLE_ENV_VAR}"
        )
    return configured_name


def _create_dynamodb_table(table_name: str):
    import boto3

    return boto3.resource("dynamodb").Table(table_name)


def get_dynamodb_table(table_name: str | None = None):
    """Return the configured table resource for persistence and reads."""
    return _create_dynamodb_table(_resolve_table_name(table_name))


def _ddb_value(value: Any) -> Any:
    if isinstance(value, float):
        return Decimal(str(value))
    return value


def _build_item(reading: Mapping[str, Any], now_epoch: int) -> dict[str, Any]:
    item = {
        **build_dynamodb_keys(reading),
        **{key: _ddb_value(value) for key, value in reading.items()},
        INGESTION_STATUS_ATTRIBUTE: INGESTION_STATUS_VALUE,
        TTL_ATTRIBUTE_NAME: now_epoch + TTL_SECONDS,
    }
    return item


def _conditional_put_failed(error: Exception) -> bool:
    response = getattr(error, "response", None)
    if not isinstance(response, Mapping):
        return False
    details = response.get("Error", {})
    return (
        isinstance(details, Mapping)
        and details.get("Code") == "ConditionalCheckFailedException"
    )


def _same_value(expected: Any, actual: Any) -> bool:
    if isinstance(expected, (int, float, Decimal)) and not isinstance(expected, bool):
        if not isinstance(actual, (int, float, Decimal)) or isinstance(actual, bool):
            return False
        return Decimal(str(expected)) == Decimal(str(actual))
    return expected == actual


def _existing_item_matches(
    existing: Any,
    expected_attributes: Mapping[str, Any],
) -> bool:
    if not isinstance(existing, Mapping):
        return False
    return all(
        field in existing and _same_value(value, existing[field])
        for field, value in expected_attributes.items()
    )


def persist_validated_reading(
    reading: Mapping[str, Any],
    *,
    dynamodb_table: Any = None,
    table_name: str | None = None,
    now_epoch: int | None = None,
) -> str:
    """Validate and conditionally persist one sensor reading."""
    validated_reading = _validate_reading(reading)
    resolved_table_name = _resolve_table_name(table_name)
    table = (
        dynamodb_table
        if dynamodb_table is not None
        else _create_dynamodb_table(resolved_table_name)
    )
    write_epoch = int(time.time()) if now_epoch is None else now_epoch
    item = _build_item(validated_reading, write_epoch)
    keys = {"PK": item["PK"], "SK": item["SK"]}
    condition = "attribute_not_exists(PK) AND attribute_not_exists(SK)"

    try:
        table.put_item(Item=item, ConditionExpression=condition)
    except Exception as error:
        if not _conditional_put_failed(error):
            raise

        response = table.get_item(Key=keys, ConsistentRead=True)
        existing = response.get("Item")
        if existing is None:
            raise
        expected_attributes = {**keys, **validated_reading}
        if _existing_item_matches(existing, expected_attributes):
            return "replayed"
        raise DynamoDBIngestionConflictError(
            f"Existing DynamoDB item has different sensor content: {keys['PK']} {keys['SK']}"
        ) from error

    return "created"
