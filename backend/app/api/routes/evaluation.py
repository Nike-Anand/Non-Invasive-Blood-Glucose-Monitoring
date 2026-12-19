from fastapi import APIRouter, HTTPException, Request

from app.services.evaluation_service import EvaluationService


router = APIRouter(prefix="/api/v1", tags=["evaluation"])


@router.get("/evaluation")
def evaluation(request: Request):
    service = EvaluationService(request.app.state.repository)
    result = service.get()
    if result is None:
        raise HTTPException(status_code=404, detail="Model evaluation artifacts are unavailable")
    return result
