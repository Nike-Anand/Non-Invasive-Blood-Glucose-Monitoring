import pytest

from app.main import create_app
from fastapi.testclient import TestClient


class BrokenRepository:
    def get_reading_latest(self, device_id):
        raise RuntimeError("simulated internal failure")


def test_internal_error_is_structured():
    app = create_app()
    app.state.repository = BrokenRepository()
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/api/v1/readings/latest")
    assert response.status_code == 500
    body = response.json()
    assert body["error"]["code"] == "INTERNAL_ERROR"
    assert "request_id" in body["error"]
    assert "simulated internal" not in body["error"]["message"]


def test_internal_error_includes_cors_headers_for_allowed_origin():
    app = create_app(repository=BrokenRepository())
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get(
            "/api/v1/readings/latest",
            headers={"Origin": "http://localhost:5173"},
        )

    assert response.status_code == 500
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert response.headers["vary"] == "Origin"
    assert "access-control-allow-credentials" not in response.headers
    body = response.json()
    assert set(body) == {"error"}
    assert body["error"]["code"] == "INTERNAL_ERROR"
    assert body["error"]["message"] == "An unexpected server error occurred"
    assert body["error"]["request_id"]


@pytest.mark.parametrize(
    ("method", "path", "status_code", "error_code"),
    [
        ("GET", "/api/v1/unknown-route", 404, "NOT_FOUND"),
        ("POST", "/api/v1/health", 405, "METHOD_NOT_ALLOWED"),
    ],
)
def test_routing_errors_use_structured_response_and_allow_cors(
    method,
    path,
    status_code,
    error_code,
):
    with TestClient(create_app()) as client:
        response = client.request(
            method,
            path,
            headers={"Origin": "http://localhost:5173"},
        )

    assert response.status_code == status_code
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "access-control-allow-credentials" not in response.headers
    if status_code == 405:
        assert response.headers["allow"] == "GET"
    body = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message", "request_id"}
    assert body["error"]["code"] == error_code
    assert body["error"]["message"]
    assert body["error"]["request_id"]
