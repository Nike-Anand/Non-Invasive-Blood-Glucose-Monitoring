import json
import re
import time
from decimal import Decimal
from pathlib import Path
from typing import Any, Mapping

from jsonschema import Draft202012Validator, FormatChecker

from cloud.window_orchestration import window_id_for_readings


_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_OUTPUT_SCHEMA = json.loads(
    (_PROJECT_ROOT / "contracts" / "ml_output.schema.json").read_text(
        encoding="utf-8"
    )
)
Draft202012Validator.check_schema(_OUTPUT_SCHEMA)
_OUTPUT_VALIDATOR = Draft202012Validator(
    _OUTPUT_SCHEMA,
    format_checker=FormatChecker(),
)
_MODEL_VERSION_PATTERN = re.compile(r"^v[0-9]+\.[0-9]+\.[0-9]+$")
PREDICTION_TTL_SECONDS = 30 * 24 * 60 * 60
_OUTPUT_FIELDS = frozenset(_OUTPUT_SCHEMA["required"])
_STORAGE_FIELDS = frozenset(
    (*_OUTPUT_FIELDS, "PK", "SK", "device_id", "window_start", "window_end", "ttl")
)


class PredictionPersistenceError(RuntimeError):
    """Raised when a prediction cannot be safely written to DynamoDB."""


class PredictionPersistenceConflictError(PredictionPersistenceError):
    """Raised when a deterministic prediction key contains conflicting data."""


def prediction_id_for_window(window_id: str, model_version: str) -> str:
    if not isinstance(model_version, str) or not _MODEL_VERSION_PATTERN.fullmatch(
        model_version
    ):
        raise PredictionPersistenceError("model version is invalid")
    if not isinstance(window_id, str) or not window_id:
        raise PredictionPersistenceError("window ID is invalid")
    return f"pred-{model_version}-{window_id}"


def validate_prediction_for_window(
    window: Mapping[str, Any],
    prediction: Mapping[str, Any],
) -> dict[str, Any]:
    if not isinstance(window, Mapping) or not isinstance(prediction, Mapping):
        raise PredictionPersistenceError("window and prediction must be objects")
    errors = sorted(
        _OUTPUT_VALIDATOR.iter_errors(dict(prediction)),
        key=lambda error: tuple(str(part) for part in error.absolute_path),
    )
    if errors:
        error = errors[0]
        location = ".".join(str(part) for part in error.absolute_path) or "<root>"
        raise PredictionPersistenceError(
            f"prediction is invalid at {location}: {error.message}"
        )
    if set(prediction) != _OUTPUT_FIELDS:
        raise PredictionPersistenceError("prediction contains unexpected attributes")
    if prediction["prediction_id"] != prediction_id_for_window(
        window["window_id"],
        prediction["model_version"],
    ):
        raise PredictionPersistenceError(
            "prediction ID is not deterministic for this window and model version"
        )
    if (
        prediction["window_id"] != window["window_id"]
        or prediction["reading_ids"] != window["reading_ids"]
        or prediction["timestamp"] != window["window_end"]
    ):
        raise PredictionPersistenceError(
            "prediction identity does not match its inference window"
        )
    if prediction["window_id"] != window_id_for_readings(
        window["device_id"],
        window["reading_ids"],
    ):
        raise PredictionPersistenceError(
            "prediction window ID is not deterministic for its reading IDs"
        )
    return dict(prediction)


def _decimal(value: Any) -> Any:
    if isinstance(value, float):
        return Decimal(str(value))
    return value


def _build_item(
    window: Mapping[str, Any],
    prediction: Mapping[str, Any],
    now_epoch: int,
) -> dict[str, Any]:
    if (
        isinstance(now_epoch, bool)
        or not isinstance(now_epoch, int)
        or now_epoch < 0
    ):
        raise PredictionPersistenceError("prediction TTL epoch must be non-negative")
    validated = validate_prediction_for_window(window, prediction)
    device_id = window["device_id"]
    timestamp = validated["timestamp"]
    prediction_id = validated["prediction_id"]
    return {
        "PK": f"DEVICE#{device_id}",
        "SK": f"PREDICTION#{timestamp}#{prediction_id}",
        **{key: _decimal(value) for key, value in validated.items()},
        "device_id": device_id,
        "window_start": window["window_start"],
        "window_end": window["window_end"],
        "ttl": now_epoch + PREDICTION_TTL_SECONDS,
    }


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


def _item_matches(existing: Any, expected: Mapping[str, Any]) -> bool:
    if not isinstance(existing, Mapping) or set(existing) != set(expected):
        return False
    return all(
        _same_value(value, existing[key])
        for key, value in expected.items()
        if key != "ttl"
    )


def _read_existing(table: Any, item: Mapping[str, Any]) -> Any:
    response = table.get_item(
        Key={"PK": item["PK"], "SK": item["SK"]},
        ConsistentRead=True,
    )
    if not isinstance(response, Mapping):
        raise PredictionPersistenceError("DynamoDB get_item response must be an object")
    return response.get("Item")


def _matches_window(
    existing: Any,
    window: Mapping[str, Any],
    prediction_id: str,
    model_version: str,
) -> bool:
    return (
        isinstance(existing, Mapping)
        and set(existing) == _STORAGE_FIELDS
        and existing.get("PK") == f"DEVICE#{window['device_id']}"
        and existing.get("SK")
        == f"PREDICTION#{window['window_end']}#{prediction_id}"
        and existing.get("device_id") == window["device_id"]
        and existing.get("window_id") == window["window_id"]
        and existing.get("window_start") == window["window_start"]
        and existing.get("window_end") == window["window_end"]
        and existing.get("timestamp") == window["window_end"]
        and existing.get("reading_ids") == window["reading_ids"]
        and existing.get("model_version") == model_version
        and existing.get("prediction_id") == prediction_id
    )


def get_prediction_for_window(
    window: Mapping[str, Any],
    model_version: str,
    *,
    dynamodb_table: Any,
) -> dict[str, Any] | None:
    prediction_id = prediction_id_for_window(window["window_id"], model_version)
    key = {
        "PK": f"DEVICE#{window['device_id']}",
        "SK": f"PREDICTION#{window['window_end']}#{prediction_id}",
    }
    response = dynamodb_table.get_item(Key=key, ConsistentRead=True)
    if not isinstance(response, Mapping):
        raise PredictionPersistenceError("DynamoDB get_item response must be an object")
    existing = response.get("Item")
    if existing is None:
        return None
    if not _matches_window(existing, window, prediction_id, model_version):
        raise PredictionPersistenceConflictError(
            "existing prediction does not match the requested window"
        )
    ttl = existing["ttl"]
    if (
        isinstance(ttl, bool)
        or not isinstance(ttl, (int, Decimal))
        or (
            isinstance(ttl, Decimal)
            and (not ttl.is_finite() or ttl < 0 or ttl != int(ttl))
        )
        or (isinstance(ttl, int) and ttl < 0)
    ):
        raise PredictionPersistenceConflictError("existing prediction TTL is invalid")
    prediction = {field: existing[field] for field in _OUTPUT_FIELDS}
    for field in ("estimated_glucose_mg_dl", "input_quality"):
        value = prediction[field]
        if isinstance(value, Decimal):
            prediction[field] = (
                float(value)
                if field == "estimated_glucose_mg_dl"
                else int(value)
            )
    return validate_prediction_for_window(window, prediction)


def _upgrade_error_prediction(
    table: Any,
    expected: Mapping[str, Any],
    existing: Mapping[str, Any],
) -> bool:
    if (
        existing.get("prediction_status") != "error"
        or expected["prediction_status"] == "error"
    ):
        return False

    identity_fields = (
        "PK",
        "SK",
        "device_id",
        "prediction_id",
        "window_id",
        "timestamp",
        "window_start",
        "window_end",
        "reading_ids",
        "model_version",
        "input_quality",
        "synthetic_data_indicator",
    )
    if not all(
        key in existing and _same_value(existing[key], expected[key])
        for key in identity_fields
    ):
        return False

    try:
        table.update_item(
            Key={"PK": expected["PK"], "SK": expected["SK"]},
            UpdateExpression="SET #estimate = :estimate, #status = :status, #ttl = :ttl",
            ConditionExpression=(
                "#status = :error AND #window_id = :window_id "
                "AND #device_id = :device_id AND #reading_ids = :reading_ids "
                "AND #prediction_id = :prediction_id AND #timestamp = :timestamp "
                "AND #window_start = :window_start AND #window_end = :window_end "
                "AND #model_version = :model_version "
                "AND #input_quality = :input_quality "
                "AND #indicator = :indicator"
            ),
            ExpressionAttributeNames={
                "#estimate": "estimated_glucose_mg_dl",
                "#status": "prediction_status",
                "#ttl": "ttl",
                "#window_id": "window_id",
                "#device_id": "device_id",
                "#reading_ids": "reading_ids",
                "#model_version": "model_version",
                "#prediction_id": "prediction_id",
                "#timestamp": "timestamp",
                "#window_start": "window_start",
                "#window_end": "window_end",
                "#input_quality": "input_quality",
                "#indicator": "synthetic_data_indicator",
            },
            ExpressionAttributeValues={
                ":estimate": expected["estimated_glucose_mg_dl"],
                ":status": expected["prediction_status"],
                ":ttl": expected["ttl"],
                ":error": "error",
                ":window_id": expected["window_id"],
                ":device_id": expected["device_id"],
                ":reading_ids": expected["reading_ids"],
                ":model_version": expected["model_version"],
                ":prediction_id": expected["prediction_id"],
                ":timestamp": expected["timestamp"],
                ":window_start": expected["window_start"],
                ":window_end": expected["window_end"],
                ":input_quality": expected["input_quality"],
                ":indicator": expected["synthetic_data_indicator"],
            },
        )
        return True
    except Exception as error:
        if not _conditional_put_failed(error):
            raise
        concurrent = _read_existing(table, expected)
        if _item_matches(concurrent, expected):
            return True
        raise PredictionPersistenceConflictError(
            "error prediction changed while upgrading it"
        ) from error


def persist_prediction(
    window: Mapping[str, Any],
    prediction: Mapping[str, Any],
    *,
    dynamodb_table: Any,
    now_epoch: int | None = None,
) -> str:
    item = _build_item(
        window,
        prediction,
        int(time.time()) if now_epoch is None else now_epoch,
    )
    condition = "attribute_not_exists(PK) AND attribute_not_exists(SK)"
    try:
        dynamodb_table.put_item(Item=item, ConditionExpression=condition)
    except Exception as error:
        if not _conditional_put_failed(error):
            raise
        existing = _read_existing(dynamodb_table, item)
        if existing is None:
            raise
        if _item_matches(existing, item):
            return "replayed"
        if _upgrade_error_prediction(dynamodb_table, item, existing):
            return "updated"
        raise PredictionPersistenceConflictError(
            f"conflicting prediction at {item['PK']} {item['SK']}"
        ) from error
    return "created"
