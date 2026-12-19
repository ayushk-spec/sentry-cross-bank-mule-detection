"""Evaluation API on the active simulation. Runs after the detection tests (alphabetical
order), so the active dataset is their 400-account, 2-bank simulation (GAT and CBL only)
and the default dataset is an inactive simulation with its own detection results.
Expected values are recomputed here directly from the database, independently of the
service. Tests that change stored state restore it before they finish."""

import ast
import json
import re
from pathlib import Path

import numpy as np
import pytest
from sklearn.metrics import average_precision_score, f1_score, precision_score, recall_score, roc_auc_score
from sqlalchemy import delete, func, insert, select, update

from app.database.models import (
    AccountRiskScore,
    DetectionBatch,
    DetectionRun,
    GroundTruth,
    Simulation,
)
from app.services import comparison_cache
from tests.conftest import wait_for_detection

APP = Path(__file__).resolve().parents[1] / "app"


@pytest.fixture(scope="module")
def ready(client):
    assert wait_for_detection(client)["status"] == "completed"
    body = client.get("/api/evaluation/status").json()
    assert body["evaluation_available"] and body["readiness"] == "ready", body
    return body


def active(db) -> Simulation:
    return db.scalar(select(Simulation).where(Simulation.is_active.is_(True)))


def labels(db, sim_id) -> dict[str, bool]:
    out: dict[str, bool] = {}
    for a, m in db.execute(select(GroundTruth.account_id, GroundTruth.is_mule)
                           .where(GroundTruth.simulation_id == sim_id)).all():
        out[a] = out.get(a, False) or bool(m)
    return out


def view_scores(db, ready, view) -> dict[str, float]:
    """Shared run scores, or each account's own bank's single-bank score."""
    if view == "shared":
        runs = {ready["shared_run_id"]: None}
    else:
        runs = {r: b for b, r in ready["single_bank_run_ids"].items()}
    rows = db.execute(select(AccountRiskScore.run_id, AccountRiskScore.account_id, AccountRiskScore.bank_id,
                             AccountRiskScore.combined_score).where(AccountRiskScore.run_id.in_(list(runs)))).all()
    return {a: s for r, a, b, s in rows if runs[r] is None or runs[r] == b}


def arrays(db, ready, view, bank=None):
    truth = labels(db, active(db).simulation_id)
    sc = view_scores(db, ready, view)
    banks = dict(db.execute(select(AccountRiskScore.account_id, AccountRiskScore.bank_id)
                            .where(AccountRiskScore.run_id == ready["shared_run_id"])).all())
    ids = sorted(a for a in sc if a in truth and (bank is None or banks[a] == bank))
    return np.array([truth[a] for a in ids]), np.array([sc[a] for a in ids])


# ---------------------------------------------------------------- status
def test_status_lists_runs_and_labels(ready, client, db):
    cmp = client.get("/api/comparison/status").json()
    assert ready["shared_run_id"] == cmp["shared_run"]["run_id"]
    assert ready["single_bank_run_ids"] == {r["bank_id"]: r["run_id"] for r in cmp["bank_runs"]}
    sim = active(db).simulation_id
    truth = labels(db, sim)
    gt = ready["ground_truth"]
    assert gt["labelled_accounts"] == len(truth) and gt["actual_mules"] == sum(truth.values())
    rings = db.scalar(select(func.count(func.distinct(GroundTruth.ring_id))).where(GroundTruth.simulation_id == sim))
    assert gt["planted_rings"] == rings and gt["patterns_present"] == ["CBL", "GAT"]
    assert ready["missing_prerequisites"] == [] and ready["default_threshold"] == 70.0


def test_simulation_guard_and_validation(ready, client):
    r = client.get("/api/evaluation/summary", params={"simulation_id": "f" * 32})
    assert r.status_code == 409 and r.json()["error"]["code"] == "simulation_mismatch"
    for url in ("/api/evaluation/summary", "/api/evaluation/threshold", "/api/evaluation/comparison"):
        assert client.get(url, params={"threshold": -1}).status_code == 422
        assert client.get(url, params={"threshold": 100.5}).status_code == 422
    assert client.get("/api/evaluation/summary", params={"visibility_mode": "all"}).status_code == 422
    assert client.get("/api/evaluation/banks", params={"bank_id": "BANK_Q"}).status_code == 404
    assert client.get("/api/evaluation/threshold-sweep", params={"step": 0}).status_code == 422


# ---------------------------------------------------------------- metrics against sklearn
@pytest.mark.parametrize("view", ["shared", "single_bank"])
@pytest.mark.parametrize("threshold", [0, 35.5, 50, 70, 100])
def test_summary_matches_independent_calculation(ready, client, db, view, threshold):
    y, s = arrays(db, ready, view)
    body = client.get("/api/evaluation/summary", params={"visibility_mode": view, "threshold": threshold}).json()
    pred = s >= threshold
    c = body["confusion_matrix"]
    assert (c["true_positives"], c["false_positives"], c["false_negatives"], c["true_negatives"]) == \
           (int((y & pred).sum()), int((~y & pred).sum()), int((y & ~pred).sum()), int((~y & ~pred).sum()))
    assert sum(c.values()) == body["population"]["evaluated_accounts"] == len(y)
    m = body["metrics"]
    if pred.any():
        assert m["precision"] == pytest.approx(precision_score(y, pred), abs=1e-6)
    else:
        assert m["precision"] is None and "precision" in body["undefined_metrics"]
    assert m["recall"] == pytest.approx(recall_score(y, pred), abs=1e-6)
    assert m["f1_score"] == pytest.approx(f1_score(y, pred, zero_division=0), abs=1e-6)
    assert body["ranking"]["roc_auc"] == pytest.approx(roc_auc_score(y, s), abs=1e-6)
    assert body["ranking"]["average_precision"] == pytest.approx(average_precision_score(y, s), abs=1e-6)
    for v in m.values():
        assert v is None or 0 <= v <= 1


def test_bank_filter_and_population(ready, client, db):
    for bank in ready["single_bank_run_ids"]:
        y, s = arrays(db, ready, "single_bank", bank)
        body = client.get("/api/evaluation/summary", params={"visibility_mode": "single_bank", "bank_id": bank}).json()
        assert body["evaluation_scope"] == "selected_bank" and body["population"]["evaluated_accounts"] == len(y)
        assert body["confusion_matrix"]["true_positives"] == int((y & (s >= 70)).sum())
    pop = client.get("/api/evaluation/summary").json()["population"]
    assert pop["evaluated_accounts"] + pop["excluded_total"] == pop["accounts_in_scope"]
    assert pop["actual_mules"] + pop["legitimate_accounts"] == pop["evaluated_accounts"]


def test_confusion_matrix_grid(ready, client):
    body = client.get("/api/evaluation/confusion-matrix", params={"threshold": 45}).json()
    c, grid = body["confusion_matrix"], body["matrix"]["values"]
    assert grid == [[c["true_negatives"], c["false_positives"]], [c["false_negatives"], c["true_positives"]]]
    assert body["total_matches_population"] and body["flagged_accounts"] == c["true_positives"] + c["false_positives"]


# ---------------------------------------------------------------- threshold slider and sweep
def test_threshold_endpoint_and_sweep_agree(ready, client):
    sweep = client.get("/api/evaluation/threshold-sweep").json()
    pts = sweep["thresholds"]
    assert [p["threshold"] for p in pts] == list(range(101)) and sweep["step"] == 1.0
    flagged = [p["flagged_accounts"] for p in pts]
    assert all(a >= b for a, b in zip(flagged, flagged[1:]))  # higher threshold never flags more
    rings_any = [p["rings_with_flagged_member"] for p in pts]
    assert all(a >= b for a, b in zip(rings_any, rings_any[1:]))
    assert pts[0]["flagged_accounts"] == sweep["population"]["evaluated_accounts"]
    for t in (0, 30, 64, 70, 100):
        one = client.get("/api/evaluation/threshold", params={"threshold": t}).json()
        p = pts[t]
        assert one["flagged_accounts"] == p["flagged_accounts"]
        assert one["confusion_matrix"]["false_positives"] == p["false_positives"]
        assert one["metrics"]["precision"] == p["precision"] and one["metrics"]["f1_score"] == p["f1_score"]
        assert one["rings"]["rings_with_flagged_member"] == p["rings_with_flagged_member"]
        assert one["rings"]["fully_flagged"] == p["rings_fully_flagged"]
    fine = client.get("/api/evaluation/threshold-sweep", params={"step": 0.5, "visibility_mode": "single_bank"}).json()
    assert len(fine["thresholds"]) == 201 and fine["thresholds"][-1]["threshold"] == 100
    dec = client.get("/api/evaluation/threshold", params={"threshold": 64.5}).json()
    assert dec["threshold"] == 64.5 and dec["flagged_accounts"] == fine_shared_flagged(client, 64.5)


def fine_shared_flagged(client, t):
    pts = client.get("/api/evaluation/threshold-sweep", params={"step": 0.5}).json()["thresholds"]
    return next(p["flagged_accounts"] for p in pts if p["threshold"] == t)


def test_threshold_changes_never_touch_detection(ready, client, db, monkeypatch):
    from sklearn.ensemble import IsolationForest

    from app.engines import behaviour_engine, graph_engine
    from app.services import detection_service

    def boom(*a, **k):
        raise AssertionError("detection must not run for an evaluation request")

    for mod, name in ((detection_service, "run_batch"), (detection_service, "analyse_scope"),
                      (behaviour_engine, "anomaly_scores"), (graph_engine, "build_graph"),
                      (graph_engine, "louvain"), (IsolationForest, "fit")):
        monkeypatch.setattr(mod, name, boom)  # no re-scoring, no graph building, no re-training

    def snapshot():
        return (db.scalar(select(func.count()).select_from(DetectionBatch)),
                db.scalar(select(func.count()).select_from(DetectionRun)),
                db.scalar(select(func.count()).select_from(AccountRiskScore)),
                db.scalar(select(func.sum(AccountRiskScore.combined_score))))

    before = snapshot()
    alerts_before = client.get("/api/detection/alerts").json()["total"]
    for t in (0, 12.5, 50, 99.9, 100):
        for url in ("/api/evaluation/threshold", "/api/evaluation/summary", "/api/evaluation/comparison",
                    "/api/evaluation/rings", "/api/evaluation/false-positives", "/api/evaluation/banks"):
            assert client.get(url, params={"threshold": t}).status_code == 200
    client.get("/api/evaluation/threshold-sweep")
    client.get("/api/evaluation/optimal-threshold")
    db.expire_all()
    assert snapshot() == before
    # The operational threshold and alerts are unchanged by the evaluation slider.
    assert client.get("/api/detection/alerts").json()["total"] == alerts_before
    assert client.get("/api/overview").json()["detection_threshold"] == 70.0


# ---------------------------------------------------------------- cross-view
def test_comparison_same_population_and_consistent_differences(ready, client, db):
    body = client.get("/api/evaluation/comparison").json()
    sb, sh, d = body["single_bank"], body["shared"], body["differences"]
    n = body["population"]["evaluated_accounts"]
    assert sum(sb["confusion_matrix"].values()) == sum(sh["confusion_matrix"].values()) == n
    assert sb["confusion_matrix"]["true_positives"] + sb["confusion_matrix"]["false_negatives"] == \
           sh["confusion_matrix"]["true_positives"] + sh["confusion_matrix"]["false_negatives"]  # same labels
    assert d["net_true_positive_change"] == sh["confusion_matrix"]["true_positives"] - sb["confusion_matrix"]["true_positives"]
    assert d["net_true_positive_change"] == d["additional_mules_detected"] - d["previously_detected_mules_missed"]
    assert d["false_positive_change"] == d["new_false_positives"] - d["false_positives_removed"]
    for m in ("precision", "recall", "f1_score"):
        a, b = sb["metrics"][m], sh["metrics"][m]
        assert d[f"{m}_change_pp"] == (None if a is None or b is None else pytest.approx((b - a) * 100, abs=1e-3))
    ys, ss = arrays(db, ready, "single_bank")
    yh, sh_ = arrays(db, ready, "shared")
    assert (ys == yh).all()
    assert d["additional_mules_detected"] == int((ys & (ss < 70) & (sh_ >= 70)).sum())
    # Compared with the cross-bank comparison module on the same accounts.
    cmp = client.get("/api/comparison/summary").json()
    assert cmp["verified_additional_detections"] == d["additional_mules_detected"]
    assert cmp["shared_flagged"] == sh["flagged_accounts"] and cmp["single_bank_flagged"] == sb["flagged_accounts"]


def test_banks_add_up_to_global(ready, client):
    body = client.get("/api/evaluation/banks").json()
    g = client.get("/api/evaluation/comparison").json()
    for view in ("single_bank", "shared"):
        for key in ("true_positives", "false_positives", "false_negatives", "true_negatives"):
            assert sum(b[view]["confusion_matrix"][key] for b in body["items"]) == g[view]["confusion_matrix"][key]
    assert sum(b["eligible_accounts"] for b in body["items"]) == g["population"]["evaluated_accounts"]
    one = client.get("/api/evaluation/banks", params={"bank_id": body["items"][0]["bank_id"]}).json()["items"]
    assert one == body["items"][:1]


# ---------------------------------------------------------------- breakdowns
def test_false_positives_by_account_type(ready, client, db):
    t = 20
    body = client.get("/api/evaluation/false-positives", params={"threshold": t}).json()
    rows = {r["account_type"]: r for r in body["items"]}
    assert set(rows) == {"individual", "merchant", "payroll", "remittance", "all_legitimate"}
    parts = [rows[k] for k in ("individual", "merchant", "payroll", "remittance")]
    for view in ("single_bank", "shared"):
        assert sum(r[view]["incorrectly_flagged"] for r in parts) == rows["all_legitimate"][view]["incorrectly_flagged"]
        for r in parts:
            assert r[view]["correctly_unflagged"] + r[view]["incorrectly_flagged"] == r["legitimate_accounts"]
            fps = r[view]["incorrectly_flagged"]
            assert all(c["false_positives"] <= fps for c in r[view]["top_reason_codes"])
    comp = client.get("/api/evaluation/comparison", params={"threshold": t}).json()
    assert rows["all_legitimate"]["shared"]["incorrectly_flagged"] == comp["shared"]["confusion_matrix"]["false_positives"]
    assert sum(r["legitimate_accounts"] for r in parts) == comp["population"]["legitimate_accounts"]
    # independent check: merchants flagged in the shared view
    truth = labels(db, active(db).simulation_id)
    shared = view_scores(db, ready, "shared")
    types = dict(db.execute(select(AccountRiskScore.account_id, AccountRiskScore.account_type)
                            .where(AccountRiskScore.run_id == ready["shared_run_id"])).all())
    expected = sum(1 for a, s in shared.items() if types[a] == "merchant" and not truth[a] and s >= t)
    assert rows["merchant"]["shared"]["incorrectly_flagged"] == expected


def test_patterns(ready, client, db):
    body = client.get("/api/evaluation/patterns").json()
    items = {p["pattern"]: p for p in body["items"]}
    sim = active(db).simulation_id
    for pattern in ("GAT", "CBL"):
        n = db.scalar(select(func.count(func.distinct(GroundTruth.account_id))).where(
            GroundTruth.simulation_id == sim, GroundTruth.pattern_type == pattern))
        p = items[pattern]
        assert p["available"] and p["participating_accounts"] == n
        for view in ("single_bank", "shared"):
            v = p[view]
            assert v["flagged"] + v["missed"] == n and v["flagged_with_pattern_reason"] <= v["flagged"]
    for pattern in ("DMR", "RBF", "CAL", "AEV"):  # not enabled in this simulation
        assert items[pattern]["available"] is False and items[pattern]["shared"] is None
    assert sum(p["participating_accounts"] for p in body["items"]) >= body["actual_mules"]


def test_rings(ready, client, db):
    body = client.get("/api/evaluation/rings").json()
    sim = active(db).simulation_id
    ring_ids = set(db.scalars(select(GroundTruth.ring_id).where(GroundTruth.simulation_id == sim,
                                                                GroundTruth.ring_id.is_not(None))))
    assert {r["planted_ring"] for r in body["items"]} == ring_ids
    for view in ("single_bank", "shared"):
        s = body["summary"][view]
        assert s["planted_rings"] == len(ring_ids)
        assert s["fully_flagged"] + s["partially_flagged"] + s["missed"] + s["no_eligible_members"] == len(ring_ids)
        assert s["structurally_matched"] == s["suspicious_clusters_matching_a_ring"]  # one-to-one
        assert s["structurally_matched"] <= s["detected_suspicious_clusters"]
    for r in body["items"]:
        n = db.scalar(select(func.count(func.distinct(GroundTruth.account_id))).where(
            GroundTruth.simulation_id == sim, GroundTruth.ring_id == r["planted_ring"]))
        assert r["member_count"] == n
        for view in ("single_bank", "shared"):
            v = r[view]
            assert v["flagged_members"] + v["missed_members"] == v["eligible_members"]
            if v["structurally_matched"]:
                assert v["match_jaccard"] >= 0.5
            if view == "single_bank" and v["matched_cluster"]:
                assert re.fullmatch(r"BANK_[A-Z]/CL-\d{3}", v["matched_cluster"])
    matched = [r["shared"]["matched_cluster"] for r in body["items"] if r["shared"]["matched_cluster"]]
    assert len(matched) == len(set(matched))  # no detected cluster verifies two rings
    assert "Jaccard" in body["matching_method"]["structural_match"]


def test_curves(ready, client, db):
    body = client.get("/api/evaluation/curves").json()
    json.loads(json.dumps(body), parse_constant=lambda c: pytest.fail(f"non-finite value {c}"))
    for view in ("single_bank", "shared"):
        y, s = arrays(db, ready, view)
        v = body[view]
        assert v["roc_auc"] == pytest.approx(roc_auc_score(y, s), abs=1e-6)
        assert v["average_precision"] == pytest.approx(average_precision_score(y, s), abs=1e-6)
        fpr = [p["false_positive_rate"] for p in v["roc_curve"]]
        assert fpr == sorted(fpr) and fpr[0] == 0 and fpr[-1] == 1 and v["roc_curve"][0]["threshold"] is None
        assert v["precision_recall_curve"][-1]["threshold"] is None
    assert body["positive_prevalence"] == pytest.approx(y.mean(), abs=1e-6)


# ---------------------------------------------------------------- threshold recommendation
def test_optimal_threshold_uses_independent_validation(ready, client, db):
    body = client.get("/api/evaluation/optimal-threshold").json()
    assert body["applied"] is False and len(body["candidates"]) == 4
    sim = active(db)
    if ready["independent_validation"]["available"]:
        assert body["methodology"] == "independent_validation"
        v = db.get(Simulation, body["validation"]["simulation_id"])
        assert v.simulation_id != sim.simulation_id and v.seed != sim.seed
    else:
        assert body["methodology"] == "exploratory_in_sample" and "in-sample" in body["methodology_note"]
    sweep = {p["threshold"]: p for p in client.get("/api/evaluation/threshold-sweep").json()["thresholds"]}
    for c in body["candidates"]:
        if c["threshold"] is not None:
            assert c["test_metrics"] == sweep[c["threshold"]]  # reported on the evaluated simulation
    assert client.get("/api/overview").json()["detection_threshold"] == 70.0  # nothing applied
    same = client.get("/api/evaluation/optimal-threshold", params={"validation_simulation_id": sim.simulation_id})
    assert same.status_code == 409 and same.json()["error"]["code"] == "validation_simulation_incompatible"


def test_in_sample_when_no_validation_simulation(ready, client, db):
    others = list(db.scalars(select(Simulation).where(Simulation.is_active.is_(False))))
    db.execute(update(Simulation).where(Simulation.is_active.is_(False)).values(seed=active(db).seed))
    db.commit()
    try:
        body = client.get("/api/evaluation/optimal-threshold").json()
        assert body["methodology"] == "exploratory_in_sample" and body["validation"] is None
        assert all("same seed" in " ".join(r["reasons"]) for r in body["validation_candidates_rejected"])
        best = body["candidates"][0]
        assert best["selection_metrics"] == best["test_metrics"]
    finally:
        for s in others:
            db.execute(update(Simulation).where(Simulation.simulation_id == s.simulation_id).values(seed=s.seed))
        db.commit()


# ---------------------------------------------------------------- other pages
def test_overview_and_comparison_fields(ready, client):
    o = client.get("/api/overview").json()
    ev = client.get("/api/evaluation/summary").json()
    assert o["evaluation_available"] and o["precision"] == ev["metrics"]["precision"]
    assert o["f1_score"] == ev["metrics"]["f1_score"]
    assert o["false_negative_count"] == ev["confusion_matrix"]["false_negatives"]
    assert o["rings_detected"] == ev["rings"]["rings_with_flagged_member"]
    assert o["verified_rings_detected"] + o["verified_rings_missed"] == o["planted_rings"] == ev["rings"]["planted_rings"]
    assert o["suspicious_clusters"] is not None  # detected clusters stay a separate figure


# ---------------------------------------------------------------- leakage and integrity
def test_only_the_evaluation_layer_reads_ground_truth():
    allowed_model = {"database/models.py", "services/simulation_service.py", "evaluation/ground_truth.py"}
    label_names = {"is_mule", "ring_id", "GroundTruth", "ground_truth"}
    allowed_labels = allowed_model | {"generator", "evaluation", "services/evaluation_service.py",
                                      "schemas/evaluation.py"}
    for path in APP.rglob("*.py"):
        rel = path.relative_to(APP).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        names |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        names |= {a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
        if "GroundTruth" in names:
            assert rel in allowed_model, f"{rel} reads the ground truth table"
        if names & label_names:
            assert rel in allowed_labels or rel.split("/")[0] in allowed_labels, f"{rel}: {names & label_names}"


def test_no_individual_labels_in_responses(ready, client):
    urls = ["/api/evaluation/status", "/api/evaluation/summary", "/api/evaluation/confusion-matrix",
            "/api/evaluation/threshold", "/api/evaluation/threshold-sweep", "/api/evaluation/optimal-threshold",
            "/api/evaluation/comparison", "/api/evaluation/false-positives", "/api/evaluation/patterns",
            "/api/evaluation/rings", "/api/evaluation/curves", "/api/evaluation/banks", "/api/overview",
            "/api/comparison/summary"]
    for url in urls:
        text = client.get(url).text
        assert not re.search(r"AC\d{10}", text), f"{url} lists account IDs"
        assert not re.search(r"PSN-[0-9a-f]{24}", text), f"{url} lists pseudonyms"
    for url in ("/api/detection/accounts", "/api/comparison/accounts", "/api/accounts"):
        text = client.get(url).text.lower()
        assert "is_mule" not in text and "ring_id" not in text


def test_label_change_moves_metrics_not_predictions(ready, client, db):
    sim = active(db).simulation_id
    before = client.get("/api/evaluation/summary").json()
    scores_before = client.get("/api/detection/accounts", params={"page_size": 200}).json()["items"]
    flip = update(GroundTruth).where(GroundTruth.simulation_id == sim, GroundTruth.ring_id.is_(None)) \
        .values(is_mule=~GroundTruth.is_mule)  # legitimate accounts become "mules"
    db.execute(flip)
    db.commit()
    try:
        after = client.get("/api/evaluation/summary").json()
        assert after["scope"]["label_version"] != before["scope"]["label_version"]  # cache key changed
        assert after["confusion_matrix"] != before["confusion_matrix"]
        assert after["flagged_accounts"] == before["flagged_accounts"]  # predictions unchanged
        assert client.get("/api/detection/accounts", params={"page_size": 200}).json()["items"] == scores_before
    finally:
        db.execute(flip)
        db.commit()
    restored = client.get("/api/evaluation/summary").json()
    assert restored == before


def test_missing_ground_truth_and_missing_predictions(ready, client, db):
    sim = active(db).simulation_id
    victims = list(db.scalars(select(GroundTruth.account_id).where(GroundTruth.simulation_id == sim,
                                                                   GroundTruth.is_mule.is_(False)).limit(3)))
    saved = [dict(simulation_id=sim, account_id=a, is_mule=False, pattern_type=None, ring_id=None) for a in victims]
    db.execute(delete(GroundTruth).where(GroundTruth.simulation_id == sim, GroundTruth.account_id.in_(victims)))
    db.commit()
    try:
        pop = client.get("/api/evaluation/summary").json()["population"]
        assert pop["excluded"]["missing_ground_truth"] == 3
        assert pop["evaluated_accounts"] == pop["accounts_in_scope"] - 3
    finally:
        db.execute(insert(GroundTruth), saved)
        db.commit()

    bank, run_id = sorted(ready["single_bank_run_ids"].items())[0]
    db.execute(update(DetectionRun).where(DetectionRun.run_id == run_id).values(status="failed"))
    db.commit()
    comparison_cache.clear()
    try:
        status = client.get("/api/evaluation/status").json()
        assert status["evaluation_available"] and status["readiness"] == "partial"
        n_bank = client.get("/api/evaluation/summary", params={"bank_id": bank}).json()["population"]["evaluated_accounts"]
        single = client.get("/api/evaluation/summary", params={"visibility_mode": "single_bank"}).json()["population"]
        shared = client.get("/api/evaluation/summary").json()["population"]
        assert single["excluded"]["missing_prediction"] == n_bank  # not treated as unflagged
        assert shared["excluded"]["missing_prediction"] == 0
        cmp = client.get("/api/evaluation/comparison").json()["population"]
        assert cmp["evaluated_accounts"] == shared["evaluated_accounts"] - n_bank
    finally:
        db.execute(update(DetectionRun).where(DetectionRun.run_id == run_id).values(status="completed"))
        db.commit()
        comparison_cache.clear()


def test_not_available_without_results(ready, client, db):
    batch = ready["results_batch_id"]
    db.execute(update(DetectionBatch).where(DetectionBatch.batch_id == batch).values(is_current=False))
    db.commit()
    comparison_cache.clear()
    try:
        st = client.get("/api/evaluation/status").json()
        assert not st["evaluation_available"] and "detection_results" in st["missing_prerequisites"]
        for url in ("/api/evaluation/summary", "/api/evaluation/threshold-sweep", "/api/evaluation/rings"):
            r = client.get(url)
            assert r.status_code == 409 and r.json()["error"]["code"] == "evaluation_not_available"
        o = client.get("/api/overview").json()
        assert o["evaluation_available"] is False and o["precision"] is None
    finally:
        db.execute(update(DetectionBatch).where(DetectionBatch.batch_id == batch).values(is_current=True))
        db.commit()
        comparison_cache.clear()


def test_rerun_refreshes_results(ready, client):
    before = client.get("/api/evaluation/comparison").json()
    run = client.post("/api/detection/run").json()
    assert wait_for_detection(client)["status"] == "completed"
    after = client.get("/api/evaluation/comparison").json()
    assert after["scope"]["batch_id"] == run["batch_id"] != before["scope"]["batch_id"]
    strip = lambda b: {k: v for k, v in b.items() if k != "scope"}  # noqa: E731
    assert strip(after) == strip(before)  # same data and configuration: identical evaluation
