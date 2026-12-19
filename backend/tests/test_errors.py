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
