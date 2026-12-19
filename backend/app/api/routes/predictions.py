from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request

from app.api.validation import parse_timestamp
from app.repositories.interface import RepositoryInterface
from app.schemas.prediction import Prediction
from app.services.prediction_service import PredictionService


router = APIRouter(prefix="/api/v1", tags=["predictions"])


def repository(request: Request) -> RepositoryInterface:
    return request.app.state.repository


def _validate_range(
    start: str | None,
    end: str | None,
) -> tuple[datetime | None, datetime | None]:
    start = parse_timestamp(start, "start")
    end = parse_timestamp(end, "end")
    if start and end and start > end:
        raise HTTPException(status_code=422, detail="start must be earlier than or equal to end")
    return start, end


@router.get("/predictions/latest", response_model=Prediction)
def latest_prediction(
    request: Request,
    device_id: Annotated[str, Query(pattern=r"^SIM-[A-Z0-9-]+$")] = "SIM-DEVICE-001",
):
    service = PredictionService(repository(request))
    result = service.latest(device_id)
    if result is None:
        raise HTTPException(status_code=404, detail=f"No predictions found for device {device_id}")
    return result


@router.get("/predictions/history", response_model=list[Prediction])
def prediction_history(
    request: Request,
    device_id: Annotated[str, Query(pattern=r"^SIM-[A-Z0-9-]+$")] = "SIM-DEVICE-001",
    start: str | None = None,
    end: str | None = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
):
    start, end = _validate_range(start, end)
    service = PredictionService(repository(request))
    return service.history(device_id, start, end, limit)
