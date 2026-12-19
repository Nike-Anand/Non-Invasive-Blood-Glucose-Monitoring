from app.main import create_app
from app.repositories.mock_repository import MockRepository
from fastapi.testclient import TestClient


def test_invalid_limit_returns_structured_422(client):
    response = client.get("/api/v1/readings/history", params={"limit": 1001})
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert "request_id" in body["error"]


def test_invalid_timestamp_returns_structured_422(client):
    response = client.get(
        "/api/v1/predictions/history",
        params={"start": "not-a-date"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_timezone_is_required(client):
    response = client.get(
        "/api/v1/readings/history",
        params={"start": "2026-12-18T10:30:00"},
    )
    assert response.status_code == 422


def test_reverse_timestamp_range_is_rejected(client):
    response = client.get(
        "/api/v1/readings/history",
        params={
            "start": "2026-12-18T10:31:00Z",
            "end": "2026-12-18T10:30:00Z",
        },
    )
    assert response.status_code == 422


def test_empty_repository(client, app):
    app.state.repository = MockRepository(readings=[], predictions=[], evaluation=None)
    response = client.get("/api/v1/readings/history")
    assert response.status_code == 200
    assert response.json() == []
