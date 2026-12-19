"""Detection through the API and the database on the default dataset: lifecycle, storage,
visibility isolation, data integrity and every endpoint.
Runs after test_api.py and before test_simulation_lifecycle.py (alphabetical order)."""

import ast
from pathlib import Path

import pytest
from sqlalchemy import func, select, update

from app.database.models import (
    AccountReason,
    AccountRiskScore,
    DetectedCluster,
    DetectionBatch,
    DetectionRun,
    GroundTruth,
    Simulation,
    Transaction,
)
from app.services import detection_service
from app.services.data_access import build_detection_scope
from app.services.detection_service import analyse_scope, period_of
from tests.conftest import wait_for_detection

ENGINE_DIR = Path(__file__).resolve().parents[1] / "app" / "engines"
RISK_LEVELS = {"low", "medium", "elevated", "high", "critical"}


@pytest.fixture(scope="module")
def done(client):
    status = wait_for_detection(client)
    assert status["status"] == "completed", status
    return status


def active(db) -> Simulation:
    return db.scalar(select(Simulation).where(Simulation.is_active.is_(True)))


def current_run(db, scope_key="shared") -> DetectionRun:
    batch = db.scalar(select(DetectionBatch).where(DetectionBatch.is_current.is_(True),
                                                   DetectionBatch.simulation_id == active(db).simulation_id))
    return db.scalar(select(DetectionRun).where(DetectionRun.batch_id == batch.batch_id,
                                                DetectionRun.scope_key == scope_key))


# ---------------------------------------------------------------- lifecycle and storage
def test_auto_run_completes_all_scopes(done, db):
    banks = [m["bank_id"] for m in done["available_modes"] if m["visibility_mode"] == "single_bank"]
    assert len(done["scopes"]) == 6 and len(banks) == 5
    assert all(s["status"] == "completed" for s in done["scopes"])
    assert done["results_available"] and done["configuration_version"].startswith("phase2-v1-")
    runs = db.scalars(select(DetectionRun).where(DetectionRun.batch_id == done["results_batch_id"])).all()
    assert {r.analysis_timestamp for r in runs} == {period_of(active(db))[1]}  # same time everywhere
    assert {r.configuration_version for r in runs} == {done["configuration_version"]}


def test_scores_stored_with_valid_ranges(done, db):
    run = current_run(db)
    rows = db.scalars(select(AccountRiskScore).where(AccountRiskScore.run_id == run.run_id)).all()
    assert len(rows) == active(db).configuration["account_count"]
    for r in rows:
        assert 0 <= r.combined_score <= 100
        assert r.risk_level in RISK_LEVELS
        assert r.combined_score == pytest.approx(0.5 * (r.behaviour_score or 0) + 0.5 * (r.graph_score or 0), abs=0.02)
    reasons = db.scalar(select(func.count()).where(AccountReason.run_id == run.run_id))
    assert reasons > 0


def test_duplicate_run_request_is_deduplicated(done, client, db):
    first = client.post("/api/detection/run")
    second = client.post("/api/detection/run")
    assert first.status_code == 202 and first.json()["created"] is True
    assert second.status_code == 200 and second.json()["created"] is False
    assert second.json()["batch_id"] == first.json()["batch_id"]
    previous = done["results_batch_id"]
    # Old results stay readable while the new batch runs.
    assert client.get("/api/detection/summary").status_code == 200
    final = wait_for_detection(client)
    assert final["status"] == "completed" and final["results_batch_id"] == first.json()["batch_id"] != previous
    current = db.scalars(select(DetectionBatch).where(DetectionBatch.simulation_id == active(db).simulation_id,
                                                      DetectionBatch.is_current.is_(True))).all()
    assert len(current) == 1


def test_rerun_is_deterministic(client, db):
    def snapshot():
        run = current_run(db)
        return dict(db.execute(select(AccountRiskScore.account_id, AccountRiskScore.combined_score)
                               .where(AccountRiskScore.run_id == run.run_id)).all())

    before = snapshot()
    client.post("/api/detection/run")
    wait_for_detection(client)
    db.expire_all()
    assert snapshot() == before


def test_failure_keeps_previous_results_and_retry_works(client, db, monkeypatch):
    good = wait_for_detection(client)["results_batch_id"]

    def boom(*args, **kwargs):
        raise RuntimeError("simulated engine failure")

    monkeypatch.setattr(detection_service, "analyse_scope", boom)
    client.post("/api/detection/run")
    failed = wait_for_detection(client)
    assert failed["status"] == "failed" and "simulated engine failure" in failed["error_message"]
    assert failed["results_available"] and failed["results_batch_id"] == good
    assert client.get("/api/detection/summary").json()["scope"]["batch_id"] == good
    assert client.get("/api/overview").json()["detection_status"] == "failed"
    monkeypatch.undo()
    client.post("/api/detection/run")
    assert wait_for_detection(client)["status"] == "completed"


def test_stale_batches_recovered(client, db):
    sim = active(db)
    batch = DetectionBatch(batch_id="stale" + "0" * 27, simulation_id=sim.simulation_id, status="running",
                           requested_at=sim.created_at, configuration_version="x",
                           analysis_timestamp=period_of(sim)[1], is_current=False)
    db.add(batch)
    db.commit()
    assert detection_service.recover_stale_batches(db) == 1
    db.refresh(batch)
    assert batch.status == "failed" and "Interrupted" in batch.error_message
    detection_service.delete_batches(db, [batch.batch_id])
    db.commit()


# ---------------------------------------------------------------- visibility isolation
def test_single_bank_scope_only_sees_own_bank(client, db):
    sim = active(db)
    start, end = period_of(sim)
    scope, id_map = build_detection_scope(db, sim.simulation_id, start, end, "single_bank", "BANK_A")
    tx = scope.transactions
    assert ((tx["sender_bank_id"] == "BANK_A") | (tx["receiver_bank_id"] == "BANK_A")).all()
    expected = db.scalar(select(func.count()).where(
        Transaction.simulation_id == sim.simulation_id,
        (Transaction.sender_bank_id == "BANK_A") | (Transaction.receiver_bank_id == "BANK_A")))
    assert len(tx) == expected
    assert set(scope.accounts["bank_id"]) == {"BANK_A"}
    assert all(id_map[n].bank_id == "BANK_A" for n in scope.scored_nodes)
    # Engines see pseudonyms only, never raw account IDs.
    assert tx["sender"].str.startswith("PSN-").all() and tx["receiver"].str.startswith("PSN-").all()


def test_single_bank_results_scored_only_for_own_accounts(done, client):
    for bank in ("BANK_A", "BANK_C"):
        page = client.get("/api/detection/accounts", params={"visibility_mode": "single_bank", "bank_id": bank,
                                                             "page_size": 200}).json()
        assert page["total"] > 0 and {a["bank_id"] for a in page["items"]} == {bank}
        assert page["scope"]["bank_id"] == bank


def test_external_account_not_scored_in_bank_view(done, client, db):
    other = db.scalar(select(AccountRiskScore.account_id).where(AccountRiskScore.run_id == current_run(db).run_id,
                                                                AccountRiskScore.bank_id == "BANK_B"))
    r = client.get(f"/api/detection/accounts/{other}", params={"visibility_mode": "single_bank", "bank_id": "BANK_A"})
    assert r.status_code == 404 and r.json()["error"]["code"] == "account_not_scored"


def test_bank_scope_independent_of_other_scopes(done, db):
    """Recomputing one bank's scope alone reproduces the stored scores: nothing from the
    shared run or other banks leaks in."""
    sim = active(db)
    fresh = analyse_scope(db, sim, "single_bank", "BANK_B")
    stored = dict(db.execute(select(AccountRiskScore.account_id, AccountRiskScore.combined_score)
                             .where(AccountRiskScore.run_id == current_run(db, "bank:BANK_B").run_id)).all())
    assert {r["account_id"]: r["combined_score"] for r in fresh.scores} == pytest.approx(stored)


def test_shared_and_single_scores_can_differ(done, db):
    shared = dict(db.execute(select(AccountRiskScore.account_id, AccountRiskScore.combined_score)
                             .where(AccountRiskScore.run_id == current_run(db).run_id)).all())
    bank = dict(db.execute(select(AccountRiskScore.account_id, AccountRiskScore.combined_score)
                           .where(AccountRiskScore.run_id == current_run(db, "bank:BANK_B").run_id)).all())
    assert set(bank) < set(shared)
    assert any(abs(shared[a] - s) > 0.01 for a, s in bank.items())


def test_network_hides_external_identity_in_bank_view(done, client):
    page = client.get("/api/detection/accounts", params={"visibility_mode": "single_bank", "bank_id": "BANK_B",
                                                         "page_size": 1}).json()
    acct = page["items"][0]["account_id"]
    net = client.get(f"/api/detection/accounts/{acct}/network",
                     params={"visibility_mode": "single_bank", "bank_id": "BANK_B", "hops": 2}).json()
    for node in net["nodes"]:
        if node["bank_id"] != "BANK_B":
            assert node["external"] and node["account_id"] is None and node["id"].startswith("PSN-")
            assert node["account_type"] == "external" and not node["scored"] and node["risk_score"] is None


# ---------------------------------------------------------------- data integrity
def test_engines_never_reference_ground_truth():
    banned = {"GroundTruth", "ground_truth", "is_mule", "ring_id", "pattern_type", "mule_percentage", "seed"}
    for path in ENGINE_DIR.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        names |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        names |= {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
        imports = {a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
        assert not (banned & (names | imports)), f"{path.name} references {banned & (names | imports)}"


def test_scores_unchanged_when_labels_change(done, db):
    sim = active(db)
    before = analyse_scope(db, sim, "single_bank", "BANK_A")
    db.execute(update(GroundTruth).where(GroundTruth.simulation_id == sim.simulation_id)
               .values(is_mule=~GroundTruth.is_mule, ring_id=None, pattern_type=None))
    db.flush()
    try:
        after = analyse_scope(db, sim, "single_bank", "BANK_A")
    finally:
        db.rollback()
    assert [(r["account_id"], r["combined_score"]) for r in before.scores] == \
           [(r["account_id"], r["combined_score"]) for r in after.scores]


def test_no_ground_truth_in_detection_responses(done, client):
    acct = client.get("/api/detection/accounts", params={"page_size": 1}).json()["items"][0]["account_id"]
    clusters = client.get("/api/detection/clusters").json()["items"]
    urls = ["/api/detection/status", "/api/detection/summary", "/api/detection/accounts", "/api/detection/heatmap",
            "/api/detection/alerts", "/api/detection/clusters", f"/api/detection/accounts/{acct}",
            f"/api/detection/accounts/{acct}/fingerprint", f"/api/detection/accounts/{acct}/network"]
    if clusters:
        urls.append(f"/api/detection/clusters/{clusters[0]['cluster_id']}")
    for url in urls:
        text = client.get(url).text.lower()
        for word in ("is_mule", "ring_id", "ground_truth", "pattern_type", "\"mule\""):
            assert word not in text, (url, word)


# ---------------------------------------------------------------- endpoints
def test_summary_and_overview_agree(done, client):
    s = client.get("/api/detection/summary").json()
    o = client.get("/api/overview").json()
    assert s["flagged_accounts"] == o["flagged_accounts"]
    assert s["suspicious_clusters"] == o["suspicious_clusters"]
    assert s["risk_distribution"] == o["risk_distribution"]
    assert sum(s["risk_distribution"].values()) == s["total_scored_accounts"]
    assert o["detection_status"] == "completed"
    # Phase 4: evaluation fields are filled from the evaluation module (shared view, operational threshold).
    ev = client.get("/api/evaluation/summary").json()
    assert o["evaluation_available"] is True
    assert o["precision"] == ev["metrics"]["precision"] and o["recall"] == ev["metrics"]["recall"]
    assert o["false_positive_count"] == ev["confusion_matrix"]["false_positives"]
    assert o["verified_rings_detected"] == ev["rings"]["structurally_matched"]


def test_threshold_changes_flags_not_scores(done, client):
    low = client.get("/api/detection/accounts", params={"threshold": 30, "page_size": 200}).json()
    high = client.get("/api/detection/accounts", params={"threshold": 90, "page_size": 200}).json()
    assert [a["combined_score"] for a in low["items"]] == [a["combined_score"] for a in high["items"]]
    assert sum(a["flagged"] for a in low["items"]) >= sum(a["flagged"] for a in high["items"])
    s30 = client.get("/api/detection/summary", params={"threshold": 30}).json()["flagged_accounts"]
    s90 = client.get("/api/detection/summary", params={"threshold": 90}).json()["flagged_accounts"]
    assert s30 >= s90
    assert client.get("/api/detection/summary", params={"threshold": 101}).status_code == 422


def test_accounts_filters_sort_and_pagination(done, client):
    base = client.get("/api/detection/accounts", params={"page_size": 25}).json()
    scores = [a["combined_score"] for a in base["items"]]
    assert scores == sorted(scores, reverse=True) and base["pages"] == -(-base["total"] // 25)
    page2 = client.get("/api/detection/accounts", params={"page_size": 25, "page": 2}).json()
    assert not {a["account_id"] for a in base["items"]} & {a["account_id"] for a in page2["items"]}
    flt = client.get("/api/detection/accounts", params={"bank_id": "BANK_C", "min_score": 10, "max_score": 60}).json()
    assert all(a["bank_id"] == "BANK_C" and 10 <= a["combined_score"] <= 60 for a in flt["items"])
    lvl = client.get("/api/detection/accounts", params={"risk_level": "low", "page_size": 5}).json()
    assert all(a["risk_level"] == "low" for a in lvl["items"])
    top = base["items"][0]
    if top["reasons"]:
        code = top["reasons"][0]["code"]
        by_reason = client.get("/api/detection/accounts", params={"reason_code": code, "page_size": 200}).json()
        assert all(code in {r["code"] for r in a["reasons"]} for a in by_reason["items"])
    found = client.get("/api/detection/accounts", params={"search": top["account_id"]}).json()
    assert found["total"] == 1 and found["items"][0]["account_id"] == top["account_id"]
    flagged = client.get("/api/detection/accounts", params={"flagged_only": True, "page_size": 200}).json()
    assert all(a["flagged"] for a in flagged["items"])
    asc = client.get("/api/detection/accounts", params={"sort": "combined_asc", "page_size": 5}).json()
    assert asc["items"][0]["combined_score"] <= asc["items"][-1]["combined_score"]
    assert client.get("/api/detection/accounts", params={"sort": "bogus"}).status_code == 422
    assert client.get("/api/detection/accounts", params={"visibility_mode": "single_bank"}).status_code == 422


def test_account_detail_reasons_and_fingerprint(done, client):
    top = client.get("/api/detection/accounts", params={"page_size": 1}).json()["items"][0]
    d = client.get(f"/api/detection/accounts/{top['account_id']}").json()
    assert d["combined_score"] == top["combined_score"] and d["reasons"]
    assert sum(r["is_primary"] for r in d["reasons"]) == 1
    for r in d["reasons"]:
        assert r["source"] in {"behaviour", "graph"} and r["severity"] in {"low", "medium", "high"}
        assert r["description"] and isinstance(r["evidence"], dict)
    assert sum(r["contribution"] for r in d["reasons"]) <= d["combined_score"] + 0.1
    fp = client.get(f"/api/detection/accounts/{top['account_id']}/fingerprint").json()
    assert fp["amount_unit"] == "paise" and "daily_transactions" in fp["recent"]
    assert fp["windows"]["recent_days"] > 0
    assert client.get("/api/detection/accounts/AC0000000000").status_code == 404


def test_network_is_bounded_and_consistent(done, client):
    top = client.get("/api/detection/accounts", params={"page_size": 1}).json()["items"][0]["account_id"]
    for hops in (1, 2):
        net = client.get(f"/api/detection/accounts/{top}/network",
                         params={"hops": hops, "max_nodes": 25, "max_edges": 40}).json()
        ids = {n["id"] for n in net["nodes"]}
        assert len(net["nodes"]) <= 25 and len(net["edges"]) <= 40
        assert all(e["source"] in ids and e["target"] in ids for e in net["edges"])
        assert sum(n["is_center"] for n in net["nodes"]) == 1 and net["center"] in ids
        assert all(n["hop"] <= hops for n in net["nodes"])
    assert client.get(f"/api/detection/accounts/{top}/network", params={"hops": 3}).status_code == 422


def test_heatmap_clusters_and_alerts(done, client, db):
    heat = client.get("/api/detection/heatmap").json()
    assert sum(sum(c["counts"].values()) for c in heat["matrix"]) == len(heat["items"])
    clusters = client.get("/api/detection/clusters").json()["items"]
    for c in clusters:
        assert c["is_suspicious"] and c["member_count"] >= 2 and "not a verified" in c["label"]
    if clusters:
        detail = client.get(f"/api/detection/clusters/{clusters[0]['cluster_id']}").json()
        member_ids = {m["account_id"] for m in detail["members"]}
        assert len(member_ids) == detail["member_count"]
        assert all(e["source"] in member_ids and e["target"] in member_ids for e in detail["edges"])
    assert client.get("/api/detection/clusters/CL-999").status_code == 404
    alerts = client.get("/api/detection/alerts", params={"page_size": 200}).json()
    summary = client.get("/api/detection/summary").json()
    assert alerts["total"] == summary["flagged_accounts"]
    assert all(a["risk_score"] >= alerts["threshold"] and a["alert_id"].startswith("ALT-") for a in alerts["items"])
    hi = client.get("/api/detection/alerts", params={"risk_level": "critical"}).json()
    assert all(a["risk_level"] == "critical" for a in hi["items"])


def test_detection_not_available_before_first_run(client, db):
    """A new simulation has no results until its own run completes; old ones are not reused."""
    response = client.post("/api/simulation/generate", json={"seed": 7, "bank_count": 2, "account_count": 400,
                                                            "transaction_count": 4000, "simulation_days": 45,
                                                            "mule_percentage": 6, "enabled_patterns": ["GAT", "CBL"]})
    assert response.status_code == 200, response.text
    status = client.get("/api/detection/status").json()
    if status["status"] in ("queued", "running"):
        r = client.get("/api/detection/summary")
        assert r.status_code == 409 and r.json()["error"]["code"] == "detection_not_available"
    final = wait_for_detection(client)
    assert final["status"] == "completed" and len(final["scopes"]) == 3
    assert final["simulation_id"] == response.json()["simulation_id"]
    assert client.get("/api/detection/summary").json()["total_scored_accounts"] == 400


def test_superseded_batch_fails(client, db):
    inactive = db.scalar(select(Simulation).where(Simulation.is_active.is_(False)))
    assert inactive is not None  # the previous test activated a new simulation
    batch = DetectionBatch(batch_id="old" + "0" * 29, simulation_id=inactive.simulation_id, status="queued",
                           requested_at=inactive.created_at, configuration_version="x",
                           analysis_timestamp=period_of(inactive)[1], is_current=False)
    db.add(batch)
    db.commit()
    detection_service.run_batch(batch.batch_id)
    db.refresh(batch)
    assert batch.status == "failed" and "Superseded" in batch.error_message
    detection_service.delete_batches(db, [batch.batch_id])
    db.commit()
