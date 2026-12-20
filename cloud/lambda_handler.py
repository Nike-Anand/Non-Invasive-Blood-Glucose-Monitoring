from typing import Any

from cloud.dynamodb_storage import (
    get_dynamodb_table,
    persist_validated_reading as persist_dynamodb_reading,
)
from cloud.ingestion import validate_iot_event
from cloud.s3_storage import persist_validated_reading
from cloud.window_orchestration import orchestrate_windows_for_reading


def handler(
    event: Any,
    context: Any = None,
    *,
    s3_client: Any = None,
    bucket_name: str | None = None,
    dynamodb_table: Any = None,
    table_name: str | None = None,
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
    return {
        "status": "persisted",
        "reading_id": reading["reading_id"],
        "s3_outcome": s3_outcome,
        "dynamodb_outcome": dynamodb_outcome,
        "ready_windows": ready_windows,
    }
