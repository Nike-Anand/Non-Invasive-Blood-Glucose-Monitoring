import json
import logging
import os
from pathlib import Path
from typing import Any, Callable, Mapping

import boto3

from cloud.dynamodb_storage import (
    DEFAULT_DYNAMODB_TABLE_NAME,
    DYNAMODB_TABLE_ENV_VAR,
)
from cloud.prediction_storage import (
    get_prediction_for_window,
    persist_prediction,
)
from cloud.window_orchestration import (
    WindowOrchestrationError,
    build_windows,
    query_readings_for_window,
)
from ml.config import DEFAULT_ARTIFACTS_DIR, DEFAULT_MODEL_VERSION
from ml.inference import (
    GlucosePredictor,
    InferenceError,
    build_error_prediction,
    validate_ml_input,
)


LOGGER = logging.getLogger("cloud.inference_worker")
WINDOW_QUEUE_URL_ENV_VAR = "WINDOW_QUEUE_URL"
MODEL_VERSION_ENV_VAR = "MODEL_VERSION"
ML_ARTIFACTS_DIR_ENV_VAR = "ML_ARTIFACTS_DIR"
WORKER_VISIBILITY_TIMEOUT_SECONDS = 300


class WindowMessageError(ValueError):
    """Raised when an SQS body is not a valid, persisted ML input window."""


class RetryableInferenceError(RuntimeError):
    """Raised after storing an inference error while leaving the SQS message unacked."""


def validate_persisted_window(
    payload: Any,
    dynamodb_table: Any,
) -> dict[str, Any]:
    if not isinstance(payload, Mapping):
        raise WindowMessageError("SQS window body must be a JSON object")
    window = dict(payload)
    try:
        validate_ml_input(window)
        records = query_readings_for_window(
            dynamodb_table,
            window["device_id"],
            window["window_end"],
        )
        candidates = build_windows(records, device_id=window["device_id"])
    except (WindowOrchestrationError, InferenceError, KeyError, TypeError) as error:
        raise WindowMessageError(f"window failed source validation: {error}") from error

    matching = [
        candidate
        for candidate in candidates
        if candidate["window_id"] == window["window_id"]
    ]
    if len(matching) != 1 or matching[0] != window:
        raise WindowMessageError(
            "SQS window does not exactly match its 60 persisted source readings"
        )
    return window


class WindowInferenceWorker:
    def __init__(
        self,
        *,
        sqs_client: Any,
        dynamodb_table: Any,
        queue_url: str,
        model_version: str = DEFAULT_MODEL_VERSION,
        artifacts_dir: Path = DEFAULT_ARTIFACTS_DIR,
        predictor_factory: Callable[[], GlucosePredictor] | None = None,
    ) -> None:
        if not isinstance(queue_url, str) or not queue_url.strip():
            raise ValueError(f"Set a valid URL using {WINDOW_QUEUE_URL_ENV_VAR}")
        if not isinstance(model_version, str) or not model_version:
            raise ValueError(f"Set a valid version using {MODEL_VERSION_ENV_VAR}")
        self.sqs_client = sqs_client
        self.dynamodb_table = dynamodb_table
        self.queue_url = queue_url
        self.model_version = model_version
        self.artifacts_dir = Path(artifacts_dir)
        self.predictor_factory = predictor_factory or self._load_predictor
        self._predictor: GlucosePredictor | None = None

    def _load_predictor(self) -> GlucosePredictor:
        return GlucosePredictor.from_artifacts(
            version=self.model_version,
            artifacts_dir=self.artifacts_dir,
            device="cpu",
        )

    def _get_predictor(self) -> GlucosePredictor:
        if self._predictor is None:
            self._predictor = self.predictor_factory()
        return self._predictor

    def process_body(self, body: str) -> dict[str, Any]:
        try:
            payload = json.loads(body)
        except (TypeError, json.JSONDecodeError) as error:
            raise WindowMessageError("SQS window body is not valid JSON") from error
        window = validate_persisted_window(payload, self.dynamodb_table)

        existing = get_prediction_for_window(
            window,
            self.model_version,
            dynamodb_table=self.dynamodb_table,
        )
        if existing is not None and existing["prediction_status"] != "error":
            return existing

        try:
            predictor = self._get_predictor()
            prediction = predictor.predict_safe(window)
        except InferenceError:
            prediction = build_error_prediction(window, self.model_version)

        persist_prediction(
            window,
            prediction,
            dynamodb_table=self.dynamodb_table,
        )
        if prediction["prediction_status"] == "error":
            raise RetryableInferenceError(
                f"inference failed for window {window['window_id']}"
            )
        return prediction

    def poll_once(self) -> int:
        response = self.sqs_client.receive_message(
            QueueUrl=self.queue_url,
            MaxNumberOfMessages=1,
            WaitTimeSeconds=20,
            VisibilityTimeout=WORKER_VISIBILITY_TIMEOUT_SECONDS,
            MessageSystemAttributeNames=["ApproximateReceiveCount"],
        )
        messages = response.get("Messages", [])
        if not isinstance(messages, list):
            raise RuntimeError("SQS receive_message response has invalid Messages")
        for message in messages:
            if not isinstance(message, Mapping):
                raise RuntimeError("SQS message response must be an object")
            message_id = message.get("MessageId", "<unknown>")
            receipt_handle = message.get("ReceiptHandle")
            try:
                body = message["Body"]
                if not isinstance(body, str):
                    raise WindowMessageError("SQS message Body must be a string")
                self.process_body(body)
                if not isinstance(receipt_handle, str) or not receipt_handle:
                    raise RuntimeError("SQS message is missing ReceiptHandle")
                self.sqs_client.delete_message(
                    QueueUrl=self.queue_url,
                    ReceiptHandle=receipt_handle,
                )
            except Exception:
                LOGGER.exception("Window processing failed for SQS message %s", message_id)
        return len(messages)


def build_worker_from_environment() -> WindowInferenceWorker:
    queue_url = os.environ.get(WINDOW_QUEUE_URL_ENV_VAR)
    if not queue_url:
        raise ValueError(f"Set {WINDOW_QUEUE_URL_ENV_VAR}")
    table_name = os.environ.get(
        DYNAMODB_TABLE_ENV_VAR,
        DEFAULT_DYNAMODB_TABLE_NAME,
    )
    model_version = os.environ.get(MODEL_VERSION_ENV_VAR, DEFAULT_MODEL_VERSION)
    artifacts_dir = Path(
        os.environ.get(ML_ARTIFACTS_DIR_ENV_VAR, str(DEFAULT_ARTIFACTS_DIR))
    )
    session = boto3.Session(
        region_name=os.environ.get("AWS_REGION")
        or os.environ.get("AWS_DEFAULT_REGION")
    )
    return WindowInferenceWorker(
        sqs_client=session.client("sqs"),
        dynamodb_table=session.resource("dynamodb").Table(table_name),
        queue_url=queue_url,
        model_version=model_version,
        artifacts_dir=artifacts_dir,
    )


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    worker = build_worker_from_environment()
    LOGGER.info("Starting window inference worker for model %s", worker.model_version)
    while True:
        worker.poll_once()


if __name__ == "__main__":
    main()
