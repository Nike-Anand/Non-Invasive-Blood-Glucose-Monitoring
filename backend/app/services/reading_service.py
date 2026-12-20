from datetime import datetime

from app.repositories.interface import RepositoryInterface
from app.schemas.reading import LatestReading
from app.services.prediction_service import PredictionService


class ReadingService:
    def __init__(self, repository: RepositoryInterface) -> None:
        self.repository = repository

    def latest(self, device_id: str):
        result = self.repository.get_reading_latest(device_id)
        if result is None:
            return None

        latest = LatestReading.model_validate(result)
        if latest.device_id != device_id:
            raise ValueError("Latest reading device_id must match the requested device_id")
        if (
            latest.reading_id != latest.reading.reading_id
            or latest.device_id != latest.reading.device_id
            or latest.timestamp != latest.reading.timestamp
        ):
            raise ValueError("Latest reading wrapper fields must match the nested reading")
        if latest.prediction is not None:
            PredictionService(self.repository).validate_prediction(
                result["prediction"],
                device_id,
            )
        return result

    def history(self, device_id: str, start: datetime | None, end: datetime | None, limit: int):
        return self.repository.get_readings(device_id, start, end, limit)
