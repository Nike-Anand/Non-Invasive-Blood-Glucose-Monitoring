def test_health_endpoint(client):
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["aws_connected"] is False
    assert response.json()["ml_inference_connected"] is False


def test_health_uses_get_only(client):
    assert client.post("/api/v1/health").status_code == 405
