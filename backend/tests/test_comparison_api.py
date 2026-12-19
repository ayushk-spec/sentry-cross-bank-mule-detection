"""Cross-bank comparison through the API on the default dataset (5 banks, 2,000 accounts).
Runs after test_api.py and before the detection tests (alphabetical order). Tests that
change stored state temporarily restore it before they finish."""

import ast
import re
from pathlib import Path

import pytest
from sqlalchemy import func, select, update

from app.database.models import Account, DetectionBatch, DetectionRun, GroundTruth, Simulation, Transaction
from app.services import comparison_cache
from tests.conftest import wait_for_detection

SERVICES = Path(__file__).resolve().parents[1] / "app" / "services"
COMPARISON_MODULES = ["comparison_context.py", "comparison_service.py", "network_comparison.py",
                      "cluster_comparison.py", "comparison_explanations.py", "comparison_cache.py"]
STATUSES = {"NEWLY_FLAGGED", "FLAGGED_IN_BOTH", "NO_LONGER_FLAGGED", "UNFLAGGED_IN_BOTH", "INSUFFICIENT_DATA"}


@pytest.fixture(scope="module")
def ready(client):
    status = wait_for_detection(client)
    assert status["status"] == "completed", status
    body = client.get("/api/comparison/status").json()
    assert body["readiness"] == "ready", body
    return body


def all_accounts(client, **params):
    items, page = [], 1
    while True:
        body = client.get("/api/comparison/accounts", params={**params, "page": page, "page_size": 200}).json()
        items += body["items"]
        if page >= body["pages"]:
            return items, body
        page += 1


def active(db) -> Simulation:
    return db.scalar(select(Simulation).where(Simulation.is_active.is_(True)))


# ---------------------------------------------------------------- status and compatibility
def test_status_reports_compatible_runs(ready, db):
    assert ready["comparison_available"] and not ready["missing_runs"] and not ready["incompatible_runs"]
    assert all(ready["compatibility_checks"].values())
    runs = [ready["shared_run"], *ready["bank_runs"]]
    assert len(runs) == 6 and all(r["compatible"] and r["status"] == "completed" for r in runs)
    assert len({r["analysis_timestamp"] for r in runs}) == 1 and len({r["configuration_version"] for r in runs}) == 1
    accounts = dict(db.execute(select(Account.bank_id, func.count()).where(
        Account.simulation_id == active(db).simulation_id).group_by(Account.bank_id)).all())
    for e in ready["eligibility"]:
        assert e["accounts"] == e["scored_in_bank_view"] == e["scored_in_shared_view"] == accounts[e["bank_id"]]


def test_simulation_guard(ready, client):
    assert client.get("/api/comparison/summary", params={"simulation_id": ready["simulation_id"]}).status_code == 200
    r = client.get("/api/comparison/summary", params={"simulation_id": "0" * 32})
    assert r.status_code == 409 and r.json()["error"]["code"] == "simulation_mismatch"


# ---------------------------------------------------------------- baseline and populations
def test_baseline_has_each_account_once(ready, client, db):
    items, body = all_accounts(client)
    ids = [i["account_id"] for i in items]
    n_accounts = db.scalar(select(func.count()).where(Account.simulation_id == active(db).simulation_id))
    assert len(ids) == len(set(ids)) == body["total"] == n_accounts
    assert len({i["pseudonymous_id"] for i in items}) == n_accounts


def test_baseline_uses_each_accounts_own_bank_run(ready, client):
    for bank in ("BANK_A", "BANK_C", "BANK_E"):
        items = client.get("/api/comparison/accounts", params={"bank_id": bank, "page_size": 3}).json()["items"]
        for it in items:
            own = client.get(f"/api/detection/accounts/{it['account_id']}",
                             params={"visibility_mode": "single_bank", "bank_id": bank}).json()
            shared = client.get(f"/api/detection/accounts/{it['account_id']}").json()
            assert it["single_bank"]["combined_score"] == pytest.approx(own["combined_score"], abs=0.01)
            assert it["single_bank"]["graph_score"] == pytest.approx(own["graph_score"], abs=0.01)
            assert it["shared"]["combined_score"] == pytest.approx(shared["combined_score"], abs=0.01)
            assert it["single_bank"]["reason_codes"] == sorted(r["code"] for r in own["reasons"])


def test_summary_counts_match_detection_results(ready, client):
    s = client.get("/api/comparison/summary").json()
    assert s["comparison_scope"] == "global" and s["insufficient_data_accounts"] == 0
    assert s["compared_accounts"] == s["eligible_accounts"]
    parts = ("newly_flagged", "flagged_in_both", "no_longer_flagged", "unflagged_in_both", "insufficient_data_accounts")
    assert sum(s[k] for k in parts) == s["eligible_accounts"]
    shared = client.get("/api/detection/summary").json()["flagged_accounts"]
    single = sum(client.get("/api/detection/summary", params={"visibility_mode": "single_bank", "bank_id": b})
                 .json()["flagged_accounts"] for b in (e["bank_id"] for e in ready["eligibility"]))
    assert s["shared_flagged"] == shared and s["single_bank_flagged"] == single
    assert s["shared_flagged"] == s["newly_flagged"] + s["flagged_in_both"]
    assert s["single_bank_flagged"] == s["no_longer_flagged"] + s["flagged_in_both"]
    assert s["net_flagged_change"] == s["shared_flagged"] - s["single_bank_flagged"]
    # Phase 4: aggregate evaluation figures come from the evaluation module; comparison
    # statuses themselves never use labels (see test_results_unchanged_when_labels_change).
    ev = client.get("/api/evaluation/comparison").json()
    assert s["verified_additional_detections"] == ev["differences"]["additional_mules_detected"]
    assert s["evaluation"]["shared"]["precision"] == ev["shared"]["metrics"]["precision"]
    assert s["evaluation"]["single_bank"]["recall"] == ev["single_bank"]["metrics"]["recall"]
    assert "ground-truth" in s["evaluation_note"]
    for banned in ("precision", "recall", "f1_score", "f1"):
        assert banned not in s  # only inside the separate evaluation block
    assert sum(sum(row.values()) for row in s["risk_level_transitions"].values()) == s["compared_accounts"]


def test_risk_delta_and_status_are_consistent(ready, client):
    items, body = all_accounts(client)
    thr = body["threshold"]
    for it in items:
        a, b = it["single_bank"]["combined_score"], it["shared"]["combined_score"]
        assert it["risk_delta"] == pytest.approx(round(b - a, 2), abs=0.011)
        expected = ("FLAGGED_IN_BOTH" if a >= thr and b >= thr else "NEWLY_FLAGGED" if b >= thr else
                    "NO_LONGER_FLAGGED" if a >= thr else "UNFLAGGED_IN_BOTH")
        assert it["comparison_status"] == expected
        assert it["single_bank"]["flagged"] == (a >= thr) and it["shared"]["flagged"] == (b >= thr)
        assert set(it["new_reason_codes"]) == set(it["shared"]["reason_codes"]) - set(it["single_bank"]["reason_codes"])
        assert set(it["removed_reason_codes"]) == set(it["single_bank"]["reason_codes"]) - set(it["shared"]["reason_codes"])
        c = it["connections"]
        assert c["additional_reach_2hop"] == c["shared_reach_2hop"] - c["single_bank_reach_2hop"]


def test_threshold_moves_flags_not_scores(ready, client):
    top = client.get("/api/comparison/accounts", params={"sort": "shared_score_desc", "page_size": 1}).json()["items"][0]
    exact = top["shared"]["combined_score"]
    at = client.get("/api/comparison/accounts", params={"threshold": exact, "account_id": top["account_id"]}).json()
    assert at["items"][0]["shared"]["flagged"] is True  # boundary is inclusive
    zero = client.get("/api/comparison/summary", params={"threshold": 0}).json()
    assert zero["flagged_in_both"] == zero["compared_accounts"] and zero["newly_flagged"] == 0
    s50, s90 = (client.get("/api/comparison/summary", params={"threshold": t}).json() for t in (50, 90))
    assert s50["average_shared_risk"] == s90["average_shared_risk"]
    assert s50["shared_flagged"] >= s90["shared_flagged"]
    assert client.get("/api/comparison/summary", params={"threshold": 120}).status_code == 422


def test_selected_bank_uses_only_its_own_accounts(ready, client, db):
    banks = client.get("/api/comparison/banks").json()
    rows = {b["bank_id"]: b for b in banks["items"]}
    g = client.get("/api/comparison/summary").json()
    for key in ("compared_accounts", "newly_flagged", "no_longer_flagged", "single_bank_flagged", "shared_flagged"):
        assert sum(r[key] for r in rows.values()) == g[key]
    for bank, row in rows.items():
        s = client.get("/api/comparison/summary", params={"bank_id": bank}).json()
        assert s["comparison_scope"] == "selected_bank" and s["eligible_accounts"] == row["eligible_accounts"]
        assert s["newly_flagged"] == row["newly_flagged"] and s["shared_flagged"] == row["shared_flagged"]
    assert client.get("/api/comparison/summary", params={"bank_id": "BANK_Z"}).status_code == 404


def test_bank_transaction_counts_are_not_double_counted(ready, client, db):
    sim = active(db).simulation_id
    body = client.get("/api/comparison/banks").json()
    cross = db.scalar(select(func.count()).where(Transaction.simulation_id == sim, Transaction.is_cross_bank.is_(True)))
    total = db.scalar(select(func.count()).where(Transaction.simulation_id == sim))
    assert body["totals"]["cross_bank_transactions"] == cross and body["totals"]["transactions"] == total
    runs = {r["bank_id"]: r for r in ready["bank_runs"]}
    for b in body["items"]:
        assert b["transactions_visible_to_bank"] == runs[b["bank_id"]]["visible_transactions"]
        assert b["transactions_visible_to_bank"] + b["transactions_not_visible_to_bank"] == total
        assert b["connected_bank_count"] == len(b["connected_banks"]) and b["bank_id"] not in b["connected_banks"]
    # Every cross-bank transfer is counted once under each of its two banks.
    assert sum(b["cross_bank_transactions"] for b in body["items"]) == 2 * cross


# ---------------------------------------------------------------- listing
def test_filters_sorting_and_pagination(ready, client):
    p1 = client.get("/api/comparison/accounts", params={"page_size": 25}).json()
    p2 = client.get("/api/comparison/accounts", params={"page_size": 25, "page": 2}).json()
    deltas = [i["risk_delta"] for i in p1["items"]]
    assert deltas == sorted(deltas, reverse=True) and p1["pages"] == -(-p1["total"] // 25)
    assert not {i["account_id"] for i in p1["items"]} & {i["account_id"] for i in p2["items"]}
    asc = client.get("/api/comparison/accounts", params={"sort": "risk_delta_asc", "page_size": 10}).json()
    assert [i["risk_delta"] for i in asc["items"]] == sorted(i["risk_delta"] for i in asc["items"])
    for sort, key in (("shared_score_desc", "shared"), ("single_bank_score_desc", "single_bank")):
        items = client.get("/api/comparison/accounts", params={"sort": sort, "page_size": 20}).json()["items"]
        scores = [i[key]["combined_score"] for i in items]
        assert scores == sorted(scores, reverse=True)
    by_id = client.get("/api/comparison/accounts", params={"sort": "account_id", "page_size": 20}).json()["items"]
    assert [i["account_id"] for i in by_id] == sorted(i["account_id"] for i in by_id)
    flt = client.get("/api/comparison/accounts", params={"bank_id": "BANK_B", "min_delta": 1, "max_delta": 30,
                                                         "page_size": 200}).json()
    assert all(i["bank_id"] == "BANK_B" and 1 <= i["risk_delta"] <= 30 for i in flt["items"])
    lvl = client.get("/api/comparison/accounts", params={"risk_level": "low", "single_bank_risk_level": "low",
                                                         "page_size": 50}).json()
    assert all(i["shared"]["risk_level"] == "low" == i["single_bank"]["risk_level"] for i in lvl["items"])
    fl = client.get("/api/comparison/accounts", params={"shared_flagged": True, "single_bank_flagged": False}).json()
    nf = client.get("/api/comparison/newly-flagged", params={"page_size": 200}).json()
    assert fl["total"] == nf["total"] and all(i["comparison_status"] == "NEWLY_FLAGGED" for i in nf["items"])
    shared_scores = [i["shared"]["combined_score"] for i in nf["items"]]
    assert shared_scores == sorted(shared_scores, reverse=True)
    st = client.get("/api/comparison/accounts", params={"status": "FLAGGED_IN_BOTH"}).json()
    assert all(i["comparison_status"] == "FLAGGED_IN_BOTH" for i in st["items"])
    one = p1["items"][0]
    found = client.get("/api/comparison/accounts", params={"account_id": one["account_id"]}).json()
    assert found["total"] == 1 and found["items"][0]["account_id"] == one["account_id"]
    for bad in ({"sort": "bogus"}, {"status": "MAYBE"}, {"page": 0}, {"page_size": 500}, {"min_delta": 200}):
        assert client.get("/api/comparison/accounts", params=bad).status_code == 422


# ---------------------------------------------------------------- account detail
def test_account_detail_by_id_and_pseudonym(ready, client):
    row = client.get("/api/comparison/newly-flagged", params={"page_size": 1}).json()["items"]
    row = row[0] if row else client.get("/api/comparison/accounts", params={"page_size": 1}).json()["items"][0]
    d = client.get(f"/api/comparison/accounts/{row['account_id']}").json()
    by_pseudo = client.get(f"/api/comparison/accounts/{row['pseudonymous_id']}").json()
    assert d["account_id"] == by_pseudo["account_id"] == row["account_id"]
    assert d["risk_delta"] == row["risk_delta"] and d["comparison_status"] == row["comparison_status"]
    e = d["explanation"]
    assert e["summary"] and e["metrics"]["risk_delta"] == pytest.approx(row["risk_delta"], abs=0.011)
    assert e["metrics"]["new_reason_codes"] == row["new_reason_codes"]
    assert [r["code"] for r in d["single_bank"]["reasons"]] and d["shared"]["components"]
    known = {"ADDITIONAL_CONNECTIONS_VISIBLE", "NEW_PATTERN_EVIDENCE", "PATTERN_EVIDENCE_WEAKER",
             "NETWORK_CONTEXT_CHANGED", "GRAPH_RISK_INCREASED", "GRAPH_RISK_DECREASED",
             "JOINED_SUSPICIOUS_COMMUNITY", "LEFT_SUSPICIOUS_COMMUNITY", "ANOMALY_BASELINE_CHANGED",
             "BEHAVIOUR_FEATURE_CHANGED", "RISK_REDUCED_WITH_CONTEXT", "NO_MATERIAL_CHANGE"}
    assert {c["code"] for c in e["codes"]} <= known
    for c in e["feature_changes"]:
        assert c["feature"] != "cluster_id" and c["single_bank"] != c["shared"]
    r = client.get("/api/comparison/accounts/AC0000000000")
    assert r.status_code == 404 and r.json()["error"]["code"] == "account_not_found"


# ---------------------------------------------------------------- network comparison
def check_network(net, depth, max_nodes, max_edges):
    left, right, diff = net["single_bank_graph"], net["shared_graph"], net["differences"]
    bank = net["bank_id"]
    for graph in (left, right):
        ids = {n["id"] for n in graph["nodes"]}
        assert all(e["source"] in ids and e["target"] in ids for e in graph["edges"])  # no dangling edges
        assert all(e["id"] == f"E-{e['source']}-{e['target']}" for e in graph["edges"])
        assert all(n["id"].startswith("PSN-") for n in graph["nodes"])
        assert all(n["hop"] <= depth for n in graph["nodes"])
        assert sum(n["is_center"] for n in graph["nodes"]) == 1
    assert len(right["nodes"]) <= max_nodes and len(right["edges"]) <= max_edges
    left_ids, right_ids = {n["id"] for n in left["nodes"]}, {n["id"] for n in right["nodes"]}
    assert left_ids <= right_ids and set(diff["common_node_ids"]) == left_ids
    assert set(diff["new_node_ids"]) == right_ids - left_ids - set(diff["limit_affected_node_ids"])
    left_edges = {e["id"]: e for e in left["edges"]}
    right_edges = {e["id"]: e for e in right["edges"]}
    assert set(left_edges) <= set(right_edges) and not set(diff["new_edge_ids"]) & set(left_edges)
    for eid, e in left_edges.items():  # common edges carry identical totals in both graphs
        assert (e["total_amount"], e["transaction_count"]) == (right_edges[eid]["total_amount"],
                                                               right_edges[eid]["transaction_count"])
    left_bank = {n["id"]: n["bank_id"] for n in left["nodes"]}
    right_bank = {n["id"]: n["bank_id"] for n in right["nodes"]}
    for e in left["edges"]:  # the bank's graph only holds transfers the bank can see
        assert bank in (left_bank[e["source"]], left_bank[e["target"]])
    for e in right["edges"]:
        if e["visibility"] == "shared_only":
            assert bank not in (right_bank[e["source"]], right_bank[e["target"]]) and e["newly_visible"]
    for n in left["nodes"]:
        if n["visibility_status"] == "external_counterparty":
            assert n["account_id"] is None and n["account_type"] is None and n["risk_score"] is None
            assert n["cluster_id"] is None and n["flagged"] is None
        else:
            assert n["bank_id"] == bank
    assert "1" not in diff["new_nodes_by_hop"]  # direct counterparties are visible to the own bank
    assert not set(diff["new_node_ids"]) & set(diff["limit_affected_node_ids"])


def test_network_comparison_depths_and_limits(ready, client):
    row = client.get("/api/comparison/accounts", params={"sort": "graph_delta_desc", "page_size": 1}).json()["items"][0]
    for depth in (1, 2, 3):
        net = client.get(f"/api/comparison/accounts/{row['account_id']}/network", params={"depth": depth}).json()
        assert net["depth"] == depth and net["center_id"] == row["pseudonymous_id"]
        check_network(net, depth, 80, 200)
    small = client.get(f"/api/comparison/accounts/{row['account_id']}/network",
                       params={"depth": 2, "max_nodes": 6, "max_edges": 5}).json()
    check_network(small, 2, 6, 5)
    assert small["shared_graph"]["truncated"]
    full = client.get(f"/api/comparison/accounts/{row['account_id']}/network", params={"depth": 2}).json()
    # Full-neighbourhood difference does not depend on the display limits.
    assert small["differences"]["additional_connections"] == full["differences"]["additional_connections"]
    for bad in ({"depth": 0}, {"depth": 4}, {"max_nodes": 1}, {"max_edges": 0}):
        assert client.get(f"/api/comparison/accounts/{row['account_id']}/network", params=bad).status_code == 422
    assert client.get("/api/comparison/accounts/AC0000000000/network").status_code == 404


def test_network_for_several_accounts(ready, client):
    for status in ("NEWLY_FLAGGED", "UNFLAGGED_IN_BOTH", "FLAGGED_IN_BOTH"):
        items = client.get("/api/comparison/accounts", params={"status": status, "page_size": 2}).json()["items"]
        for it in items:
            net = client.get(f"/api/comparison/accounts/{it['account_id']}/network").json()
            check_network(net, 2, 80, 200)
            centre = next(n for n in net["shared_graph"]["nodes"] if n["is_center"])
            assert centre["comparison_status"] == status and centre["risk_delta"] == it["risk_delta"]


# ---------------------------------------------------------------- clusters
def test_cluster_comparison(ready, client, db):
    body = client.get("/api/comparison/clusters").json()
    s = body["summary"]
    assert s["shared_suspicious_clusters"] == len(body["shared_clusters"])
    assert s["single_bank_suspicious_clusters"] == len(body["single_bank_clusters"])
    summary = client.get("/api/comparison/summary").json()["clusters"]
    assert summary["shared_suspicious_clusters"] == s["shared_suspicious_clusters"]
    assert summary["cross_bank_suspicious_clusters"] == s["cross_bank_suspicious_clusters"]
    for c in body["shared_clusters"]:
        assert "not a verified fraud ring" in c["label"] and c["supporting_evidence"]["rule"]
        assert c["suspicious_member_count"] >= 2 and c["member_count"] >= c["suspicious_member_count"]
        assert c["merged"] == (len(c["significant_single_bank_groups"]) >= 2)
        for r in c["related_single_bank_clusters"]:
            assert re.fullmatch(r"BANK_[A-Z]/CL-\d{3}", r["group"]) and 0 < r["jaccard"] <= 1
            assert r["significant"] == (r["jaccard"] >= 0.3)
        assert sum(r["overlap"] for r in c["related_single_bank_clusters"]) <= c["member_count"]
    for c in body["single_bank_clusters"]:
        assert c["group"].startswith(c["bank_id"] + "/") and c["comparison_status"] in (
            "matched", "fragmented", "not_suspicious_in_shared_view")
    if body["shared_clusters"]:
        cid = body["shared_clusters"][0]["cluster_id"]
        d = client.get(f"/api/comparison/clusters/{cid}").json()
        ids = {n["id"] for n in d["nodes"]}
        assert len(d["nodes"]) == d["member_count"]
        assert all(e["source"] in ids and e["target"] in ids for e in d["edges"])
        assert sum(b["members"] for b in d["bank_breakdown"]) == d["member_count"]
        assert sum(e["connects_separate_groups"] for e in d["edges"]) <= d["newly_visible_connections"]
    assert client.get("/api/comparison/clusters/CL-999").status_code == 404
    bank = client.get("/api/comparison/clusters", params={"bank_id": "BANK_A"}).json()
    assert all("BANK_A" in c["suspicious_member_banks"] for c in bank["shared_clusters"])
    assert all(c["bank_id"] == "BANK_A" for c in bank["single_bank_clusters"])


def test_large_non_suspicious_communities_are_not_listed(ready, client, db):
    """Big, busy communities (merchants, payroll) without supporting evidence never appear."""
    listed = {c["cluster_id"] for c in client.get("/api/comparison/clusters").json()["shared_clusters"]}
    from app.database.models import AccountRiskScore, DetectedCluster  # noqa: PLC0415

    shared_run = ready["shared_run"]["run_id"]
    sizes = db.execute(select(AccountRiskScore.cluster_id, func.count()).where(AccountRiskScore.run_id == shared_run)
                       .group_by(AccountRiskScore.cluster_id).order_by(func.count().desc())).all()
    suspicious = set(db.scalars(select(DetectedCluster.cluster_id).where(
        DetectedCluster.run_id == shared_run, DetectedCluster.is_suspicious.is_(True))))
    big_plain = [cid for cid, n in sizes if n >= 20 and cid not in suspicious]
    assert big_plain, "expected at least one large community without supporting evidence"
    assert not set(big_plain) & listed and listed == suspicious


# ---------------------------------------------------------------- highlights
def test_highlights_are_real_examples(ready, client):
    body = client.get("/api/comparison/highlights").json()
    assert "ground-truth" in body["selection_note"]
    types = {h["type"] for h in body["items"]}
    assert types <= {"largest_graph_score_increase", "largest_risk_increase", "largest_risk_reduction",
                     "most_new_connections", "newly_flagged", "multi_bank_suspicious_community"}
    for h in body["items"]:
        if h["account_id"]:
            d = client.get(f"/api/comparison/accounts/{h['account_id']}").json()
            assert d["risk_delta"] == h["risk_delta"]
        if h["type"] == "newly_flagged":
            assert h["comparison_status"] == "NEWLY_FLAGGED"
        if h["type"] == "largest_risk_reduction":
            assert h["value"] <= -1
    none = client.get("/api/comparison/highlights", params={"threshold": 100}).json()
    assert "newly_flagged" not in {h["type"] for h in none["items"]}


# ---------------------------------------------------------------- integrity
def test_comparison_code_never_reads_ground_truth():
    banned = {"GroundTruth", "ground_truth", "is_mule", "ring_id", "pattern_type", "mule_percentage"}
    for name in COMPARISON_MODULES:
        tree = ast.parse((SERVICES / name).read_text(encoding="utf-8"))
        found = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        found |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        found |= {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
        found |= {a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
        assert not banned & found, f"{name}: {banned & found}"


def test_results_unchanged_when_labels_change(ready, client, db):
    def snapshot():
        comparison_cache.clear()
        s = client.get("/api/comparison/summary").json()
        # The evaluation block is MEANT to follow the labels (Phase 4); everything else must not.
        s = {k: v for k, v in s.items() if k not in ("evaluation", "verified_additional_detections")}
        a = client.get("/api/comparison/accounts", params={"page_size": 50}).json()["items"]
        c = client.get("/api/comparison/clusters").json()["summary"]
        h = client.get("/api/comparison/highlights").json()["items"]
        return s, a, c, h

    sim = active(db).simulation_id
    before = snapshot()
    flip = update(GroundTruth).where(GroundTruth.simulation_id == sim).values(is_mule=~GroundTruth.is_mule)
    db.execute(flip)
    db.commit()
    try:
        after = snapshot()
    finally:
        db.execute(flip)  # flipping twice restores the labels
        db.commit()
        comparison_cache.clear()
    assert before == after


def test_no_ground_truth_in_responses(ready, client):
    row = client.get("/api/comparison/accounts", params={"page_size": 1}).json()["items"][0]["account_id"]
    clusters = client.get("/api/comparison/clusters").json()["shared_clusters"]
    urls = ["/api/comparison/status", "/api/comparison/summary", "/api/comparison/accounts",
            "/api/comparison/newly-flagged", "/api/comparison/banks", "/api/comparison/highlights",
            "/api/comparison/clusters", f"/api/comparison/accounts/{row}", f"/api/comparison/accounts/{row}/network"]
    if clusters:
        urls.append(f"/api/comparison/clusters/{clusters[0]['cluster_id']}")
    for url in urls:
        text = client.get(url).text.lower()
        for word in ("is_mule", "ring_id", "ground_truth", "pattern_type", "\"mule\""):
            assert word not in text, (url, word)


def test_missing_bank_run_gives_insufficient_data_not_zero(ready, client, db):
    run_id = next(r["run_id"] for r in ready["bank_runs"] if r["bank_id"] == "BANK_B")
    db.execute(update(DetectionRun).where(DetectionRun.run_id == run_id).values(status="failed"))
    db.commit()
    comparison_cache.clear()
    try:
        st = client.get("/api/comparison/status").json()
        assert st["readiness"] == "partial" and st["comparison_available"]
        assert [i["scope"] for i in st["incompatible_runs"]] == ["bank:BANK_B"]
        s = client.get("/api/comparison/summary").json()
        n_b = next(e["accounts"] for e in ready["eligibility"] if e["bank_id"] == "BANK_B")
        assert s["insufficient_data_accounts"] == n_b and s["compared_accounts"] == s["eligible_accounts"] - n_b
        items = client.get("/api/comparison/accounts", params={"bank_id": "BANK_B", "page_size": 20}).json()["items"]
        for it in items:
            assert it["comparison_status"] == "INSUFFICIENT_DATA" and it["risk_delta"] is None
            assert it["single_bank"]["available"] is False and it["single_bank"]["combined_score"] is None
        net = client.get(f"/api/comparison/accounts/{items[0]['account_id']}/network")
        assert net.status_code == 409
    finally:
        db.execute(update(DetectionRun).where(DetectionRun.run_id == run_id).values(status="completed"))
        db.commit()
        comparison_cache.clear()
    assert client.get("/api/comparison/status").json()["readiness"] == "ready"


def test_no_results_returns_409(ready, client, db):
    batch_id = ready["results_batch_id"]
    db.execute(update(DetectionBatch).where(DetectionBatch.batch_id == batch_id).values(is_current=False))
    db.commit()
    comparison_cache.clear()
    try:
        st = client.get("/api/comparison/status").json()
        assert not st["comparison_available"] and st["readiness"] != "ready"
        for url in ("/api/comparison/summary", "/api/comparison/accounts", "/api/comparison/banks",
                    "/api/comparison/clusters", "/api/comparison/highlights"):
            r = client.get(url)
            assert r.status_code == 409 and r.json()["error"]["code"] == "comparison_not_available"
    finally:
        db.execute(update(DetectionBatch).where(DetectionBatch.batch_id == batch_id).values(is_current=True))
        db.commit()
        comparison_cache.clear()


def test_rerun_keeps_serving_and_refreshes(ready, client):
    before = client.get("/api/comparison/summary").json()
    run = client.post("/api/detection/run").json()
    during = client.get("/api/comparison/status").json()
    assert during["comparison_available"] and during["results_batch_id"] == before["scope"]["batch_id"]
    if client.get("/api/detection/status").json()["status"] in ("queued", "running"):
        assert during["newer_detection_in_progress"]
    assert wait_for_detection(client)["status"] == "completed"
    after = client.get("/api/comparison/summary").json()
    assert after["scope"]["batch_id"] == run["batch_id"] != before["scope"]["batch_id"]
    strip = lambda s: {k: v for k, v in s.items() if k != "scope"}  # noqa: E731
    assert strip(after) == strip(before)  # same data, same configuration: identical comparison
