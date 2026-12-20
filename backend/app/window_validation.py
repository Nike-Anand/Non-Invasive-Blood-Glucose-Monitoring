from datetime import datetime, timedelta, timezone
from typing import Any

from app.schemas.prediction import Prediction
from app.schemas.reading import Reading


WINDOW_SIZE = 60
SAMPLING_INTERVAL = timedelta(seconds=5)


def parse_utc_timestamp(value: str) -> datetime:
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    return datetime.fromisoformat(normalized).astimezone(timezone.utc)


def validate_prediction_window(
    prediction: dict[str, Any],
    device_id: str,
    readings: list[dict[str, Any]],
) -> None:
    validated_prediction = Prediction.model_validate(prediction)
    reading_ids = validated_prediction.reading_ids
    if len(reading_ids) != WINDOW_SIZE or len(set(reading_ids)) != WINDOW_SIZE:
        raise ValueError("prediction window must contain 60 unique reading IDs")
    if len(readings) != WINDOW_SIZE:
        raise ValueError("prediction window must resolve to exactly 60 readings")

    validated_readings = [Reading.model_validate(reading) for reading in readings]
    readings_by_id = {}
    for reading in validated_readings:
        if reading.device_id != device_id:
            raise ValueError("prediction window contains a reading from another device")
        if reading.reading_id in readings_by_id:
            raise ValueError("prediction window contains duplicate stored reading IDs")
        readings_by_id[reading.reading_id] = reading

    if set(readings_by_id) != set(reading_ids):
        raise ValueError("prediction window references missing or unrelated readings")

    ordered_readings = [readings_by_id[reading_id] for reading_id in reading_ids]
    timestamps = [parse_utc_timestamp(reading.timestamp) for reading in ordered_readings]
    for previous, current in zip(timestamps, timestamps[1:]):
        if current - previous != SAMPLING_INTERVAL:
            raise ValueError("prediction reading IDs must be chronologically ordered at 5-second intervals")

    prediction_timestamp = parse_utc_timestamp(validated_prediction.timestamp)
    if timestamps[-1] != prediction_timestamp:
        raise ValueError("prediction timestamp must match the final reading in its window")
