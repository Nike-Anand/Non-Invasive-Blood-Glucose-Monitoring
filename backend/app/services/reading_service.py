from datetime import datetime

from app.repositories.interface import RepositoryInterface
from app.services.prediction_service import PredictionService


class ReadingService:
    def __init__(self, repository: RepositoryInterface) -> None:
        self.repository = repository

    def latest(self, device_id: str):
        result = self.repository.get_reading_latest(device_id)
        if result is not None and result.get("prediction") is not None:
            PredictionService(self.repository).validate_prediction(
                result["prediction"],
                device_id,
            )
        return result

    def history(self, device_id: str, start: datetime | None, end: datetime | None, limit: int):
        return self.repository.get_readings(device_id, start, end, limit)
