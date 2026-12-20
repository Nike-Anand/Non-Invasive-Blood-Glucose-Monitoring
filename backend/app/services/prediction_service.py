from datetime import datetime, timedelta

from app.repositories.interface import RepositoryInterface
from app.schemas.prediction import Prediction
from app.window_validation import parse_utc_timestamp, validate_prediction_window


class PredictionService:
    def __init__(self, repository: RepositoryInterface) -> None:
        self.repository = repository

    def latest(self, device_id: str):
        prediction = self.repository.get_prediction_latest(device_id)
        if prediction is not None:
            self.validate_prediction(prediction, device_id)
        return prediction

    def history(self, device_id: str, start: datetime | None, end: datetime | None, limit: int):
        predictions = self.repository.get_predictions(device_id, start, end, limit)
        for prediction in predictions:
            self.validate_prediction(prediction, device_id)
        return predictions

    def validate_prediction(self, prediction: dict, device_id: str) -> None:
        validated = Prediction.model_validate(prediction)
        window_end = parse_utc_timestamp(validated.timestamp)
        window_start = window_end - timedelta(seconds=5 * 59)
        readings = self.repository.get_readings(
            device_id,
            window_start,
            window_end,
            limit=1000,
        )
        validate_prediction_window(prediction, device_id, readings)
