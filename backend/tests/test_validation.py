from fastapi.testclient import TestClient
from datetime import timezone

from app.api.validation import parse_timestamp
from app.repositories.mock_repository import MockRepository


def test_parse_timestamp_normalizes_utc_timestamp():
    parsed = parse_timestamp("2026-12-18T10:30:00Z", "start")
    assert parsed is not None
    assert parsed.tzinfo is timezone.utc
    assert parsed.isoformat() == "2026-12-18T10:30:00+00:00"


def test_parse_timestamp_normalizes_positive_offset():
    parsed = parse_timestamp("2026-12-18T12:30:00+02:00", "start")
    assert parsed is not None
    assert parsed.tzinfo is timezone.utc
    assert parsed.isoformat() == "2026-12-18T10:30:00+00:00"


def test_parse_timestamp_normalizes_negative_offset():
    parsed = parse_timestamp("2026-12-18T05:30:00-05:00", "start")
    assert parsed is not None
    assert parsed.tzinfo is timezone.utc
    assert parsed.isoformat() == "2026-12-18T10:30:00+00:00"


def test_parse_timestamp_equivalent_instants_are_equal():
    utc_value = parse_timestamp("2026-12-18T10:30:00Z", "start")
    positive_offset = parse_timestamp("2026-12-18T12:30:00+02:00", "end")
    negative_offset = parse_timestamp("2026-12-18T05:30:00-05:00", "end")
    assert utc_value == positive_offset == negative_offset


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


def test_reverse_timestamp_range_with_offsets_is_rejected(client):
    response = client.get(
        "/api/v1/readings/history",
        params={
            "start": "2026-12-18T12:31:00+02:00",
            "end": "2026-12-18T09:30:00Z",
        },
    )
    assert response.status_code == 422


def test_equivalent_offset_range_is_accepted(client):
    response = client.get(
        "/api/v1/readings/history",
        params={
            "start": "2026-12-18T12:30:00+02:00",
            "end": "2026-12-18T05:30:00-05:00",
        },
    )
    assert response.status_code == 200
def test_empty_repository(client, app):
    app.state.repository = MockRepository(readings=[], predictions=[], evaluation=None)
    response = client.get("/api/v1/readings/history")
    assert response.status_code == 200
    assert response.json() == []
