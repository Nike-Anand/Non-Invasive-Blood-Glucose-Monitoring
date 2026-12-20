import logging
import os
import uuid

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.routes import (
    evaluation_router,
    health_router,
    predictions_router,
    readings_router,
)
from app.config import FRONTEND_ORIGIN
from app.repositories.cloud_repository import (
    CloudRepository,
    CloudRepositoryUnavailableError,
)
from app.repositories.mock_repository import MockRepository
from app.repositories.interface import RepositoryInterface
from fastapi.middleware.cors import CORSMiddleware


LOGGER = logging.getLogger("backend")
REPOSITORY_MODE_ENV_VAR = "BACKEND_REPOSITORY"


def _configured_repository() -> RepositoryInterface:
    mode = os.environ.get(REPOSITORY_MODE_ENV_VAR, "mock").strip().lower()
    if mode == "mock":
        return MockRepository()
    if mode == "cloud":
        return CloudRepository.from_environment()
    raise ValueError(f"{REPOSITORY_MODE_ENV_VAR} must be 'mock' or 'cloud'")


def error_response(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "code": code,
                "message": message,
                "request_id": str(uuid.uuid4()),
            }
        },
    )


def create_app(
    repository: RepositoryInterface | None = None,
    frontend_origin: str = FRONTEND_ORIGIN,
) -> FastAPI:
    if not frontend_origin or frontend_origin == "*":
        raise ValueError("frontend_origin must be a specific origin, not a wildcard")
    allowed_origin = frontend_origin.rstrip("/")

    app = FastAPI(
        title="Non-Invasive Blood Glucose Monitoring API",
        version="0.1.0",
        description="Synthetic glucose prototype API. No real patient or clinical data.",
    )
    app.state.repository = (
        repository if repository is not None else _configured_repository()
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[allowed_origin],
        allow_credentials=False,
        allow_methods=["GET"],
        allow_headers=["Authorization", "Content-Type"],
    )

    app.include_router(health_router)
    app.include_router(readings_router)
    app.include_router(predictions_router)
    app.include_router(evaluation_router)

    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException):
        code = "NOT_FOUND" if exc.status_code == 404 else "VALIDATION_ERROR"
        if exc.status_code >= 500:
            code = "INTERNAL_ERROR"
        message = exc.detail if isinstance(exc.detail, str) else "Request failed"
        return error_response(exc.status_code, code, message)

    @app.exception_handler(StarletteHTTPException)
    async def routing_exception_handler(request: Request, exc: StarletteHTTPException):
        if exc.status_code == 404:
            code = "NOT_FOUND"
        elif exc.status_code == 405:
            code = "METHOD_NOT_ALLOWED"
        else:
            code = "HTTP_ERROR"
        message = exc.detail if isinstance(exc.detail, str) else "Request failed"
        response = error_response(exc.status_code, code, message)
        if exc.headers:
            response.headers.update(exc.headers)
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        message = "Invalid request parameters"
        if exc.errors():
            first = exc.errors()[0]
            location = ".".join(str(part) for part in first["loc"])
            message = f"{location}: {first['msg']}"
        return error_response(422, "VALIDATION_ERROR", message)

    @app.exception_handler(Exception)
    async def internal_exception_handler(request: Request, exc: Exception):
        LOGGER.exception("Unhandled API exception")
        response = error_response(
            500,
            "INTERNAL_ERROR",
            "An unexpected server error occurred",
        )
        if request.headers.get("origin") == allowed_origin:
            response.headers["Access-Control-Allow-Origin"] = allowed_origin
            response.headers["Vary"] = "Origin"
        return response

    @app.exception_handler(CloudRepositoryUnavailableError)
    async def cloud_unavailable_handler(
        request: Request,
        exc: CloudRepositoryUnavailableError,
    ):
        LOGGER.warning("Cloud repository is unavailable: %s", exc)
        return error_response(
            503,
            "SERVICE_UNAVAILABLE",
            "Cloud data service is temporarily unavailable",
        )

    return app


app = create_app()

