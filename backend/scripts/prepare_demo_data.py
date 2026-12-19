"""Prepare the public demo database ahead of time.

Generates the default synthetic dataset, runs detection for every visibility scope and
opens the review cases, exactly as the first start of the API would. The container image
runs this while it is built, so a free server that sleeps and restarts often is ready as
soon as it wakes instead of re-running detection on a small CPU.

Usage, from the backend folder:

    python -m scripts.prepare_demo_data

It writes to FIN06_DATABASE_URL like the API does. If FIN06_PSEUDONYM_SECRET is not set,
a random secret is used for this run only: pseudonyms are stored with the data, and the
secret itself is not saved anywhere.
"""

import os
import secrets
import sys
import time

os.environ.setdefault("FIN06_PSEUDONYM_SECRET", secrets.token_urlsafe(48))
os.environ["FIN06_AUTO_GENERATE_ON_STARTUP"] = "true"
os.environ["FIN06_DETECTION_AUTO_RUN"] = "true"

from fastapi.testclient import TestClient  # noqa: E402

from app.database.connection import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.services.detection_service import _executor  # noqa: E402

TIMEOUT_SECONDS = 1800


def main() -> None:
    started = time.monotonic()
    with TestClient(app) as client:  # startup generates the dataset and queues detection
        while True:
            status = client.get("/api/detection/status").json()
            if status["status"] == "completed":
                break
            if status["status"] == "failed":
                sys.exit(f"Detection failed: {status.get('error_message')}")
            if time.monotonic() - started > TIMEOUT_SECONDS:
                sys.exit(f"Detection still {status['status']} after {TIMEOUT_SECONDS} s")
            time.sleep(2)
        simulation = client.get("/api/simulation/current").json()
        cases = client.get("/api/reviews/summary").json()
    _executor.shutdown(wait=True)
    engine.dispose()  # close connections so SQLite folds its write-ahead log into the file
    print(
        f"Demo data ready in {time.monotonic() - started:.0f} s: seed {simulation['seed']}, "
        f"{simulation['account_count']:,} accounts, {simulation['transaction_count']:,} transactions, "
        f"{cases.get('total_cases', 'n/a')} review cases"
    )


if __name__ == "__main__":
    main()
