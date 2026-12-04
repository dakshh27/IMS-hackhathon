"""Shared pytest fixtures for InterviewFlow API, concurrency, and service tests."""

import os
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

TEST_DB_PATH = BACKEND_DIR / "test_interviewflow.db"
os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB_PATH}"
os.environ["EMAIL_DRY_RUN"] = "true"
os.environ["ENABLE_SCHEDULER"] = "false"
os.environ["AUTO_SEED_SAMPLE_DATA"] = "false"

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings

get_settings.cache_clear()

from app.database import Base, SessionLocal, engine
from app.main import create_app
from app.seed import seed_database
from app.services.email_service import clear_captured_emails


@pytest.fixture(autouse=True)
def reset_db_and_emails():
    """Provide a clean, freshly seeded database for every test."""
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    clear_captured_emails()

    db = SessionLocal()
    try:
        seed_database(db, reset=False)
    finally:
        db.close()

    yield

    clear_captured_emails()


@pytest.fixture
def client():
    app = create_app()
    with TestClient(app) as c:
        yield c


@pytest.fixture
def db_session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def login_as(client: TestClient, email: str, password: str) -> dict[str, str]:
    res = client.post("/api/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    token = res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}
