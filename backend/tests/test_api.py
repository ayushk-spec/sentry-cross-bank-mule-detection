"""API tests against the default dataset generated at startup in the isolated test DB."""

import pandas as pd
from sqlalchemy import func, or_, select

from app.core.security import pseudonymize
from app.database.models import Account, Transaction
from app.schemas.transaction import VisibilityMode
from app.services.data_access import load_transactions_frame
from tests.conftest import TEST_SECRET

FORBIDDEN_KEYS = {
    "is_mule",
    "fraud_label",
    "planted_pattern",
    "true_ring_id",
    "ground_truth_class",
    "pattern_type",
    "ring_id",
}


def _keys(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from _keys(v)
    elif isinstance(obj, list):
        for item in obj:
            yield from _keys(item)


def _sim_id(client):
    return client.get("/api/simulation/current").json()["simulation_id"]


def test_health(client):
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert body["active_simulation_id"]


def test_current_simulation_is_default(client):
    body = client.get("/api/simulation/current").json()
    assert body["seed"] == 42
    assert body["bank_count"] == 5
    assert body["account_count"] == 2000
    assert body["transaction_count"] == 30_000
    assert body["simulation_days"] == 90
    assert body["enabled_patterns"] == ["GAT", "DMR", "RBF", "CAL", "AEV", "CBL"]
    assert body["currency"] == "INR"


def test_overview_matches_database(client, db):
    body = client.get("/api/overview").json()
    sim = body["simulation_id"]
    frame = load_transactions_frame(db, sim)
    assert body["simulation_mode"] is True
    assert body["total_accounts"] == db.scalar(
        select(func.count()).where(Account.simulation_id == sim)
    )
    assert body["total_transactions"] == len(frame) == 30_000
    assert body["total_banks"] == 5
    assert body["total_transaction_volume"] == int(frame["amount"].sum())
    assert body["cross_bank_transactions"] == int(frame["is_cross_bank"].sum())
    assert body["cross_bank_percentage"] == round(frame["is_cross_bank"].mean() * 100, 2)
    # Evaluation fields (Phase 4) are null until detection results exist; values are covered in
    # test_evaluation_api.py, detection fields in test_detection_api.py.
    fields = ("rings_detected", "verified_rings_detected", "precision", "recall", "f1_score",
              "false_positive_count", "false_negative_count", "rings_missed", "verified_rings_missed")
    if not body["evaluation_available"]:
        for field in fields:
            assert body[field] is None
    assert body["detection_status"] in {"not_run", "queued", "running", "completed", "failed"}


def test_activity_sums_to_totals(client):
    overview = client.get("/api/overview").json()
    days = client.get("/api/overview/activity").json()["days"]
    assert len(days) == 90
    assert sum(d["transaction_count"] for d in days) == overview["total_transactions"]
    assert sum(d["transaction_volume"] for d in days) == overview["total_transaction_volume"]


def test_banks(client):
    banks = client.get("/api/banks").json()
    assert [b["bank_name"] for b in banks] == ["Bank A", "Bank B", "Bank C", "Bank D", "Bank E"]
    assert sum(b["account_count"] for b in banks) == 2000
    assert sum(b["outgoing_transactions"] for b in banks) == 30_000
    assert sum(b["incoming_transactions"] for b in banks) == 30_000


def test_accounts_pagination_and_filters(client):
    page = client.get("/api/accounts", params={"page": 2, "page_size": 25}).json()
    assert page["total"] == 2000 and page["pages"] == 80 and len(page["items"]) == 25

    bank = client.get("/api/accounts", params={"bank_id": "BANK_B", "page_size": 200}).json()
    assert bank["items"] and all(a["bank_id"] == "BANK_B" for a in bank["items"])

    merchants = client.get("/api/accounts", params={"account_type": "merchant"}).json()
    assert merchants["total"] == 180

    target = page["items"][0]["account_id"]
    found = client.get("/api/accounts", params={"search": target[:9]}).json()
    assert any(a["account_id"] == target for a in found["items"])

    assert client.get("/api/accounts", params={"page_size": 0}).status_code == 422
    assert client.get("/api/accounts", params={"account_type": "mule"}).status_code == 422


def test_account_detail(client, db):
    account_id = client.get("/api/accounts", params={"page_size": 1}).json()["items"][0]["account_id"]
    body = client.get(f"/api/accounts/{account_id}").json()
    sim = _sim_id(client)
    incoming = db.scalar(
        select(func.count()).where(
            Transaction.simulation_id == sim, Transaction.receiver_account_id == account_id
        )
    )
    assert body["stats"]["incoming_count"] == incoming
    missing = client.get("/api/accounts/NOPE")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "account_not_found"


def test_transaction_filters(client):
    params = {"date_from": "2026-02-01", "date_to": "2026-02-03", "page_size": 500}
    body = client.get("/api/transactions", params=params).json()
    assert body["total"] > 0
    assert all("2026-02-01" <= t["timestamp"][:10] <= "2026-02-03" for t in body["items"])

    body = client.get(
        "/api/transactions", params={"amount_min": 100_000, "amount_max": 500_000, "page_size": 500}
    ).json()
    assert all(100_000 <= t["amount"] <= 500_000 for t in body["items"])

    body = client.get("/api/transactions", params={"cross_bank_only": True, "page_size": 500}).json()
    assert body["total"] == client.get("/api/overview").json()["cross_bank_transactions"]
    assert all(t["is_cross_bank"] for t in body["items"])

    desc = client.get("/api/transactions", params={"sort": "desc", "page_size": 5}).json()["items"]
    assert [t["timestamp"] for t in desc] == sorted((t["timestamp"] for t in desc), reverse=True)

    account = desc[0]["sender_id"]
    mine = client.get("/api/transactions", params={"account_id": account, "page_size": 500}).json()
    assert all(account in (t["sender_id"], t["receiver_id"]) for t in mine["items"])

    bad = client.get("/api/transactions", params={"date_from": "2026-03-01", "date_to": "2026-02-01"})
    assert bad.status_code == 422
    assert client.get("/api/transactions", params={"bank_id": "BANK_Z"}).status_code == 404


def test_no_ground_truth_in_public_responses(client):
    account_id = client.get("/api/accounts", params={"page_size": 1}).json()["items"][0]["account_id"]
    urls = [
        "/api/health",
        "/api/simulation/current",
        "/api/overview",
        "/api/overview/activity",
        "/api/banks",
        "/api/accounts?page_size=200",
        f"/api/accounts/{account_id}",
        "/api/transactions?page_size=500",
        "/api/transactions?visibility_mode=shared&page_size=500",
        "/api/transactions?visibility_mode=single_bank&bank_id=BANK_A&page_size=500",
    ]
    for url in urls:
        body = client.get(url).json()
        assert not (set(_keys(body)) & FORBIDDEN_KEYS), url
    schema = client.get("/openapi.json").json()
    assert not (set(_keys(schema.get("components", {}))) & FORBIDDEN_KEYS)
    assert not any("ground" in path or "truth" in path for path in schema["paths"])
    types = {
        a["account_type"]
        for a in client.get("/api/accounts", params={"page_size": 200}).json()["items"]
    }
    assert "mule" not in types


def test_single_bank_visibility(client, db):
    sim = _sim_id(client)
    body = client.get(
        "/api/transactions",
        params={"visibility_mode": "single_bank", "bank_id": "BANK_A", "page_size": 500},
    ).json()
    involving = db.scalar(
        select(func.count()).where(
            Transaction.simulation_id == sim,
            or_(Transaction.sender_bank_id == "BANK_A", Transaction.receiver_bank_id == "BANK_A"),
        )
    )
    assert body["total"] == involving < 30_000
    assert body["viewer_bank_id"] == "BANK_A"
    assert all("BANK_A" in (t["sender_bank_id"], t["receiver_bank_id"]) for t in body["items"])

    frame = load_transactions_frame(db, sim, VisibilityMode.single_bank, "BANK_A")
    assert len(frame) == involving
    unrelated = ~((frame.sender_bank_id == "BANK_A") | (frame.receiver_bank_id == "BANK_A"))
    assert not unrelated.any()
    # Both directions of cross-bank traffic are visible.
    assert ((frame.sender_bank_id == "BANK_A") & frame.is_cross_bank).any()
    assert ((frame.receiver_bank_id == "BANK_A") & frame.is_cross_bank).any()

    # An external account's transactions with other banks stay hidden.
    external = frame.loc[frame.sender_bank_id != "BANK_A", "sender"].iloc[0]
    seen = client.get(
        "/api/transactions",
        params={"visibility_mode": "single_bank", "bank_id": "BANK_A", "account_id": external,
                "page_size": 500},
    ).json()
    full = client.get("/api/transactions", params={"account_id": external, "page_size": 500}).json()
    assert seen["total"] < full["total"]

    assert client.get(
        "/api/transactions", params={"visibility_mode": "single_bank"}
    ).status_code == 422


def test_shared_view_consistency(client, db):
    sim = _sim_id(client)
    raw = client.get("/api/transactions", params={"page_size": 300}).json()
    shared = client.get(
        "/api/transactions", params={"visibility_mode": "shared", "page_size": 300}
    ).json()
    assert shared["total"] == raw["total"] == 30_000
    assert shared["identifier_type"] == "pseudonymous_id"
    mapping = {}
    for r, s in zip(raw["items"], shared["items"]):
        assert r["transaction_id"] == s["transaction_id"]
        assert s["sender_id"] == pseudonymize(r["sender_id"], TEST_SECRET)
        assert s["receiver_id"] == pseudonymize(r["receiver_id"], TEST_SECRET)
        for a, p in ((r["sender_id"], s["sender_id"]), (r["receiver_id"], s["receiver_id"])):
            assert mapping.setdefault(a, p) == p  # same account, same pseudonym
            assert not p.startswith("AC")
    assert len(set(mapping.values())) == len(mapping)  # distinct accounts, distinct pseudonyms

    pseudo = shared["items"][0]["sender_id"]
    filtered = client.get(
        "/api/transactions",
        params={"visibility_mode": "shared", "account_id": pseudo, "page_size": 500},
    ).json()
    assert filtered["total"] > 0
    assert all(pseudo in (t["sender_id"], t["receiver_id"]) for t in filtered["items"])

    frame = load_transactions_frame(db, sim, VisibilityMode.shared)
    assert len(frame) == 30_000
    assert frame["sender"].str.startswith("PSN-").all()


def test_error_shape_for_validation(client):
    response = client.get("/api/transactions", params={"page": 0})
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error" and error["details"]


def test_cors_allows_local_frontend(client):
    response = client.get("/api/health", headers={"Origin": "http://localhost:5173"})
    assert response.headers.get("access-control-allow-origin") == "http://localhost:5173"
    response = client.get("/api/health", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in response.headers


def test_dataframe_loader_columns(client, db):
    frame = load_transactions_frame(db, _sim_id(client))
    assert isinstance(frame, pd.DataFrame)
    assert {"sender", "receiver", "amount", "timestamp", "is_cross_bank"} <= set(frame.columns)
    assert frame["timestamp"].is_monotonic_increasing
