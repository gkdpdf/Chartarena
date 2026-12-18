from __future__ import annotations

import os
import tempfile
from datetime import date

_tmp = tempfile.mkdtemp(prefix="chartarena-test-")
# SQLite by default; set CA_TEST_DATABASE_URL to run the suite against an empty PostgreSQL database.
os.environ["CA_DATABASE_URL"] = os.environ.get("CA_TEST_DATABASE_URL") or f"sqlite:///{_tmp}/test.db"
os.environ["CA_DATA_DIR"] = _tmp
os.environ["CA_AUTO_SEED_DEMO"] = "false"
os.environ["CA_RATE_LIMIT_ENABLED"] = "false"
os.environ["CA_JWT_SECRET"] = "test-secret-with-enough-length-for-hs256"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.data.synthetic import DEMO_SPECS  # noqa: E402
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import create_app  # noqa: E402
from app.services.seed import bootstrap, seed_demo_data  # noqa: E402


@pytest.fixture(scope="session")
def app():
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        bootstrap(db)
        # One index (no volume) and one stock (with volume), ~3 months of sessions.
        seed_demo_data(db, date(2024, 1, 1), date(2024, 3, 31), [DEMO_SPECS[0], DEMO_SPECS[3]])
    return create_app(run_bootstrap=False)


@pytest.fixture(scope="session")
def client(app):
    return TestClient(app)


_counter = {"n": 0}


def signup(client: TestClient, name: str | None = None) -> dict:
    _counter["n"] += 1
    name = name or f"player{_counter['n']}"
    r = client.post("/api/auth/signup", json={"email": f"{name}@example.com", "username": name, "password": "password123"})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture
def user_headers(client):
    return signup(client)


@pytest.fixture
def admin_headers(client):
    r = client.post("/api/auth/login", json={"email": "admin@example.com", "password": "admin12345"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}
