"""Phase 5 audit log and CSV export. Runs after test_reviews.py, which regenerates the
simulation at its end, so these tests also cover cross-simulation history."""

import csv
import io
import re
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.database.models import AuditEvent
from app.services.export_service import safe_cell
from tests.conftest import TEST_SECRET
from tests.review_helpers import DISMISS, ESCALATE, REOPEN, act, reviews_ready, take_case
from tests.test_api import FORBIDDEN_KEYS, _keys


@pytest.fixture(scope="module")
def ready(client):
    return reviews_ready(client)


@pytest.fixture(scope="module")
def worked_case(ready, client):
    """One case taken through dismiss, reopen and escalate, with a note."""
    case = take_case(client)
    first = act(client, case, "dismiss", DISMISS).json()
    act(client, case["case_id"], "reopen", REOPEN, version=2)
    act(client, case["case_id"], "dismiss", {"reason": "DUPLICATE_ALERT"}, version=3)
    act(client, case["case_id"], "reopen", REOPEN, version=4)
    act(client, case["case_id"], "escalate", ESCALATE, version=5)
    client.post(f"/api/reviews/cases/{case['case_id']}/notes", json={"content": "Linked accounts listed in the case file."})
    return {**case, "first_event_id": first["audit_event_id"]}


def _csv(response) -> list[dict]:
    raw = response.content
    assert raw.startswith(b"\xef\xbb\xbf")  # UTF-8 BOM so Excel detects the encoding
    return list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline="")))


# ----------------------------------------------------------------------------- events
def test_event_has_full_snapshot(worked_case, client, db):
    event = client.get(f"/api/audit/{worked_case['first_event_id']}").json()
    assert event["action_type"] == "CASE_DISMISSED" and event["case_id"] == worked_case["case_id"]
    assert (event["previous_status"], event["updated_status"]) == ("PENDING", "DISMISSED")
    assert event["analyst_id"] == "ANALYST-001" and event["analyst_role"] == "Fraud Investigator"
    for key in ("simulation_id", "batch_id", "detection_run_id", "account_id", "bank_id", "visibility_mode",
                "risk_level", "decision_id", "created_at"):
        assert event[key], key
    assert event["risk_score"] == worked_case["initial_risk_score"]
    assert event["behaviour_score"] == worked_case["behaviour_score"] and event["graph_score"] == worked_case["graph_score"]
    assert event["reason_code"] == "LEGITIMATE_MERCHANT" and event["notes"] == DISMISS["notes"]
    assert event["reason_codes"] == worked_case["reason_codes"]
    stamp = datetime.fromisoformat(event["created_at"].replace("Z", "+00:00"))
    assert stamp.tzinfo is not None and abs(datetime.now(UTC) - stamp) < timedelta(minutes=10)
    assert db.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.event_id == event["event_id"])) == 1


def test_list_order_pagination_and_static_routes(worked_case, client):
    newest = client.get("/api/audit", params={"page_size": 5}).json()
    seq = [e["sequence"] for e in newest["items"]]
    assert seq == sorted(seq, reverse=True) and newest["total"] >= 5
    oldest = client.get("/api/audit", params={"page_size": 5, "order": "oldest"}).json()
    assert [e["sequence"] for e in oldest["items"]] == sorted(e["sequence"] for e in oldest["items"])
    page2 = client.get("/api/audit", params={"page_size": 5, "page": 2}).json()
    assert not {e["event_id"] for e in newest["items"]} & {e["event_id"] for e in page2["items"]}
    # Static paths are not captured by /{event_id}.
    assert "events_by_type" in client.get("/api/audit/summary").json()
    assert client.get("/api/audit/export").headers["content-type"].startswith("text/csv")
    missing = client.get("/api/audit/EVT-DOES-NOT-EXIST")
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "audit_event_not_found"
    assert client.get("/api/audit/cases/CASE-999999").json()["error"]["code"] == "case_not_found"


def test_case_and_account_history(worked_case, client):
    history = client.get(f"/api/audit/cases/{worked_case['case_id']}").json()
    assert [e["action_type"] for e in history] == [
        "CASE_CREATED", "CASE_DISMISSED", "CASE_REOPENED", "CASE_DISMISSED", "CASE_REOPENED", "CASE_ESCALATED", "NOTE_ADDED"]
    assert history[0]["analyst_id"] == "SYSTEM"
    account = client.get(f"/api/audit/accounts/{worked_case['account_id']}").json()
    assert {e["event_id"] for e in history} <= {e["event_id"] for e in account}
    assert all(e["account_id"] == worked_case["account_id"] for e in account)


def test_filters(worked_case, client):
    def items(**params):
        return client.get("/api/audit", params={"page_size": 500, **params}).json()["items"]

    assert {e["action_type"] for e in items(event_type="CASE_REOPENED")} == {"CASE_REOPENED"}
    assert {e["case_id"] for e in items(case_id=worked_case["case_id"])} == {worked_case["case_id"]}
    assert {e["analyst_id"] for e in items(analyst_id="SYSTEM")} == {"SYSTEM"}
    assert {e["bank_id"] for e in items(bank_id=worked_case["bank_id"])} == {worked_case["bank_id"]}
    assert {e["updated_status"] for e in items(updated_status="ESCALATED")} == {"ESCALATED"}
    assert {e["previous_status"] for e in items(previous_status="DISMISSED")} == {"DISMISSED"}
    assert {e["priority"] for e in items(priority="HIGH")} == {"HIGH"}
    assert {e["visibility_mode"] for e in items(visibility_mode="shared")} == {"shared"}
    assert items(start="2999-01-01T00:00:00Z") == []
    assert len(items(end="2999-01-01T00:00:00Z", case_id=worked_case["case_id"])) == 7
    bad = client.get("/api/audit", params={"start": "2030-01-02T00:00:00Z", "end": "2030-01-01T00:00:00Z"})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "invalid_date_range"
    assert client.get("/api/audit", params={"event_type": "CASE_DELETED"}).status_code == 422
    assert client.get("/api/audit", params={"page_size": 501}).status_code == 422


def test_summary_counts_events_and_cases_separately(worked_case, client):
    s = client.get("/api/audit/summary").json()
    assert s["total_dismissals"] >= s["cases_ever_dismissed"] + 1  # the worked case was dismissed twice
    assert s["total_reopenings"] >= 2 and s["cases_ever_reopened"] >= 1
    assert s["total_events"] == sum(s["events_by_type"].values())
    assert s["recent_activity"][0]["sequence"] >= s["recent_activity"][-1]["sequence"]
    events = client.get("/api/audit", params={"page_size": 1}).json()["total"]
    assert s["total_events"] == events


def test_history_spans_simulations(worked_case, client):
    active = client.get("/api/audit/summary").json()
    everything = client.get("/api/audit/summary", params={"all_simulations": True}).json()
    assert everything["simulation_id"] is None
    assert everything["total_events"] > active["total_events"]  # test_reviews' simulation is still there
    sims = {e["simulation_id"] for e in client.get("/api/audit", params={"all_simulations": True, "page_size": 500}).json()["items"]}
    assert len(sims) >= 2


def test_audit_responses_hide_ground_truth(worked_case, client):
    for url in ("/api/audit", "/api/audit/summary", f"/api/audit/cases/{worked_case['case_id']}",
                f"/api/reviews/cases/{worked_case['case_id']}", "/api/reviews/cases", "/api/reviews/summary",
                f"/api/reviews/accounts/{worked_case['account_id']}", "/api/reviews/reasons"):
        assert not (set(_keys(client.get(url).json())) & FORBIDDEN_KEYS), url


# -------------------------------------------------------------------------------- CSV
def test_csv_export(worked_case, client, db):
    expected = client.get("/api/audit", params={"page_size": 1}).json()["total"]
    response = client.get("/api/audit/export")
    assert response.status_code == 200
    today = datetime.now(UTC).date().isoformat()
    assert response.headers["content-disposition"] == f'attachment; filename="SENTRY_Audit_Log_{today}.csv"'
    rows = _csv(response)
    assert len(rows) == expected == int(response.headers["x-export-rows"])
    assert list(rows[0])[:4] == ["Event ID", "Timestamp (UTC)", "Action", "Case ID"]
    assert {"Risk Score", "Behaviour Score", "Graph Score", "Notes", "Analyst"} <= set(rows[0])
    assert all(r["Timestamp (UTC)"].endswith("Z") for r in rows)
    # The export itself is audited, after the rows were collected.
    latest = client.get("/api/audit", params={"page_size": 1}).json()["items"][0]
    assert latest["action_type"] == "REPORT_EXPORTED" and latest["metadata"]["rows"] == expected
    assert latest["metadata"]["filename"] == f"SENTRY_Audit_Log_{today}.csv"


def test_csv_filters_case_and_decisions(worked_case, client):
    one = client.get("/api/audit/export", params={"case_id": worked_case["case_id"]})
    assert f"SENTRY_Case_{worked_case['case_id']}_History_" in one.headers["content-disposition"]
    assert [r["Action"] for r in _csv(one)][:2] == ["CASE_CREATED", "CASE_DISMISSED"]
    decisions = client.get("/api/audit/export", params={"dataset": "decisions", "case_id": worked_case["case_id"]})
    rows = _csv(decisions)
    assert [r["Decision"] for r in rows] == ["DISMISS", "REOPEN", "DISMISS", "REOPEN", "ESCALATE"]
    assert rows[0]["Analyst"] == "Analyst 01"
    allrows = client.get("/api/audit/export", params={"dataset": "decisions"})
    assert "SENTRY_Review_Decisions_" in allrows.headers["content-disposition"]
    empty = client.get("/api/audit/export", params={"start": "2999-01-01T00:00:00Z"})
    assert _csv(empty) == [] and empty.content.decode("utf-8-sig").startswith("Event ID,")


def test_csv_formula_injection_and_special_characters(ready, client):
    case = take_case(client)
    payloads = ['=HYPERLINK("http://example.invalid","x")', "+1+2", "-3+4", "@SUM(1,2)",
                'Commas, "quotes" and\nnew lines', "Unicode ₹ café 日本"]
    for text in payloads:
        assert client.post(f"/api/reviews/cases/{case['case_id']}/notes", json={"content": text}).status_code == 201
    rows = _csv(client.get("/api/audit/export", params={"case_id": case["case_id"], "event_type": "NOTE_ADDED"}))
    notes = [r["Notes"] for r in rows]
    assert notes[:4] == ["'" + p for p in payloads[:4]]
    assert notes[4:] == payloads[4:]


@pytest.mark.parametrize("value, expected", [
    ("=1+1", "'=1+1"), ("+1", "'+1"), ("-1", "'-1"), ("@x", "'@x"), ("\tcmd", "'\tcmd"), ("\rcmd", "'\rcmd"),
    ("plain", "plain"), (None, ""), (12.5, "12.5"), (-3, "-3"), (True, "true"), (["A", "=B"], "A;=B"),
])
def test_safe_cell(value, expected):
    assert safe_cell(value) == expected


def test_csv_excludes_ground_truth_and_secrets(worked_case, client):
    for params in ({}, {"dataset": "decisions"}, {"all_simulations": True}):
        content = client.get("/api/audit/export", params=params).content.decode("utf-8-sig")
        header = content.splitlines()[0].lower()
        for forbidden in FORBIDDEN_KEYS | {"ground", "truth", "ring_id", "secret", "password", "database"}:
            assert forbidden.replace("_", " ") not in header and forbidden not in header
        assert TEST_SECRET not in content and "sqlite:" not in content
        assert not re.search(r"[A-Za-z]:\\|/tmp/|fin06-tests-", content)
