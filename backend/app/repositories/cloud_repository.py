import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Mapping

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import BotoCoreError, ClientError
from pydantic import ValidationError

from app.config import MODEL_VERSION
from app.schemas.evaluation import Evaluation
from app.schemas.prediction import Prediction
from app.schemas.reading import Reading
from cloud.prediction_storage import (
    PredictionPersistenceError,
    prediction_id_for_window,
)
from cloud.window_orchestration import window_id_for_readings


LOGGER = logging.getLogger("backend.cloud_repository")
REPOSITORY_MODE_ENV_VAR = "BACKEND_REPOSITORY"
AWS_REGION_ENV_VAR = "AWS_REGION"
S3_BUCKET_ENV_VAR = "S3_BUCKET_NAME"
DYNAMODB_TABLE_ENV_VAR = "DYNAMODB_TABLE_NAME"
MODEL_VERSION_ENV_VAR = "MODEL_VERSION"
DEFAULT_DYNAMODB_TABLE_NAME = "GlucoseOperational"
_MODEL_VERSION_PATTERN = re.compile(r"^v[0-9]+\.[0-9]+\.[0-9]+$")


class CloudRepositoryError(RuntimeError):
    """Base error for a cloud-backed API repository."""


class CloudRepositoryUnavailableError(CloudRepositoryError):
    """Raised when an AWS dependency cannot serve a repository operation."""


class CloudRepositoryDataError(CloudRepositoryError):
    """Raised when an AWS response violates the persisted data contract."""


class CloudRepository:
    def __init__(
        self,
        *,
        dynamodb_table: Any,
        s3_client: Any,
        bucket_name: str,
        model_version: str = MODEL_VERSION,
    ) -> None:
        if not isinstance(bucket_name, str) or not bucket_name.strip():
            raise ValueError(f"Set a valid bucket using {S3_BUCKET_ENV_VAR}")
        if (
            not isinstance(model_version, str)
            or not _MODEL_VERSION_PATTERN.fullmatch(model_version)
        ):
            raise ValueError(f"Set a valid model version using {MODEL_VERSION_ENV_VAR}")
        self.dynamodb_table = dynamodb_table
        self.s3_client = s3_client
        self.bucket_name = bucket_name
        self.model_version = model_version

    @classmethod
    def from_environment(cls) -> "CloudRepository":
        bucket_name = os.environ.get(S3_BUCKET_ENV_VAR)
        if not bucket_name:
            raise ValueError(f"Set {S3_BUCKET_ENV_VAR} when {REPOSITORY_MODE_ENV_VAR}=cloud")
        table_name = os.environ.get(
            DYNAMODB_TABLE_ENV_VAR,
            DEFAULT_DYNAMODB_TABLE_NAME,
        )
        if not table_name.strip():
            raise ValueError(f"Set a valid table using {DYNAMODB_TABLE_ENV_VAR}")
        session = boto3.Session(
            region_name=os.environ.get(AWS_REGION_ENV_VAR)
            or os.environ.get("AWS_DEFAULT_REGION")
        )
        return cls(
            dynamodb_table=session.resource("dynamodb").Table(table_name),
            s3_client=session.client("s3"),
            bucket_name=bucket_name,
            model_version=os.environ.get(MODEL_VERSION_ENV_VAR, MODEL_VERSION),
        )

    @staticmethod
    def _canonical_timestamp(value: datetime) -> str:
        return (
            value.astimezone(timezone.utc)
            .isoformat(timespec="microseconds")
            .replace("+00:00", "Z")
        )

    @classmethod
    def _parse_canonical_timestamp(cls, value: Any) -> datetime:
        if not isinstance(value, str) or not value.endswith("Z"):
            raise CloudRepositoryDataError(
                "stored timestamp must use canonical UTC format"
            )
        try:
            parsed = datetime.fromisoformat(value[:-1] + "+00:00")
        except ValueError as error:
            raise CloudRepositoryDataError(
                "stored timestamp must use canonical UTC format"
            ) from error
        if cls._canonical_timestamp(parsed) != value:
            raise CloudRepositoryDataError(
                "stored timestamp must use canonical UTC microsecond format"
            )
        return parsed

    @staticmethod
    def _ddb_number(value: Any) -> Any:
        if isinstance(value, Decimal):
            if not value.is_finite():
                raise CloudRepositoryDataError("stored numeric field is not finite")
            if value == value.to_integral_value():
                return int(value)
            return float(value)
        if isinstance(value, list):
            return [CloudRepository._ddb_number(item) for item in value]
        if isinstance(value, dict):
            return {key: CloudRepository._ddb_number(item) for key, item in value.items()}
        return value

    @staticmethod
    def _aws_failure(
        operation: str,
        error: Exception,
    ) -> CloudRepositoryUnavailableError:
        LOGGER.exception("AWS repository operation failed: %s", operation)
        return CloudRepositoryUnavailableError(
            f"AWS service unavailable while performing {operation}"
        )

    def _query(
        self,
        *,
        max_items: int,
        **kwargs: Any,
    ) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        query = dict(kwargs)
        while True:
            remaining = max_items - len(items)
            if remaining <= 0:
                return items
            query["Limit"] = min(remaining, 1000)
            try:
                response = self.dynamodb_table.query(**query)
            except (BotoCoreError, ClientError) as error:
                raise self._aws_failure("DynamoDB query", error) from error
            if not isinstance(response, Mapping) or not isinstance(
                response.get("Items"), list
            ):
                raise CloudRepositoryDataError(
                    "DynamoDB query returned a malformed response"
                )
            items.extend(response["Items"])
            if len(items) >= max_items:
                return items[:max_items]
            last_key = response.get("LastEvaluatedKey")
            if not last_key:
                return items
            if query.get("ExclusiveStartKey") == last_key:
                raise CloudRepositoryDataError(
                    "DynamoDB query returned a repeated pagination key"
                )
            query["ExclusiveStartKey"] = last_key

    def _get_reading(self, item: Any) -> dict[str, Any]:
        if not isinstance(item, Mapping):
            raise CloudRepositoryDataError("DynamoDB reading must be an object")
        allowed = set(Reading.model_fields) | {
            "PK",
            "SK",
            "ttl",
            "ingestion_status",
        }
        if set(item) != allowed:
            raise CloudRepositoryDataError(
                "DynamoDB reading attributes do not match the storage contract"
            )
        if (
            item.get("PK") != f"DEVICE#{item.get('device_id')}"
            or item.get("SK")
            != f"READING#{item.get('timestamp')}#{item.get('reading_id')}"
            or item.get("ingestion_status") != "stored"
        ):
            raise CloudRepositoryDataError(
                "DynamoDB reading keys or ingestion status are inconsistent"
            )
        self._parse_canonical_timestamp(item.get("timestamp"))
        ttl = item.get("ttl")
        if (
            isinstance(ttl, bool)
            or not isinstance(ttl, (int, Decimal))
            or (
                isinstance(ttl, Decimal)
                and (not ttl.is_finite() or ttl < 0 or ttl != int(ttl))
            )
            or (isinstance(ttl, int) and ttl < 0)
        ):
            raise CloudRepositoryDataError("DynamoDB reading TTL is invalid")
        reading = {key: self._ddb_number(value) for key, value in item.items() if key in Reading.model_fields}
        try:
            validated = Reading.model_validate(reading).model_dump()
            validated["timestamp"] = item["timestamp"]
            return validated
        except ValidationError as error:
            raise CloudRepositoryDataError("DynamoDB reading violates the API contract") from error

    def _get_prediction(self, item: Any) -> dict[str, Any]:
        if not isinstance(item, Mapping):
            raise CloudRepositoryDataError("DynamoDB prediction must be an object")
        allowed = set(Prediction.model_fields) | {
            "PK",
            "SK",
            "device_id",
            "window_start",
            "window_end",
            "ttl",
        }
        if set(item) != allowed:
            raise CloudRepositoryDataError(
                "DynamoDB prediction attributes do not match the storage contract"
            )
        if (
            item.get("PK") != f"DEVICE#{item.get('device_id')}"
            or item.get("SK")
            != f"PREDICTION#{item.get('timestamp')}#{item.get('prediction_id')}"
            or item.get("timestamp") != item.get("window_end")
        ):
            raise CloudRepositoryDataError(
                "DynamoDB prediction keys or window timestamps are inconsistent"
            )
        if item.get("model_version") != self.model_version:
            raise CloudRepositoryDataError(
                "prediction model version does not match the configured model"
            )
        reading_ids = item.get("reading_ids")
        if (
            not isinstance(reading_ids, list)
            or len(reading_ids) != 60
            or len(set(reading_ids)) != 60
        ):
            raise CloudRepositoryDataError(
                "DynamoDB prediction must reference 60 unique readings"
            )
        try:
            expected_window_id = window_id_for_readings(
                item["device_id"],
                reading_ids,
            )
        except Exception as error:
            raise CloudRepositoryDataError(
                "prediction reading identity metadata is malformed"
            ) from error
        if item.get("window_id") != expected_window_id:
            raise CloudRepositoryDataError(
                "prediction window ID is inconsistent with its reading IDs"
            )
        try:
            expected_prediction_id = prediction_id_for_window(
                item.get("window_id"),
                item.get("model_version"),
            )
        except PredictionPersistenceError as error:
            raise CloudRepositoryDataError(
                "prediction identity metadata is missing or malformed"
            ) from error
        if item.get("prediction_id") != expected_prediction_id:
            raise CloudRepositoryDataError(
                "prediction ID is inconsistent with its window and model"
            )
        start = self._parse_canonical_timestamp(item.get("window_start"))
        end = self._parse_canonical_timestamp(item.get("window_end"))
        if item.get("window_start") != self._canonical_timestamp(
            end - timedelta(seconds=295)
        ):
            raise CloudRepositoryDataError(
                "prediction window start is inconsistent with its window end"
            )
        if (end - start).total_seconds() != 295:
            raise CloudRepositoryDataError(
                "DynamoDB prediction window must span exactly 295 seconds"
            )
        reading_items = self._query_entity(
            item["device_id"],
            "READING",
            start,
            end,
            1000,
        )
        readings_by_id = {}
        for reading_item in reading_items:
            reading = self._get_reading(reading_item)
            if reading["reading_id"] in readings_by_id:
                raise CloudRepositoryDataError(
                    "DynamoDB prediction references duplicate stored reading IDs"
                )
            readings_by_id[reading["reading_id"]] = reading
        if set(readings_by_id) != set(reading_ids):
            raise CloudRepositoryDataError(
                "prediction references missing or unrelated stored readings"
            )
        ordered_readings = [readings_by_id[reading_id] for reading_id in reading_ids]
        timestamps = [
            self._parse_canonical_timestamp(reading["timestamp"])
            for reading in ordered_readings
        ]
        for previous, current in zip(timestamps, timestamps[1:]):
            if (current - previous).total_seconds() != 5:
                raise CloudRepositoryDataError(
                    "prediction reading IDs are not at exact 5-second intervals"
                )
        if timestamps[0] != start or timestamps[-1] != end:
            raise CloudRepositoryDataError(
                "prediction reading timestamps do not match its window"
            )
        ttl = item.get("ttl")
        if (
            isinstance(ttl, bool)
            or not isinstance(ttl, (int, Decimal))
            or (
                isinstance(ttl, Decimal)
                and (not ttl.is_finite() or ttl < 0 or ttl != int(ttl))
            )
            or (isinstance(ttl, int) and ttl < 0)
        ):
            raise CloudRepositoryDataError("DynamoDB prediction TTL is invalid")
        prediction = {
            key: self._ddb_number(value)
            for key, value in item.items()
            if key in Prediction.model_fields
        }
        try:
            validated = Prediction.model_validate(prediction).model_dump()
            validated["timestamp"] = item["timestamp"]
            return validated
        except ValidationError as error:
            raise CloudRepositoryDataError(
                "DynamoDB prediction violates the API contract"
            ) from error

    def _query_entity(
        self,
        device_id: str,
        entity: str,
        start: datetime | None,
        end: datetime | None,
        limit: int,
        *,
        descending: bool = True,
    ) -> list[dict[str, Any]]:
        expression = Key("PK").eq(f"DEVICE#{device_id}")
        if start is not None or end is not None:
            lower = (
                f"{entity}#{self._canonical_timestamp(start)}#"
                if start is not None
                else f"{entity}#"
            )
            upper = (
                f"{entity}#{self._canonical_timestamp(end)}#\uffff"
                if end is not None
                else f"{entity}#\uffff"
            )
            expression = expression & Key("SK").between(lower, upper)
        else:
            expression = expression & Key("SK").begins_with(f"{entity}#")
        raw_items = self._query(
            max_items=limit,
            KeyConditionExpression=expression,
            ScanIndexForward=not descending,
        )
        return raw_items[:limit]

    def get_reading_latest(self, device_id: str) -> dict[str, Any] | None:
        readings = self._query_entity(
            device_id,
            "READING",
            None,
            None,
            1,
        )
        if not readings:
            return None
        stored_timestamp = self._parse_canonical_timestamp(
            readings[0].get("timestamp")
        )
        timestamp = self._canonical_timestamp(stored_timestamp)
        reading = self._get_reading(readings[0])
        predictions = self._query(
            max_items=1000,
            KeyConditionExpression=(
                Key("PK").eq(f"DEVICE#{device_id}")
                & Key("SK").between(
                    "PREDICTION#",
                    f"PREDICTION#{timestamp}#\uffff",
                )
            ),
            ScanIndexForward=False,
        )
        associated_prediction = None
        for item in predictions:
            prediction = self._get_prediction(item)
            if reading["reading_id"] in prediction["reading_ids"]:
                associated_prediction = prediction
                break
        return {
            "device_id": reading["device_id"],
            "reading_id": reading["reading_id"],
            "timestamp": reading["timestamp"],
            "reading": reading,
            "prediction": associated_prediction,
            "synthetic_data_indicator": "SIMULATED_ESTIMATE",
        }

    def get_readings(
        self,
        device_id: str,
        start: datetime | None,
        end: datetime | None,
        limit: int,
    ) -> list[dict[str, Any]]:
        return [
            self._get_reading(item)
            for item in self._query_entity(
                device_id,
                "READING",
                start,
                end,
                limit,
            )
        ]

    def get_prediction_latest(self, device_id: str) -> dict[str, Any] | None:
        predictions = self._query_entity(
            device_id,
            "PREDICTION",
            None,
            None,
            1,
        )
        return self._get_prediction(predictions[0]) if predictions else None

    def get_predictions(
        self,
        device_id: str,
        start: datetime | None,
        end: datetime | None,
        limit: int,
    ) -> list[dict[str, Any]]:
        return [
            self._get_prediction(item)
            for item in self._query_entity(
                device_id,
                "PREDICTION",
                start,
                end,
                limit,
            )
        ]

    def _read_json_object(self, key: str) -> dict[str, Any]:
        try:
            response = self.s3_client.get_object(Bucket=self.bucket_name, Key=key)
            with response["Body"] as stream:
                body = stream.read()
            parsed = json.loads(body)
        except (BotoCoreError, ClientError) as error:
            raise self._aws_failure(f"S3 get_object ({key})", error) from error
        except (KeyError, TypeError, json.JSONDecodeError) as error:
            raise CloudRepositoryDataError(
                f"S3 artifact {key} is not valid JSON"
            ) from error
        if not isinstance(parsed, dict):
            raise CloudRepositoryDataError(f"S3 artifact {key} must be a JSON object")
        return parsed

    def get_evaluation(self) -> dict[str, Any]:
        metrics_key = f"evaluation/{self.model_version}/metrics.json"
        manifest_key = f"models/{self.model_version}/manifest.json"
        metrics = self._read_json_object(metrics_key)
        manifest = self._read_json_object(manifest_key)
        if metrics.get("model_version") != self.model_version:
            raise CloudRepositoryDataError(
                "evaluation artifact model version does not match configuration"
            )
        if manifest.get("model_version") != self.model_version:
            raise CloudRepositoryDataError(
                "model manifest version does not match configuration"
            )
        try:
            result = {
                "model_version": metrics["model_version"],
                "preprocessing_version": metrics["preprocessing_version"],
                "held_out_test_session_ids": metrics["held_out_test_session_ids"],
                "validation_session_ids": metrics["validation_session_ids"],
                "train_session_ids": metrics["train_session_ids"],
                "synthetic_data_disclaimer": metrics["synthetic_data_disclaimer"],
                "synthetic_data_indicator": "SIMULATED_ESTIMATE",
                "models": metrics["models"],
                "training": metrics.get("training", {}),
                "window_config": manifest["window_config"],
                "architectures": manifest["architectures"],
                "dataset_metadata": manifest["dataset_metadata"],
            }
            return Evaluation.model_validate(result).model_dump()
        except (ValidationError, KeyError) as error:
            raise CloudRepositoryDataError(
                "evaluation artifacts violate the API contract"
            ) from error

    def get_health(self) -> dict[str, Any]:
        aws_connected = True
        try:
            try:
                self.dynamodb_table.get_item(
                    Key={"PK": "HEALTH#CHECK", "SK": "HEALTH#CHECK"},
                    ConsistentRead=True,
                )
            except (BotoCoreError, ClientError) as error:
                raise self._aws_failure("DynamoDB health check", error) from error
            self.get_evaluation()
        except CloudRepositoryUnavailableError:
            aws_connected = False
        except CloudRepositoryDataError:
            LOGGER.exception("Cloud health check found invalid evaluation artifacts")
        # The API process has no inference RPC; artifact availability does not
        # prove that the separate SQS worker is running.
        return {
            "status": "ok" if aws_connected else "degraded",
            "aws_connected": aws_connected,
            "ml_inference_connected": False,
            "synthetic_data_indicator": "SIMULATED_ESTIMATE",
        }
