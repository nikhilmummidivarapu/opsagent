"""Shared test setup.

Every test runs against a throwaway data folder. The user's data/opsagent.db
is never opened, and the planner is pinned to the offline heuristic mode.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

# Set this before app.config is imported, so DB_PATH and EVAL_DB_PATH point
# at the temp folder.
_TEMP_DIR = tempfile.mkdtemp(prefix="opsagent-tests-")
os.environ["OPSAGENT_DATA_DIR"] = _TEMP_DIR
os.environ["OPSAGENT_LLM_MODE"] = "heuristic"
os.environ.pop("OPENAI_API_KEY", None)
os.environ.pop("OPENAI_BASE_URL", None)

import pytest  # noqa: E402

from app import db, seed  # noqa: E402


def pytest_sessionfinish(session, exitstatus):
    """Remove the throwaway data folder when the run ends."""
    shutil.rmtree(_TEMP_DIR, ignore_errors=True)


@pytest.fixture()
def isolated_db(tmp_path):
    """A fresh seeded database for one test."""
    path = tmp_path / "opsagent-test.db"
    seed.seed(path)
    with db.database(path):
        yield path


@pytest.fixture(scope="module")
def client():
    """A FastAPI test client. The lifespan seeds the temp data folder."""
    from fastapi.testclient import TestClient

    from app.api import app

    with TestClient(app) as test_client:
        yield test_client
