import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.config import ARTIFACTS_DIR, DEFAULT_DEVICE_ID, SYNTHETIC_DATA_INDICATOR


class MockRepository:
    def __init__(
        self,
        readings: list[dict[str, Any]] | None = None,
        predictions: list[dict[str, Any]] | None = None,
        evaluation: dict[str, Any] | None = None,
    ) -> None:
        self.readings = readings if readings is not None else self._generate_readings()
        self.predictions = predictions if predictions is not None else self._generate_predictions()
        self.evaluation = evaluation if evaluation is not None else self._load_evaluation()
        self._deduplicate()

    @staticmethod
    def _utc_string(value: datetime) -> str:
        return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _generate_readings(self) -> list[dict[str, Any]]:
        start = datetime(2026, 12, 18, 10, 30, tzinfo=timezone.utc)
        readings = []
        for index in range(60):
            timestamp = start + timedelta(seconds=5 * index)
            cycle = index / 59.0
            timestamp_id = timestamp.strftime("%Y%m%dT%H%M%SZ")
            readings.append(
                {
                    "reading_id": f"READING-{DEFAULT_DEVICE_ID}-{timestamp_id}-{index + 1:06d}",
                    "device_id": DEFAULT_DEVICE_ID,
                    "timestamp": self._utc_string(timestamp),
                    "nir_intensity": round(0.70 + 0.015 * cycle, 4),
                    "ppg_red": round(0.66 + 0.014 * cycle, 4),
                    "ppg_ir": round(0.72 + 0.016 * cycle, 4),
                    "temperature_c": round(33.2 + 0.1 * cycle, 2),
                    "motion_x": round(0.02 * (1 - cycle), 4),
                    "motion_y": round(-0.01 * (1 - cycle), 4),
                    "motion_z": round(1.0 + 0.005 * cycle, 4),
                    "contact_pressure": round(0.83 - 0.02 * cycle, 4),
                    "signal_quality": max(0, min(100, 92 - index // 20)),
                }
            )
        return readings

    def _generate_predictions(self) -> list[dict[str, Any]]:
        predictions = []
        for index in range(12):
            reading_index = 48 + index
            if reading_index >= len(self.readings):
                reading_index = len(self.readings) - 1
            reading = self.readings[reading_index]
            reading_ids = [
                item["reading_id"] for item in self.readings
            ]
            predictions.append(
                {
                    "prediction_id": f"pred-20261218-{reading_index:06d}",
                    "timestamp": reading["timestamp"],
                    "window_id": f"WINDOW-{DEFAULT_DEVICE_ID}-20261218T103000Z-{index + 1:06d}",
                    "reading_ids": reading_ids,
                    "estimated_glucose_mg_dl": round(118.0 + index * 0.35, 3),
                    "model_version": "v0.1.0",
                    "input_quality": max(0, 92 - index // 4),
                    "prediction_status": "ok",
                    "synthetic_data_indicator": SYNTHETIC_DATA_INDICATOR,
                }
            )
        return predictions

    def _load_evaluation(self) -> dict[str, Any] | None:
        metrics_path = ARTIFACTS_DIR / "metrics.json"
        manifest_path = ARTIFACTS_DIR / "manifest.json"
        if not metrics_path.exists() or not manifest_path.exists():
            return None
        metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        return {
            "model_version": metrics["model_version"],
            "preprocessing_version": metrics["preprocessing_version"],
            "held_out_test_session_ids": metrics["held_out_test_session_ids"],
            "validation_session_ids": metrics["validation_session_ids"],
            "train_session_ids": metrics["train_session_ids"],
            "synthetic_data_disclaimer": metrics["synthetic_data_disclaimer"],
            "synthetic_data_indicator": "SIMULATED_ESTIMATE",
            "models": metrics["models"],
            "training": metrics["training"],
            "window_config": manifest["window_config"],
            "architectures": manifest["architectures"],
            "dataset_metadata": manifest["dataset_metadata"],
        }

    def _deduplicate(self) -> None:
        unique_readings = {}
        for reading in self.readings:
            unique_readings.setdefault(reading["reading_id"], reading)
        self.readings = list(unique_readings.values())

        unique_predictions = {}
        for prediction in self.predictions:
            unique_predictions.setdefault(prediction["prediction_id"], prediction)
        self.predictions = list(unique_predictions.values())

    @staticmethod
    def _parse_timestamp(value: str) -> datetime:
        normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
        parsed = datetime.fromisoformat(normalized)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    @classmethod
    def _filter(
        cls,
        records: list[dict[str, Any]],
        start: datetime | None,
        end: datetime | None,
        limit: int,
    ) -> list[dict[str, Any]]:
        filtered = []
        for record in records:
            timestamp = cls._parse_timestamp(record["timestamp"])
            if start and timestamp < start:
                continue
            if end and timestamp > end:
                continue
            filtered.append(record)
        return sorted(
            filtered,
            key=lambda item: cls._parse_timestamp(item["timestamp"]),
            reverse=True,
        )[:limit]

    def get_reading_latest(self, device_id: str):
        matches = [item for item in self.readings if item["device_id"] == device_id]
        if not matches:
            return None
        reading = sorted(
            matches,
            key=lambda item: self._parse_timestamp(item["timestamp"]),
            reverse=True,
        )[0]
        prediction = None
        for item in sorted(
            self.predictions,
            key=lambda value: self._parse_timestamp(value["timestamp"]),
            reverse=True,
        ):
            if reading["reading_id"] in item["reading_ids"]:
                prediction = item
                break
        return {
            "device_id": reading["device_id"],
            "reading_id": reading["reading_id"],
            "timestamp": reading["timestamp"],
            "reading": reading,
            "prediction": prediction,
            "synthetic_data_indicator": SYNTHETIC_DATA_INDICATOR,
        }

    def get_readings(
        self,
        device_id: str,
        start: datetime | None,
        end: datetime | None,
        limit: int,
    ):
        matches = [item for item in self.readings if item["device_id"] == device_id]
        return self._filter(matches, start, end, limit)

    def get_prediction_latest(self, device_id: str):
        if not self.predictions:
            return None
        matches = [
            item for item in self.predictions
            if any(
                reading["device_id"] == device_id
                and reading["reading_id"] in item["reading_ids"]
                for reading in self.readings
            )
        ]
        if not matches:
            return None
        return sorted(
            matches,
            key=lambda item: self._parse_timestamp(item["timestamp"]),
            reverse=True,
        )[0]

    def get_predictions(
        self,
        device_id: str,
        start: datetime | None,
        end: datetime | None,
        limit: int,
    ):
        reading_ids = {
            item["reading_id"]
            for item in self.readings
            if item["device_id"] == device_id
        }
        matches = [item for item in self.predictions if reading_ids.intersection(item["reading_ids"])]
        return self._filter(matches, start, end, limit)

    def get_evaluation(self):
        return self.evaluation
