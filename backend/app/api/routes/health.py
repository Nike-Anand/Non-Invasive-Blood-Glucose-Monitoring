from fastapi import APIRouter


router = APIRouter(prefix="/api/v1", tags=["health"])


@router.get("/health")
def health():
    return {
        "status": "ok",
        "aws_connected": False,
        "ml_inference_connected": False,
        "synthetic_data_indicator": "SIMULATED_ESTIMATE",
    }
