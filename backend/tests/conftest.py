import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

from app.main import create_app
from app.repositories.mock_repository import MockRepository


@pytest.fixture
def app():
    return create_app(MockRepository())


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client
