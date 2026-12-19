from datetime import datetime

from app.repositories.interface import RepositoryInterface


class PredictionService:
    def __init__(self, repository: RepositoryInterface) -> None:
        self.repository = repository

    def latest(self, device_id: str):
        return self.repository.get_prediction_latest(device_id)

    def history(self, device_id: str, start: datetime | None, end: datetime | None, limit: int):
        return self.repository.get_predictions(device_id, start, end, limit)
