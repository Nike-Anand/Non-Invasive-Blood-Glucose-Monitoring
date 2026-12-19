from fastapi.testclient import TestClient

from app.main import create_app


def test_configured_frontend_origin_is_allowed(client):
    response = client.get(
        "/api/v1/health",
        headers={"Origin": "http://localhost:5173"},
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "access-control-allow-credentials" not in response.headers


def test_disallowed_origin_is_not_granted_cors_access(client):
    response = client.get(
        "/api/v1/health",
        headers={"Origin": "http://localhost:3000"},
    )
    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers


def test_preflight_allows_required_method_and_headers(client):
    response = client.options(
        "/api/v1/readings/latest",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "GET" in response.headers["access-control-allow-methods"]
    allowed_headers = response.headers["access-control-allow-headers"].lower()
    assert "authorization" in allowed_headers
    assert "content-type" in allowed_headers


def test_app_accepts_a_configured_non_default_frontend_origin():
    app = create_app(frontend_origin="http://localhost:3000")
    with TestClient(app) as client:
        response = client.get(
            "/api/v1/health",
            headers={"Origin": "http://localhost:3000"},
        )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"


def test_wildcard_frontend_origin_is_rejected():
    try:
        create_app(frontend_origin="*")
    except ValueError as error:
        assert "wildcard" in str(error)
    else:
        raise AssertionError("Expected wildcard frontend origin to be rejected")
