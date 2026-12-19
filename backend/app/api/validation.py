from datetime import datetime, timezone
from fastapi import HTTPException


def parse_timestamp(value: str | None, name: str) -> datetime | None:
    if value is None:
        return None
    try:
        normalized = value.strip()
        if normalized.endswith("Z"):
            normalized = normalized[:-1] + "+00:00"
        parsed = datetime.fromisoformat(normalized)
    except (TypeError, ValueError):
        raise HTTPException(
            status_code=422,
            detail=f"{name} must be a valid ISO-8601 UTC timestamp",
        )
    if parsed.tzinfo is None:
        raise HTTPException(
            status_code=422,
            detail=f"{name} must include a timezone",
        )
    return parsed.astimezone(timezone.utc)
