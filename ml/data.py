import csv
import json
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Mapping, Sequence

import jsonschema
import numpy as np

from ml.config import (
    FEATURE_CHANNELS,
    LABEL_COLUMN,
    REFERENCE_SCHEMA_PATH,
    SAMPLING_INTERVAL_SECONDS,
    SENSOR_SCHEMA_PATH,
    WINDOW_SIZE,
)


class DataValidationError(ValueError):
    pass


class WindowValidationError(ValueError):
    pass


@dataclass(frozen=True)
class LabeledReading:
    reading_id: str
    device_id: str
    timestamp: str
    timestamp_utc: datetime
    features: tuple[float, ...]
    label: float
    scenario: str
    session_id: str


@dataclass(frozen=True)
class SessionSplit:
    train: tuple[str, ...]
    validation: tuple[str, ...]
    test: tuple[str, ...]


@dataclass
class WindowDataset:
    windows: np.ndarray
    targets: np.ndarray
    reading_ids: list[tuple[str, ...]] = field(default_factory=list)
    window_ids: list[str] = field(default_factory=list)
    session_ids: list[str] = field(default_factory=list)
    scenarios: list[str] = field(default_factory=list)
    window_start_timestamps: list[str] = field(default_factory=list)
    window_end_timestamps: list[str] = field(default_factory=list)

    def __len__(self) -> int:
        return int(self.targets.shape[0])

    def is_empty(self) -> bool:
        return len(self) == 0


def load_json(path: Path):
    with Path(path).open("r", encoding="utf-8") as handle:
        return json.load(handle)


def load_csv_rows(path: Path) -> list[dict[str, str]]:
    with Path(path).open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _validator(schema_path: Path) -> jsonschema.protocols.Validator:
    schema = load_json(schema_path)
    return jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker())


def validate_sensor_records(records: Sequence[Mapping]) -> None:
    if not records:
        raise DataValidationError("sensor records are empty")
    validator = _validator(SENSOR_SCHEMA_PATH)
    for index, record in enumerate(records):
        errors = sorted(validator.iter_errors(record), key=lambda item: list(item.absolute_path))
        if errors:
            first = errors[0]
            location = "/".join(str(part) for part in first.absolute_path) or "<row>"
            raise DataValidationError(
                f"sensor record {index} invalid at {location}: {first.message}"
            )


def validate_reference_records(records: Sequence[Mapping]) -> None:
    if not records:
        raise DataValidationError("reference records are empty")
    validator = _validator(REFERENCE_SCHEMA_PATH)
    for index, record in enumerate(records):
        errors = sorted(validator.iter_errors(record), key=lambda item: list(item.absolute_path))
        if errors:
            first = errors[0]
            location = "/".join(str(part) for part in first.absolute_path) or "<row>"
            raise DataValidationError(
                f"reference record {index} invalid at {location}: {first.message}"
            )


def coerce_csv_sensor_rows(rows: Sequence[Mapping[str, str]]) -> list[dict]:
    converted: list[dict] = []
    numeric_fields = set(FEATURE_CHANNELS)
    integer_fields = {"signal_quality"}
    for row in rows:
        item: dict = {}
        for key, value in row.items():
            if key in integer_fields:
                item[key] = int(value)
            elif key in numeric_fields:
                item[key] = float(value)
            else:
                item[key] = value
        converted.append(item)
    return converted


def coerce_csv_reference_rows(rows: Sequence[Mapping[str, str]]) -> list[dict]:
    converted: list[dict] = []
    for row in rows:
        item = dict(row)
        item[LABEL_COLUMN] = float(item[LABEL_COLUMN])
        converted.append(item)
    return converted


def _assert_unique_reading_ids(records: Sequence[Mapping], label: str) -> set[str]:
    seen: set[str] = set()
    duplicates: set[str] = set()
    for record in records:
        reading_id = record["reading_id"]
        if reading_id in seen:
            duplicates.add(reading_id)
        seen.add(reading_id)
    if duplicates:
        sample = ", ".join(sorted(duplicates)[:5])
        raise DataValidationError(f"duplicate reading_id in {label}: {sample}")
    return seen


def parse_timestamp(value: str) -> datetime:
    normalized = value.replace("Z", "+00:00")
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def join_sensor_and_reference(
    sensor_records: Sequence[Mapping],
    reference_records: Sequence[Mapping],
    reading_sessions: Mapping[str, Mapping[str, str]] | None = None,
) -> list[LabeledReading]:
    sensor_ids = _assert_unique_reading_ids(sensor_records, "sensor records")
    reference_ids = _assert_unique_reading_ids(reference_records, "reference records")
    missing_reference = sorted(sensor_ids - reference_ids)
    missing_sensor = sorted(reference_ids - sensor_ids)
    if missing_reference:
        raise DataValidationError(
            f"sensor reading_ids without reference labels: {', '.join(missing_reference[:5])}"
        )
    if missing_sensor:
        raise DataValidationError(
            f"reference reading_ids without sensor rows: {', '.join(missing_sensor[:5])}"
        )

    reference_by_id = {row["reading_id"]: row for row in reference_records}
    joined: list[LabeledReading] = []
    for record in sensor_records:
        reading_id = record["reading_id"]
        reference = reference_by_id[reading_id]
        sensor_ts = parse_timestamp(record["timestamp"])
        reference_ts = parse_timestamp(reference["timestamp"])
        if sensor_ts != reference_ts:
            raise DataValidationError(f"timestamp mismatch for reading_id {reading_id}")

        scenario = reference["simulation_scenario"]
        session_id = "UNASSIGNED"
        if reading_sessions is not None:
            manifest_entry = reading_sessions.get(reading_id)
            if manifest_entry is None:
                raise DataValidationError(f"reading_id missing from session manifest: {reading_id}")
            session_id = manifest_entry["session_id"]
            manifest_scenario = manifest_entry.get("scenario")
            if manifest_scenario is not None and manifest_scenario != scenario:
                raise DataValidationError(f"scenario mismatch for reading_id {reading_id}")

        features = tuple(float(record[channel]) for channel in FEATURE_CHANNELS)
        joined.append(
            LabeledReading(
                reading_id=reading_id,
                device_id=record["device_id"],
                timestamp=record["timestamp"],
                timestamp_utc=sensor_ts,
                features=features,
                label=float(reference[LABEL_COLUMN]),
                scenario=scenario,
                session_id=session_id,
            )
        )
    return joined


def load_reading_session_manifest(path: Path) -> dict[str, dict[str, str]]:
    raw = load_json(path)
    if isinstance(raw, dict):
        mapping: dict[str, dict[str, str]] = {}
        for reading_id, entry in raw.items():
            if not isinstance(entry, dict) or "session_id" not in entry:
                raise DataValidationError(f"invalid session manifest entry for {reading_id}")
            mapping[reading_id] = {
                "session_id": entry["session_id"],
                "scenario": entry.get("scenario", ""),
            }
        return mapping
    if isinstance(raw, list):
        mapping = {}
        for entry in raw:
            if not isinstance(entry, dict) or "reading_id" not in entry:
                raise DataValidationError("invalid session manifest list entry")
            mapping[entry["reading_id"]] = {
                "session_id": entry["session_id"],
                "scenario": entry.get("scenario", ""),
            }
        return mapping
    raise DataValidationError("session manifest must be a JSON object or list")


def load_session_manifest(dataset_dir: Path) -> list[dict]:
    path = Path(dataset_dir) / "session_manifest.json"
    raw = load_json(path)
    if not isinstance(raw, list):
        raise DataValidationError("session_manifest.json must be a list")
    return raw


def load_dataset(dataset_dir: Path, validate: bool = True) -> tuple[list[LabeledReading], list[dict], dict]:
    dataset_dir = Path(dataset_dir)
    sensor_records = load_json(dataset_dir / "sensor_readings.json")
    reference_records = load_json(dataset_dir / "glucose_reference.json")
    if validate:
        validate_sensor_records(sensor_records)
        validate_reference_records(reference_records)

    session_mapping = load_reading_session_manifest(dataset_dir / "reading_session_manifest.json")
    session_manifest = load_session_manifest(dataset_dir)
    metadata_path = dataset_dir / "dataset_metadata.json"
    metadata = load_json(metadata_path) if metadata_path.exists() else {}

    joined = join_sensor_and_reference(sensor_records, reference_records, session_mapping)
    manifest_ids = {reading_id for entry in session_manifest for reading_id in entry["reading_ids"]}
    joined_ids = {reading.reading_id for reading in joined}
    if manifest_ids != joined_ids:
        raise DataValidationError("session manifest reading_ids do not match dataset reading_ids")
    return joined, session_manifest, metadata


def split_sessions(session_manifest: Sequence[Mapping], min_sessions_per_scenario: int = 3) -> SessionSplit:
    grouped: dict[str, list[str]] = {}
    for entry in session_manifest:
        scenario = entry["scenario"]
        grouped.setdefault(scenario, []).append(entry["session_id"])

    train: list[str] = []
    validation: list[str] = []
    test: list[str] = []
    for scenario in sorted(grouped):
        session_ids = sorted(grouped[scenario])
        if len(session_ids) < min_sessions_per_scenario:
            raise DataValidationError(
                f"scenario {scenario} needs at least {min_sessions_per_scenario} sessions for train/validation/test split"
            )
        train.extend(session_ids[:-2])
        validation.append(session_ids[-2])
        test.append(session_ids[-1])

    split = SessionSplit(
        train=tuple(sorted(train)),
        validation=tuple(sorted(validation)),
        test=tuple(sorted(test)),
    )
    validate_session_split(split)
    return split


def validate_session_split(split: SessionSplit) -> None:
    sets = [set(split.train), set(split.validation), set(split.test)]
    if any(len(items) == 0 for items in sets):
        raise DataValidationError("train, validation, and test session sets must be non-empty")
    if sets[0] & sets[1] or sets[0] & sets[2] or sets[1] & sets[2]:
        raise DataValidationError("session split overlap detected")


def _group_readings_by_session(readings: Iterable[LabeledReading]) -> dict[str, list[LabeledReading]]:
    grouped: dict[str, list[LabeledReading]] = {}
    for reading in readings:
        grouped.setdefault(reading.session_id, []).append(reading)
    return grouped


def build_session_windows(
    readings: Sequence[LabeledReading],
    session_id: str,
    scenario: str,
    window_size: int = WINDOW_SIZE,
    stride: int = 5,
    interval_seconds: int = SAMPLING_INTERVAL_SECONDS,
) -> WindowDataset:
    if window_size <= 0:
        raise WindowValidationError("window_size must be positive")
    if stride <= 0:
        raise WindowValidationError("stride must be positive")
    if not readings:
        return WindowDataset(
            windows=np.empty((0, len(FEATURE_CHANNELS), window_size), dtype=np.float32),
            targets=np.empty((0,), dtype=np.float32),
        )

    ordered = sorted(readings, key=lambda item: (item.timestamp_utc, item.reading_id))
    seen_ids: set[str] = set()
    for reading in ordered:
        if reading.reading_id in seen_ids:
            raise WindowValidationError(f"duplicate reading_id in session {session_id}")
        seen_ids.add(reading.reading_id)

    for previous, current in zip(ordered, ordered[1:]):
        delta = (current.timestamp_utc - previous.timestamp_utc).total_seconds()
        if not math.isclose(delta, float(interval_seconds), rel_tol=0.0, abs_tol=1e-6):
            raise WindowValidationError(
                f"session {session_id} has non-contiguous interval {delta} seconds between "
                f"{previous.reading_id} and {current.reading_id}"
            )

    if len(ordered) < window_size:
        return WindowDataset(
            windows=np.empty((0, len(FEATURE_CHANNELS), window_size), dtype=np.float32),
            targets=np.empty((0,), dtype=np.float32),
        )

    windows: list[np.ndarray] = []
    targets: list[float] = []
    reading_ids: list[tuple[str, ...]] = []
    window_ids: list[str] = []
    session_ids: list[str] = []
    scenarios: list[str] = []
    starts: list[str] = []
    ends: list[str] = []
    for start in range(0, len(ordered) - window_size + 1, stride):
        chunk = ordered[start : start + window_size]
        matrix = np.asarray([item.features for item in chunk], dtype=np.float32).T
        if matrix.shape != (len(FEATURE_CHANNELS), window_size):
            raise WindowValidationError(f"unexpected window shape {matrix.shape}")
        windows.append(matrix)
        targets.append(float(chunk[-1].label))
        reading_ids.append(tuple(item.reading_id for item in chunk))
        window_ids.append(f"WINDOW-{session_id}-{start + 1:06d}")
        session_ids.append(session_id)
        scenarios.append(scenario)
        starts.append(chunk[0].timestamp)
        ends.append(chunk[-1].timestamp)

    return WindowDataset(
        windows=np.stack(windows).astype(np.float32),
        targets=np.asarray(targets, dtype=np.float32),
        reading_ids=reading_ids,
        window_ids=window_ids,
        session_ids=session_ids,
        scenarios=scenarios,
        window_start_timestamps=starts,
        window_end_timestamps=ends,
    )


def concatenate_window_datasets(items: Sequence[WindowDataset]) -> WindowDataset:
    non_empty = [item for item in items if len(item) > 0]
    if not non_empty:
        return WindowDataset(
            windows=np.empty((0, len(FEATURE_CHANNELS), WINDOW_SIZE), dtype=np.float32),
            targets=np.empty((0,), dtype=np.float32),
        )
    return WindowDataset(
        windows=np.concatenate([item.windows for item in non_empty], axis=0),
        targets=np.concatenate([item.targets for item in non_empty], axis=0),
        reading_ids=[value for item in non_empty for value in item.reading_ids],
        window_ids=[value for item in non_empty for value in item.window_ids],
        session_ids=[value for item in non_empty for value in item.session_ids],
        scenarios=[value for item in non_empty for value in item.scenarios],
        window_start_timestamps=[value for item in non_empty for value in item.window_start_timestamps],
        window_end_timestamps=[value for item in non_empty for value in item.window_end_timestamps],
    )


def build_windows_for_sessions(
    readings: Sequence[LabeledReading],
    session_ids: Sequence[str],
    window_size: int = WINDOW_SIZE,
    stride: int = 5,
    interval_seconds: int = SAMPLING_INTERVAL_SECONDS,
) -> WindowDataset:
    grouped = _group_readings_by_session(readings)
    datasets: list[WindowDataset] = []
    for session_id in session_ids:
        session_readings = grouped.get(session_id)
        if not session_readings:
            raise WindowValidationError(f"session {session_id} has no readings")
        scenario = session_readings[0].scenario
        datasets.append(
            build_session_windows(
                session_readings,
                session_id=session_id,
                scenario=scenario,
                window_size=window_size,
                stride=stride,
                interval_seconds=interval_seconds,
            )
        )
    return concatenate_window_datasets(datasets)


def build_windows_for_split(
    readings: Sequence[LabeledReading],
    split: SessionSplit,
    window_size: int = WINDOW_SIZE,
    train_stride: int = 1,
    eval_stride: int = 5,
    interval_seconds: int = SAMPLING_INTERVAL_SECONDS,
) -> dict[str, WindowDataset]:
    return {
        "train": build_windows_for_sessions(
            readings,
            split.train,
            window_size=window_size,
            stride=train_stride,
            interval_seconds=interval_seconds,
        ),
        "validation": build_windows_for_sessions(
            readings,
            split.validation,
            window_size=window_size,
            stride=eval_stride,
            interval_seconds=interval_seconds,
        ),
        "test": build_windows_for_sessions(
            readings,
            split.test,
            window_size=window_size,
            stride=eval_stride,
            interval_seconds=interval_seconds,
        ),
    }


def build_ml_input_from_window(dataset: WindowDataset, index: int, device_id: str = "SIM-DEVICE-001") -> dict:
    if index < 0 or index >= len(dataset):
        raise IndexError("window index out of range")
    matrix = dataset.windows[index]
    rows = []
    for time_index in range(matrix.shape[1]):
        row = {
            channel: float(matrix[channel_index, time_index])
            for channel_index, channel in enumerate(FEATURE_CHANNELS)
        }
        row["signal_quality"] = int(round(row["signal_quality"]))
        rows.append(row)
    return {
        "window_id": dataset.window_ids[index],
        "device_id": device_id,
        "window_start": dataset.window_start_timestamps[index],
        "window_end": dataset.window_end_timestamps[index],
        "sampling_interval_seconds": SAMPLING_INTERVAL_SECONDS,
        "reading_ids": list(dataset.reading_ids[index]),
        "features": rows,
    }
