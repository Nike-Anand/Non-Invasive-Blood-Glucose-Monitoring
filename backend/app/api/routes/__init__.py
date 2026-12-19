from .health import router as health_router
from .readings import router as readings_router
from .predictions import router as predictions_router
from .evaluation import router as evaluation_router

__all__ = ["health_router", "readings_router", "predictions_router", "evaluation_router"]
