import pytest

from app.main import create_app
from app.repositories.cloud_repository import CloudRepository
from app.repositories.mock_repository import MockRepository


def test_mock_repository_remains_the_default():
    app = create_app()

    assert isinstance(app.state.repository, MockRepository)


def test_cloud_mode_is_explicit_and_never_falls_back_when_configuration_is_missing(
    monkeypatch,
):
    monkeypatch.setenv("BACKEND_REPOSITORY", "cloud")
    monkeypatch.delenv("S3_BUCKET_NAME", raising=False)

    with pytest.raises(ValueError, match="S3_BUCKET_NAME"):
        create_app()


def test_cloud_mode_uses_cloud_repository_factory(monkeypatch):
    expected = object()
    monkeypatch.setenv("BACKEND_REPOSITORY", "cloud")
    monkeypatch.setattr(
        CloudRepository,
        "from_environment",
        classmethod(lambda cls: expected),
    )

    app = create_app()

    assert app.state.repository is expected
