"""Test setup: an isolated SQLite database in a temp folder, configured before the app
is imported."""

import os
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="fin06-tests-"))
os.environ["FIN06_DATABASE_URL"] = f"sqlite:///{(_TMP / 'test.db').as_posix()}"
os.environ["FIN06_PSEUDONYM_SECRET"] = "test-secret"
os.environ["FIN06_AUTO_GENERATE_ON_STARTUP"] = "true"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.database.connection import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402

TEST_SECRET = "test-secret"


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as test_client:  # startup generates the default dataset
        yield test_client
    # Let a detection batch started by the last test finish before the interpreter exits.
    from app.services.detection_service import _executor

    _executor.shutdown(wait=True)


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def wait_for_detection(client, timeout: float = 240.0) -> dict:
    """Poll /api/detection/status until the latest batch for the active simulation ends."""
    import time

    deadline = time.monotonic() + timeout
    while True:
        body = client.get("/api/detection/status").json()
        if body["status"] in ("completed", "failed"):
            return body
        if time.monotonic() > deadline:
            raise TimeoutError(f"detection still {body['status']} after {timeout}s")
        time.sleep(0.5)
