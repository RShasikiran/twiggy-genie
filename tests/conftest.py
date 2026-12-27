"""Pytest fixtures providing an isolated SQLite database seeded with the real Twiggy dataset."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# Configure isolated test DB BEFORE importing app modules
_TMP_DIR = tempfile.mkdtemp(prefix="twiggy_test_")
_TEST_DB_PATH = Path(_TMP_DIR) / "test_twiggy.db"
os.environ["DATABASE_URL"] = f"sqlite:///{_TEST_DB_PATH.as_posix()}"
os.environ["ENABLE_ORDER_SIMULATOR"] = "false"
os.environ["SEED_DEMO_USERS"] = "false"
os.environ["LLM_PROVIDER"] = "deterministic"
os.environ["ORDER_STAGE_SECONDS"] = "10"

from app.core.config import get_settings  # noqa: E402

get_settings.cache_clear()

from app.db.session import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from scripts.init_db import create_tables, seed_catalogue  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _init_test_db():
    create_tables()
    db = SessionLocal()
    try:
        seed_catalogue(db)
    finally:
        db.close()


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def register_user(
    client: TestClient,
    *,
    email: str,
    name: str = "Test User",
    password: str = "StrongPass123!",
    diet: str = "veg",
    allergens: list[str] | None = None,
    default_budget: float = 500.0,
    default_city: str = "Bengaluru",
) -> tuple[dict, dict[str, str]]:
    resp = client.post(
        "/api/auth/register",
        json={
            "email": email,
            "name": name,
            "password": password,
            "diet": diet,
            "allergens": allergens or [],
            "default_budget": default_budget,
            "default_city": default_city,
        },
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    headers = {"Authorization": f"Bearer {data['access_token']}"}
    return data, headers
