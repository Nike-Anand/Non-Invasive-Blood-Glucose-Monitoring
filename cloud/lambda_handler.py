import json
import os
from typing import Any

from cloud.dynamodb_storage import (
    get_dynamodb_table,
    persist_validated_reading as persist_dynamodb_reading,
)
from cloud.ingestion import validate_iot_event
from cloud.s3_storage import persist_validated_reading
from cloud.window_orchestration import orchestrate_windows_for_reading


WINDOW_QUEUE_URL_ENV_VAR = "WINDOW_QUEUE_URL"


class WindowDeliveryConfigurationError(RuntimeError):
    """Raised when completed windows cannot be durably delivered."""


def _create_sqs_client():
    import boto3

    return boto3.client("sqs")


def _deliver_windows(
    windows: list[dict[str, Any]],
    *,
    sqs_client: Any = None,
    queue_url: str | None = None,
) -> None:
    if not windows:
        return
    resolved_queue_url = (
        os.environ.get(WINDOW_QUEUE_URL_ENV_VAR) if queue_url is None else queue_url
    )
    if (
        not isinstance(resolved_queue_url, str)
        or not resolved_queue_url
        or resolved_queue_url != resolved_queue_url.strip()
    ):
        raise WindowDeliveryConfigurationError(
            f"Set a valid queue URL using {WINDOW_QUEUE_URL_ENV_VAR}"
        )
    client = sqs_client if sqs_client is not None else _create_sqs_client()
    for window in windows:
        client.send_message(
            QueueUrl=resolved_queue_url,
            MessageBody=json.dumps(
                window,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
                allow_nan=False,
            ),
        )


def handler(
    event: Any,
    context: Any = None,
    *,
    s3_client: Any = None,
    bucket_name: str | None = None,
    dynamodb_table: Any = None,
    table_name: str | None = None,
    sqs_client: Any = None,
    window_queue_url: str | None = None,
) -> dict[str, Any]:
    """Validate an IoT Rule event and persist its sensor payload to both stores."""
    reading = validate_iot_event(event)
    s3_outcome = persist_validated_reading(
        reading,
        s3_client=s3_client,
        bucket_name=bucket_name,
    )
    table = (
        dynamodb_table
        if dynamodb_table is not None
        else get_dynamodb_table(table_name)
    )
    dynamodb_outcome = persist_dynamodb_reading(
        reading,
        dynamodb_table=table,
        table_name=table_name,
    )
    ready_windows = orchestrate_windows_for_reading(table, reading)
    _deliver_windows(
        ready_windows,
        sqs_client=sqs_client,
        queue_url=window_queue_url,
    )
    return {
        "status": "persisted",
        "reading_id": reading["reading_id"],
        "s3_outcome": s3_outcome,
        "dynamodb_outcome": dynamodb_outcome,
        "ready_windows": ready_windows,
    }
