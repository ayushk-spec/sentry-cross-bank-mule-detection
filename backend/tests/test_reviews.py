"""Phase 5 human review: case opening, transitions, validation, idempotency, concurrency,
data integrity and history across simulation regeneration.
Runs after test_generator.py and before test_simulation_lifecycle.py (alphabetical order)."""

import hashlib

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from app.database.models import (
    AccountRiskScore,
    AuditEvent,
    GroundTruth,
    InvestigationNote,
    ReviewCase,
    ReviewDecision,
)
from app.main import app
from app.services import audit_service, review_service
from app.services.review_service import create_cases_for_batch
from app.core.config import get_settings
from app.core.identity import configured_analyst
from app.schemas.review import DismissRequest
from tests.conftest import wait_for_detection
from tests.review_helpers import DISMISS, ESCALATE, REOPEN, act, reviews_ready, take_case


@pytest.fixture(scope="module")
def ready(client):
    """A fresh default-size simulation: earlier test files switch to small datasets, and
    these tests need enough flagged accounts to use a new case each."""
    wait_for_detection(client)
    response = client.post("/api/simulation/generate", json={})
    assert response.status_code == 200, response.text
    summary = reviews_ready(client)
    assert summary["simulation_id"] == response.json()["simulation_id"]
    return summary


def _events(db, case_id):
    db.expire_all()
    return db.scalars(select(AuditEvent).where(AuditEvent.case_id == case_id).order_by(AuditEvent.sequence)).all()


# ------------------------------------------------------------------------ case opening
def test_cases_opened_for_every_flagged_account(ready, client, db):
    threshold = get_settings().detection_threshold
    batch_id = ready["batch_id"]
    cases = db.scalars(select(ReviewCase).where(ReviewCase.batch_id == batch_id)).all()
    runs = {c.detection_run_id for c in cases}
    flagged = db.scalar(select(func.count()).select_from(AccountRiskScore).where(
        AccountRiskScore.run_id.in_(select(ReviewCase.detection_run_id).where(ReviewCase.batch_id == batch_id).distinct()),
        AccountRiskScore.combined_score >= threshold))
    assert len(cases) == flagged == ready["total_cases"]
    assert {c.visibility_mode for c in cases} <= {"shared", "single_bank"} and len(runs) >= 1
    for c in cases:
        assert c.status in {"PENDING", "UNDER_REVIEW", "DISMISSED", "ESCALATED", "REOPENED"}
        assert c.case_id == f"CASE-{c.id:06d}"
        score = db.get(AccountRiskScore, (c.detection_run_id, c.account_id))
        assert c.initial_risk_score == score.combined_score >= c.flag_threshold
        assert c.behaviour_score == score.behaviour_score and c.graph_score == score.graph_score
    created = db.scalar(select(func.count()).select_from(AuditEvent).where(
        AuditEvent.action_type == "CASE_CREATED", AuditEvent.batch_id == batch_id))
    assert created == len(cases)


def test_case_creation_is_idempotent(ready, db):
    before = db.scalar(select(func.count()).select_from(ReviewCase))
    events = db.scalar(select(func.count()).select_from(AuditEvent))
    assert create_cases_for_batch(db, ready["batch_id"]) == 0
    assert create_cases_for_batch(db, ready["batch_id"]) == 0
    assert db.scalar(select(func.count()).select_from(ReviewCase)) == before
    assert db.scalar(select(func.count()).select_from(AuditEvent)) == events


def test_get_requests_never_open_cases(ready, client, db):
    before = db.scalar(select(func.count()).select_from(ReviewCase))
    unflagged = client.get("/api/detection/accounts", params={"sort": "combined_asc", "page_size": 1}).json()["items"][0]
    body = client.get(f"/api/reviews/accounts/{unflagged['account_id']}").json()
    assert body["case"] is None and body["flagged"] is False and "below the flag threshold" in body["message"]
    case = take_case(client)
    assert client.get(f"/api/reviews/accounts/{case['account_id']}").json()["case"]["case_id"] == case["case_id"]
    client.get(f"/api/reviews/cases/{case['case_id']}")
    client.get(f"/api/detection/accounts/{case['account_id']}")
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(ReviewCase)) == before
    assert db.scalar(select(ReviewCase.status).where(ReviewCase.case_id == case["case_id"])) == "PENDING"


def test_pending_queue_and_case_detail(ready, client):
    page = client.get("/api/reviews/cases", params={"status": "PENDING", "page_size": 5}).json()
    assert page["run_scope"] == "current" and page["batch_id"] == ready["batch_id"]
    scores = [i["initial_risk_score"] for i in page["items"]]
    assert scores == sorted(scores, reverse=True) and all(i["status"] == "PENDING" for i in page["items"])
    detail = client.get(f"/api/reviews/cases/{page['items'][0]['case_id']}").json()
    assert detail["available_actions"] == ["start", "dismiss", "escalate", "add_note"]
    assert detail["version"] == 1 and detail["decisions"] == [] and detail["notes"] == []
    assert detail["history"][0]["action_type"] == "CASE_CREATED"
    assert detail["evidence"]["reason_codes"] == detail["reason_codes"]
    assert detail["account"]["available"] and detail["account"]["bank_name"]


# ------------------------------------------------------------------------- workflow
def test_start_dismiss_reopen_escalate(ready, client, db):
    case = take_case(client)
    started = act(client, case, "start", {})
    assert started.status_code == 200, started.text
    body = started.json()
    assert body["case"]["status"] == "UNDER_REVIEW" and body["case"]["version"] == 2
    assert body["case"]["assigned_analyst"]["analyst_id"] == "ANALYST-001"
    assert body["decision"]["previous_status"] == "PENDING" and not body["replayed"]

    dismissed = act(client, case, "dismiss", DISMISS, version=2).json()
    assert dismissed["case"]["status"] == "DISMISSED" and dismissed["case"]["reviewed_at"]
    assert dismissed["decision"]["reason_label"] == "Legitimate merchant activity"
    assert dismissed["case"]["available_actions"] == ["reopen", "add_note"]

    reopened = act(client, case, "reopen", REOPEN, version=3).json()
    assert reopened["case"]["status"] == "REOPENED" and reopened["decision"]["previous_status"] == "DISMISSED"

    escalated = act(client, case, "escalate", ESCALATE, version=4).json()
    assert escalated["case"]["status"] == "ESCALATED" and escalated["case"]["priority"] == "HIGH"
    changed = act(client, case, "priority", {"priority": "CRITICAL", "notes": "Linked to a second suspicious cluster."}, version=5).json()
    assert changed["case"]["priority"] == "CRITICAL" and changed["decision"]["decision_type"] == "PRIORITY_CHANGE"

    detail = client.get(f"/api/reviews/cases/{case['case_id']}").json()
    assert [d["decision_type"] for d in detail["decisions"]] == ["START_REVIEW", "DISMISS", "REOPEN", "ESCALATE", "PRIORITY_CHANGE"]
    assert [e["action_type"] for e in detail["history"]] == [
        "CASE_CREATED", "REVIEW_STARTED", "CASE_DISMISSED", "CASE_REOPENED", "CASE_ESCALATED", "PRIORITY_CHANGED"]
    # Every event has the matching statuses, the analyst and an unchanged score snapshot.
    pairs = [(e["previous_status"], e["updated_status"]) for e in detail["history"][1:]]
    assert pairs == [("PENDING", "UNDER_REVIEW"), ("UNDER_REVIEW", "DISMISSED"), ("DISMISSED", "REOPENED"),
                     ("REOPENED", "ESCALATED"), ("ESCALATED", "ESCALATED")]
    assert {e["analyst_id"] for e in detail["history"][1:]} == {"ANALYST-001"}
    assert {e["analyst_name"] for e in detail["history"][1:]} == {"Analyst 01"}
    assert {e["risk_score"] for e in detail["history"]} == {case["initial_risk_score"]}
    assert all(e["created_at"].endswith("Z") for e in detail["history"])


def test_direct_dismiss_and_escalate_from_pending(ready, client):
    other = take_case(client)
    r = act(client, other, "dismiss", {"reason": "OTHER", "notes": "Known test account in the simulation."})
    assert r.status_code == 200 and r.json()["case"]["status"] == "DISMISSED"
    single = take_case(client, visibility_mode="single_bank")
    r = act(client, single, "escalate", {**ESCALATE, "priority": "CRITICAL"})
    assert r.status_code == 200 and r.json()["case"]["priority"] == "CRITICAL"
    assert r.json()["case"]["visibility_mode"] == "single_bank"


@pytest.mark.parametrize("action, body", [
    ("reopen", REOPEN),  # PENDING -> REOPENED is not allowed
    ("priority", {"priority": "LOW", "notes": "Priority on a pending case."}),
])
def test_invalid_transitions_rejected(ready, client, db, action, body):
    case = take_case(client)
    before = len(_events(db, case["case_id"]))
    r = act(client, case, action, body)
    assert r.status_code == 409 and r.json()["error"]["code"] == "invalid_transition"
    assert len(_events(db, case["case_id"])) == before  # a failed action writes no audit event
    assert client.get(f"/api/reviews/cases/{case['case_id']}").json()["version"] == 1


def test_under_review_cannot_be_started_again_or_reopened(ready, client):
    case = take_case(client)
    assert act(client, case, "start", {}).status_code == 200
    for action, body in (("start", {}), ("reopen", REOPEN)):
        r = act(client, case, action, body, version=2)
        assert r.status_code == 409 and r.json()["error"]["code"] == "invalid_transition"
        assert r.json()["error"]["details"]["allowed_statuses"] == ["DISMISSED", "ESCALATED"]


@pytest.mark.parametrize("action, body, field", [
    ("dismiss", {"reason": "NOT_A_REASON"}, "reason"),
    ("dismiss", {"reason": "OTHER"}, None),  # OTHER needs notes
    ("dismiss", {"reason": "OTHER", "notes": "   "}, None),
    ("escalate", {"reason": "SUSPICIOUS_NETWORK", "priority": "URGENT", "notes": "Valid notes here."}, "priority"),
    ("escalate", {"reason": "SUSPICIOUS_NETWORK", "priority": "HIGH", "notes": "short"}, "notes"),
    ("escalate", {"reason": "SUSPICIOUS_NETWORK", "priority": "HIGH"}, "notes"),
    ("reopen", {"reason": "NEW_EVIDENCE"}, "notes"),
    ("dismiss", {"reason": "DUPLICATE_ALERT", "analyst_id": "ANALYST-999"}, "analyst_id"),  # no impersonation
    ("dismiss", {"reason": "DUPLICATE_ALERT", "risk_score": 1}, "risk_score"),  # scores come from the server
])
def test_validation_errors(ready, client, action, body, field):
    page = client.get("/api/reviews/cases", params={"status": "PENDING", "page_size": 1}).json()
    r = act(client, page["items"][0], action, body)
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "validation_error"
    if field:
        assert any(field in str(d["loc"]) for d in r.json()["error"]["details"])


def test_missing_version_and_unknown_case(ready, client):
    case = client.get("/api/reviews/cases", params={"page_size": 1}).json()["items"][0]
    assert client.post(f"/api/reviews/cases/{case['case_id']}/start", json={}).status_code == 422
    r = client.post("/api/reviews/cases/CASE-999999/start", json={"expected_version": 1})
    assert r.status_code == 404 and r.json()["error"]["code"] == "case_not_found"
    assert client.get("/api/reviews/cases/CASE-999999").status_code == 404
    assert client.get("/api/reviews/accounts/AC_DOES_NOT_EXIST").status_code == 404


# -------------------------------------------------------------- idempotency and versions
def test_idempotent_retry_returns_original_decision(ready, client, db):
    case = take_case(client)
    first = act(client, case, "dismiss", DISMISS, key="retry-key-0001")
    second = act(client, case, "dismiss", DISMISS, key="retry-key-0001")
    assert first.status_code == second.status_code == 200
    assert second.json()["replayed"] is True
    assert second.json()["decision"]["decision_id"] == first.json()["decision"]["decision_id"]
    assert second.json()["audit_event_id"] == first.json()["audit_event_id"]
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(ReviewDecision).where(ReviewDecision.case_id == case["case_id"])) == 1
    reused = act(client, case, "dismiss", {**DISMISS, "reason": "DUPLICATE_ALERT"}, key="retry-key-0001")
    assert reused.status_code == 409 and reused.json()["error"]["code"] == "idempotency_key_reused"
    # Without a key, a repeated submission is stopped by the version check.
    again = act(client, case, "dismiss", DISMISS)
    assert again.status_code == 409 and again.json()["error"]["code"] == "stale_version"


def test_stale_version_cannot_overwrite(ready, client):
    case = take_case(client)
    assert act(client, case, "escalate", ESCALATE).status_code == 200  # analyst A, version 1 -> 2
    late = act(client, case, "dismiss", DISMISS)  # analyst B still holds version 1
    assert late.status_code == 409
    err = late.json()["error"]
    assert err["code"] == "stale_version" and err["details"]["current_version"] == 2
    assert client.get(f"/api/reviews/cases/{case['case_id']}").json()["status"] == "ESCALATED"


def test_conditional_update_blocks_concurrent_writer(ready, client, db, monkeypatch):
    """A writer that read version 1 loses if another commit lands between its read and update."""
    case = take_case(client)
    real_load = review_service.load_case
    raced = []

    def load_then_race(session, case_id):
        loaded = real_load(session, case_id)
        if not raced:  # another request commits between this read and the update
            raced.append(True)
            assert act(client, case, "start", {}).status_code == 200
        return loaded

    monkeypatch.setattr(review_service, "load_case", load_then_race)
    with pytest.raises(Exception) as exc:
        review_service.perform_action(db, case["case_id"], "dismiss", DismissRequest(reason="DUPLICATE_ALERT", expected_version=1),
                                      configured_analyst(), None)
    monkeypatch.undo()
    assert getattr(exc.value, "code", None) in ("stale_version", "concurrent_update")
    detail = client.get(f"/api/reviews/cases/{case['case_id']}").json()
    assert detail["status"] == "UNDER_REVIEW" and [d["decision_type"] for d in detail["decisions"]] == ["START_REVIEW"]


def test_audit_failure_rolls_back_review_change(ready, client, db, monkeypatch):
    case = take_case(client)

    def broken(*args, **kwargs):
        raise RuntimeError("audit store unavailable")

    monkeypatch.setattr(audit_service, "record", broken)
    with pytest.raises(RuntimeError):
        review_service.perform_action(db, case["case_id"], "dismiss", DismissRequest(reason="DUPLICATE_ALERT", expected_version=1),
                                      configured_analyst(), "rollback-key-01")
    monkeypatch.undo()
    db.expire_all()
    stored = db.scalar(select(ReviewCase).where(ReviewCase.case_id == case["case_id"]))
    assert stored.status == "PENDING" and stored.version == 1
    assert db.scalar(select(func.count()).select_from(ReviewDecision).where(ReviewDecision.case_id == case["case_id"])) == 0
    assert [e.action_type for e in _events(db, case["case_id"])] == ["CASE_CREATED"]


# ------------------------------------------------------------------------------- notes
def test_notes_are_appended_with_corrections(ready, client, db):
    case = take_case(client)
    first = client.post(f"/api/reviews/cases/{case['case_id']}/notes", json={"content": "Counterparties overlap with CL-002."})
    assert first.status_code == 201, first.text
    note_id = first.json()["note"]["note_id"]
    fix = client.post(f"/api/reviews/cases/{case['case_id']}/notes",
                      json={"content": "Correction: the overlap is with CL-003.", "referenced_note_id": note_id})
    assert fix.status_code == 201 and fix.json()["note"]["referenced_note_id"] == note_id
    notes = client.get(f"/api/reviews/cases/{case['case_id']}/notes").json()
    assert [n["content"] for n in notes] == ["Counterparties overlap with CL-002.", "Correction: the overlap is with CL-003."]
    assert notes[0]["analyst"]["analyst_id"] == "ANALYST-001"
    assert [e.action_type for e in _events(db, case["case_id"])][-2:] == ["NOTE_ADDED", "NOTE_ADDED"]
    # Notes do not change the case version or status.
    assert client.get(f"/api/reviews/cases/{case['case_id']}").json()["version"] == 1


def test_note_validation_and_idempotency(ready, client, db):
    case = take_case(client)
    url = f"/api/reviews/cases/{case['case_id']}/notes"
    assert client.post(url, json={"content": "   "}).status_code == 422
    assert client.post(url, json={"content": "x" * 2001}).status_code == 422
    assert client.post(url, json={"content": "ok", "referenced_note_id": "NOTE-MISSING"}).status_code == 404
    assert client.post(url, json={"content": "Plain <b>text</b>\x07 only"}).json()["note"]["content"] == "Plain <b>text</b> only"
    a = client.post(url, json={"content": "Same note"}, headers={"Idempotency-Key": "note-key-0001"})
    b = client.post(url, json={"content": "Same note"}, headers={"Idempotency-Key": "note-key-0001"})
    assert a.json()["note"]["note_id"] == b.json()["note"]["note_id"] and b.json()["replayed"] is True
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(InvestigationNote).where(InvestigationNote.case_id == case["case_id"])) == 2


# ---------------------------------------------------------------- listing and filtering
def test_filters_sorting_pagination_and_summary(ready, client):
    all_cases = client.get("/api/reviews/cases", params={"page_size": 200}).json()
    p1 = client.get("/api/reviews/cases", params={"page_size": 5, "sort": "case_id"}).json()
    p2 = client.get("/api/reviews/cases", params={"page_size": 5, "page": 2, "sort": "case_id"}).json()
    assert p1["total"] == all_cases["total"] and p1["pages"] == -(-p1["total"] // 5)
    assert not {i["case_id"] for i in p1["items"]} & {i["case_id"] for i in p2["items"]}
    for key, value in (("status", "DISMISSED"), ("priority", "CRITICAL"), ("visibility_mode", "single_bank"),
                       ("bank_id", "BANK_A"), ("risk_level", "critical")):
        items = client.get("/api/reviews/cases", params={key: value, "page_size": 200}).json()["items"]
        assert items and all(item[key] == value for item in items), key
    assigned = client.get("/api/reviews/cases", params={"analyst_id": "ANALYST-001", "page_size": 200}).json()["items"]
    assert assigned and all(i["assigned_analyst"]["analyst_id"] == "ANALYST-001" for i in assigned)
    account = all_cases["items"][0]["account_id"]
    assert {i["account_id"] for i in client.get("/api/reviews/cases", params={"account_id": account}).json()["items"]} == {account}
    future = client.get("/api/reviews/cases", params={"created_from": "2999-01-01T00:00:00Z"}).json()
    assert future["total"] == 0
    bad = client.get("/api/reviews/cases", params={"created_from": "2030-01-02", "created_to": "2030-01-01"})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "invalid_date_range"
    assert client.get("/api/reviews/cases", params={"created_from": "not-a-date"}).status_code == 422
    assert client.get("/api/reviews/cases", params={"page": 0}).status_code == 422
    assert client.get("/api/reviews/cases", params={"page_size": 1000}).status_code == 422
    assert client.get("/api/reviews/cases", params={"status": "CLOSED"}).status_code == 422

    s = client.get("/api/reviews/summary").json()
    statuses = [i["status"] for i in all_cases["items"]]
    assert s["total_cases"] == len(statuses)
    for key, status in (("pending", "PENDING"), ("dismissed", "DISMISSED"), ("escalated", "ESCALATED"),
                        ("under_review", "UNDER_REVIEW"), ("reopened", "REOPENED")):
        assert s[key] == statuses.count(status)
    assert s["completion_percentage"] == round((s["dismissed"] + s["escalated"]) / s["total_cases"] * 100, 2)
    assert s["critical_escalations"] >= 1
    assert sum(s["by_visibility_mode"].values()) == s["total_cases"]
    banked = client.get("/api/reviews/summary", params={"bank_id": "BANK_A"}).json()
    assert banked["total_cases"] == len([i for i in all_cases["items"] if i["bank_id"] == "BANK_A"])


def test_reason_catalogue(client):
    body = client.get("/api/reviews/reasons").json()
    assert [r["code"] for r in body["dismissal"]][0] == "LEGITIMATE_MERCHANT" and len(body["dismissal"]) == 7
    assert len(body["escalation"]) == 7 and all(r["notes_required"] for r in body["escalation"])
    assert [p["code"] for p in body["priorities"]] == ["LOW", "MEDIUM", "HIGH", "CRITICAL"]
    assert body["transitions"]["DISMISSED"] == ["REOPENED"]
    assert body["analyst"] == {"analyst_id": "ANALYST-001", "display_name": "Analyst 01", "role": "Fraud Investigator",
                               "simulated_identity": True}


# ------------------------------------------------------------------- module integration
def test_investigation_heatmap_and_overview_carry_review_state(ready, client):
    dismissed = client.get("/api/reviews/cases", params={"status": "DISMISSED", "visibility_mode": "shared"}).json()["items"][0]
    detail = client.get(f"/api/detection/accounts/{dismissed['account_id']}").json()
    assert detail["review"]["case_id"] == dismissed["case_id"] and detail["review"]["status"] == "DISMISSED"
    assert detail["combined_score"] == dismissed["initial_risk_score"] and detail["flagged"] is True
    heat = {i["account_id"]: i for i in client.get("/api/detection/heatmap").json()["items"]}
    assert heat[dismissed["account_id"]]["review_status"] == "DISMISSED"
    assert heat[dismissed["account_id"]]["risk_level"] == dismissed["risk_level"]
    assert all(i["review_status"] is None for i in heat.values() if not i["flagged"])
    review = client.get("/api/overview").json()["review"]
    summary = client.get("/api/reviews/summary").json()
    assert review["total_cases"] == summary["total_cases"] and review["dismissed"] == summary["dismissed"]


def test_decisions_do_not_change_scores_labels_or_evaluation(ready, client, db):
    def fingerprint():
        db.expire_all()
        scores = db.execute(select(AccountRiskScore.run_id, AccountRiskScore.account_id, AccountRiskScore.combined_score)
                            .order_by(AccountRiskScore.run_id, AccountRiskScore.account_id)).all()
        labels = db.execute(select(GroundTruth.simulation_id, GroundTruth.account_id, GroundTruth.is_mule, GroundTruth.ring_id)
                            .order_by(GroundTruth.id)).all()
        return hashlib.sha256(repr((scores, labels)).encode()).hexdigest()

    before = fingerprint()
    evaluation = client.get("/api/evaluation/summary").json()
    comparison = client.get("/api/comparison/summary").json()
    case = take_case(client)
    act(client, case, "dismiss", {"reason": "INSUFFICIENT_EVIDENCE"})
    case2 = take_case(client)
    act(client, case2, "escalate", ESCALATE)
    assert fingerprint() == before
    after = client.get("/api/evaluation/summary").json()
    for key in ("confusion_matrix", "metrics", "flagged_accounts", "rings"):
        assert after[key] == evaluation[key]
    assert client.get("/api/comparison/summary").json()["shared_flagged"] == comparison["shared_flagged"]


def test_append_only_tables_reject_update_and_delete(ready, client, db):
    case = take_case(client)  # make sure every guarded table has rows (triggers fire per row)
    act(client, case, "start", {})
    client.post(f"/api/reviews/cases/{case['case_id']}/notes", json={"content": "Row for the trigger test."})
    for statement in ("UPDATE audit_events SET notes = 'x'", "DELETE FROM audit_events",
                      "UPDATE review_decisions SET notes = 'x'", "DELETE FROM investigation_notes",
                      "DELETE FROM review_cases"):
        with pytest.raises(Exception, match="append-only|never deleted"):
            db.execute(text(statement))
        db.rollback()


def test_no_mutation_routes_for_history(client):
    paths = client.get("/openapi.json").json()["paths"]
    for path, methods in paths.items():
        if path.startswith(("/api/audit", "/api/reviews")):
            assert not set(methods) & {"put", "patch", "delete"}, path
            if path.startswith("/api/audit"):
                assert set(methods) == {"get"}, path
    event = client.get("/api/audit", params={"page_size": 1}).json()["items"][0]
    for method in ("put", "patch", "delete"):
        assert getattr(client, method)(f"/api/audit/{event['event_id']}").status_code == 405


# ------------------------------------------------------- restart, regeneration, history
def test_records_survive_restart(ready, client, db):
    case = client.get("/api/reviews/cases", params={"status": "ESCALATED", "page_size": 1}).json()["items"][0]
    cases = db.scalar(select(func.count()).select_from(ReviewCase))
    events = db.scalar(select(func.count()).select_from(AuditEvent))
    with TestClient(app) as restarted:  # startup re-runs init_db and the idempotent case sync
        again = restarted.get(f"/api/reviews/cases/{case['case_id']}").json()
        assert again["status"] == "ESCALATED" and again["version"] == case["version"]
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(ReviewCase)) == cases
    assert db.scalar(select(func.count()).select_from(AuditEvent)) == events


def test_history_survives_regeneration_and_simulations_stay_isolated(ready, client, db):
    old_sim = ready["simulation_id"]
    reviewed = client.get("/api/reviews/cases", params={"status": "ESCALATED", "page_size": 1}).json()["items"][0]
    old_events = client.get("/api/audit/summary").json()["total_events"]
    small = {"seed": 77, "bank_count": 3, "account_count": 500, "transaction_count": 6000, "mule_percentage": 6,
             "simulation_days": 60, "enabled_patterns": ["GAT", "CAL", "CBL"]}
    response = client.post("/api/simulation/generate", json=small)
    assert response.status_code == 200, response.text
    new_sim = response.json()["simulation_id"]
    summary = reviews_ready(client)
    assert summary["simulation_id"] == new_sim and summary["dismissed"] == summary["escalated"] == 0
    assert summary["pending"] == summary["total_cases"]
    # Old case unchanged and readable, but read-only.
    old = client.get(f"/api/reviews/cases/{reviewed['case_id']}").json()
    assert old["status"] == "ESCALATED" and old["simulation_active"] is False and old["available_actions"] == []
    r = act(client, reviewed["case_id"], "reopen", REOPEN, version=old["version"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "simulation_inactive"
    # Default queries show only the new simulation; history stays reachable explicitly.
    assert all(i["simulation_id"] == new_sim for i in client.get("/api/reviews/cases", params={"page_size": 200}).json()["items"])
    old_page = client.get("/api/reviews/cases", params={"simulation_id": old_sim, "run_scope": "all", "page_size": 200}).json()
    assert reviewed["case_id"] in {i["case_id"] for i in old_page["items"]}
    assert client.get("/api/audit/summary", params={"simulation_id": old_sim}).json()["total_events"] >= old_events
    new_account = client.get("/api/reviews/cases", params={"page_size": 1}).json()["items"][0]["account_id"]
    assert all(c["simulation_id"] == new_sim for c in client.get(f"/api/reviews/accounts/{new_account}").json()["history"])
    assert wait_for_detection(client)["status"] == "completed"
