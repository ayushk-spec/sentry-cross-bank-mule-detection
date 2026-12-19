"""Shared helpers for the Phase 5 review and audit tests."""

import time

from tests.conftest import wait_for_detection

_used: set[str] = set()


def reviews_ready(client, timeout: float = 60.0) -> dict:
    """Detection finished and its review cases are open (they are opened right after the batch commits)."""
    status = wait_for_detection(client)
    assert status["status"] == "completed", status
    deadline = time.monotonic() + timeout
    while True:
        summary = client.get("/api/reviews/summary").json()
        if summary.get("batch_id") == status["results_batch_id"] and summary["total_cases"] > 0:
            return summary
        if time.monotonic() > deadline:
            raise TimeoutError(f"no review cases for batch {status['results_batch_id']}: {summary}")
        time.sleep(0.25)


def take_case(client, status: str = "PENDING", visibility_mode: str | None = "shared") -> dict:
    """A case from the current batch that no other test has used yet."""
    reviews_ready(client)
    params = {"status": status, "page_size": 200}
    if visibility_mode:
        params["visibility_mode"] = visibility_mode
    for query in (params, {k: v for k, v in params.items() if k != "visibility_mode"}):
        for item in client.get("/api/reviews/cases", params=query).json()["items"]:
            if item["case_id"] not in _used:
                _used.add(item["case_id"])
                return item
    raise AssertionError(f"no unused {status} case left")


def act(client, case: dict | str, action: str, body: dict, key: str | None = None, version: int | None = None):
    case_id = case if isinstance(case, str) else case["case_id"]
    if version is None and not isinstance(case, str) and action != "notes":
        version = case["version"]
    payload = dict(body)
    if version is not None and action != "notes":
        payload["expected_version"] = version
    headers = {"Idempotency-Key": key} if key else {}
    return client.post(f"/api/reviews/cases/{case_id}/{action}", json=payload, headers=headers)


DISMISS = {"reason": "LEGITIMATE_MERCHANT", "notes": "Regular customer payments explain the volume."}
ESCALATE = {"reason": "SUSPICIOUS_NETWORK", "priority": "HIGH",
            "notes": "Additional network relationships were identified through the shared view."}
REOPEN = {"reason": "NEW_EVIDENCE", "notes": "New linked transfers need another look."}
