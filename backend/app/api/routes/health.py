from fastapi import APIRouter, Request


router = APIRouter(prefix="/api/v1", tags=["health"])


@router.get("/health")
def health(request: Request):
    repository = request.app.state.repository
    get_health = getattr(repository, "get_health", None)
    if callable(get_health):
        return get_health()
    return {
        "status": "ok",
        "aws_connected": False,
        "ml_inference_connected": False,
        "synthetic_data_indicator": "SIMULATED_ESTIMATE",
    }
