import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.repositories.mock_repository import MockRepository
from app.schemas.prediction import Prediction
from app.schemas.reading import Reading


@pytest.fixture
def repository():
    return MockRepository()


@pytest.mark.parametrize(
    ("route", "mutate"),
    [
        (
            "/api/v1/readings/latest",
            lambda repository: repository.readings[-1].update(
                {"reading_id": "invalid-reading-id"}
            ),
        ),
        (
            "/api/v1/readings/history",
            lambda repository: repository.readings[-1].update(
                {"timestamp": "not-a-date"}
            ),
        ),
        (
            "/api/v1/predictions/latest",
            lambda repository: repository.predictions[-1].update(
                {"prediction_status": "unknown"}
            ),
        ),
        (
            "/api/v1/predictions/history",
            lambda repository: repository.predictions[-1]["reading_ids"].__setitem__(
                0, "invalid-reading-id"
            ),
        ),
        (
            "/api/v1/evaluation",
            lambda repository: repository.evaluation.update(
                {"synthetic_data_indicator": "REAL"}
            ),
        ),
    ],
)
def test_invalid_repository_response_returns_structured_server_error(
    repository,
    route,
    mutate,
):
    mutate(repository)
    app = create_app(repository=repository)
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get(route)

    assert response.status_code == 500
    body = response.json()
    assert body["error"]["code"] == "INTERNAL_ERROR"
    assert body["error"]["message"] == "An unexpected server error occurred"
    assert body["error"]["request_id"]


def test_valid_latest_and_history_responses_are_validated(client):
    assert client.get("/api/v1/readings/latest").status_code == 200
    assert client.get("/api/v1/readings/history").status_code == 200
    assert client.get("/api/v1/predictions/latest").status_code == 200
    assert client.get("/api/v1/predictions/history").status_code == 200
    assert client.get("/api/v1/evaluation").status_code == 200


def test_reading_accepts_integral_float_quality():
    reading = MockRepository().readings[0]
    reading["signal_quality"] = 92.0
    validated = Reading.model_validate(reading)
    assert validated.signal_quality == 92
    assert isinstance(validated.signal_quality, int)


def test_prediction_accepts_integral_float_quality():
    prediction = MockRepository().predictions[0]
    prediction["input_quality"] = 92.0
    validated = Prediction.model_validate(prediction)
    assert validated.input_quality == 92
    assert isinstance(validated.input_quality, int)


@pytest.mark.parametrize("invalid_quality", [92.5, "92", True])
def test_reading_rejects_invalid_quality_types(invalid_quality):
    reading = MockRepository().readings[0]
    reading["signal_quality"] = invalid_quality
    with pytest.raises(ValueError):
        Reading.model_validate(reading)


@pytest.mark.parametrize("invalid_quality", [92.5, "92", True])
def test_prediction_rejects_invalid_quality_types(invalid_quality):
    prediction = MockRepository().predictions[0]
    prediction["input_quality"] = invalid_quality
    with pytest.raises(ValueError):
        Prediction.model_validate(prediction)
