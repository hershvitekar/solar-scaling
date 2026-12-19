"""Test setup: every test runs offline against fixtures, never Google.

The fixtures come from a Claude subagent that played the Google Geocoding and
Static Maps APIs (tests/fixtures/api_standin.json, rendered by
scripts/render_fixtures.py).
"""
import os
import tempfile

os.environ["SOLAR_PROVIDER"] = "fixture"
os.environ["GOOGLE_MAPS_API_KEY"] = ""
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(tempfile.mkdtemp(), "import.db")

import pytest  # noqa: E402
import requests  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app import config  # noqa: E402
from app.database import get_db, init_db  # noqa: E402
from app.main import app, provider_dependency  # noqa: E402
from app.providers.fixture import FixtureProvider  # noqa: E402

FIXTURE_DIR = os.path.join(os.path.dirname(__file__), "fixtures")


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*a, **k):
        raise AssertionError("A test tried to call a real external API")
    monkeypatch.setattr(requests, "get", blocked)
    monkeypatch.setattr(requests, "post", blocked)
    monkeypatch.setattr(requests.Session, "request", blocked)


@pytest.fixture
def provider():
    return FixtureProvider(FIXTURE_DIR)


@pytest.fixture
def client(tmp_path, provider):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    init_db(engine)
    Session = sessionmaker(bind=engine)

    def _db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[provider_dependency] = lambda: provider
    yield TestClient(app)
    app.dependency_overrides.clear()
