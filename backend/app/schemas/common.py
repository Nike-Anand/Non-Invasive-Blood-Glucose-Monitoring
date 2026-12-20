import math
import re
from datetime import datetime, timezone
from typing import Annotated

from pydantic import AfterValidator, BeforeValidator, Field


RFC3339_PATTERN = re.compile(
    r"^(?:\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2})"
    r"(?:\.(?P<fraction>\d+))?(?:[Zz]|[+-]\d{2}:\d{2})$"
)


def validate_timestamp(value: str) -> str:
    match = RFC3339_PATTERN.fullmatch(value)
    if match is None:
        raise ValueError("timestamp must be an RFC 3339 date-time")
    normalized = value.replace("t", "T").replace("z", "+00:00")
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ValueError("timestamp must be an RFC 3339 date-time") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timestamp must include a timezone")

    utc = parsed.astimezone(timezone.utc).replace(microsecond=0)
    canonical = (
        f"{utc.year:04d}-{utc.month:02d}-{utc.day:02d}"
        f"T{utc.hour:02d}:{utc.minute:02d}:{utc.second:02d}"
    )
    fraction = (match.group("fraction") or "").rstrip("0")
    if fraction:
        canonical += f".{fraction}"
    return f"{canonical}Z"


def require_json_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("value must be a JSON number")
    return float(value)


def require_json_integer(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("value must be a JSON integer")
    if isinstance(value, float) and (
        not math.isfinite(value) or not value.is_integer()
    ):
        raise ValueError("value must be a JSON integer")
    return int(value)


Timestamp = Annotated[
    str,
    Field(json_schema_extra={"format": "date-time"}),
    AfterValidator(validate_timestamp),
]
JsonNumber = Annotated[float, BeforeValidator(require_json_number)]
JsonInteger = Annotated[int, BeforeValidator(require_json_integer)]
ReadingID = Annotated[str, Field(pattern=r"^READING-[A-Z0-9-]+$")]
