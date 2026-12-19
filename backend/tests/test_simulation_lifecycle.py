"""Generation through the API, activation, persistence across restarts, pruning.
Runs after test_api.py (alphabetical order), because it changes the active simulation."""

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.database.models import GroundTruth, Simulation, Transaction
from app.main import app

CUSTOM = {
    "seed": 123,
    "bank_count": 3,
    "account_count": 500,
    "transaction_count": 6000,
    "mule_percentage": 6,
    "simulation_days": 60,
    "enabled_patterns": ["GAT", "CAL", "CBL"],
}


def test_invalid_configuration_rejected_and_active_unchanged(client):
    before = client.get("/api/simulation/current").json()["simulation_id"]

    response = client.post("/api/simulation/generate", json={"account_count": 100})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_configuration"

    for bad in (
        {"bank_count": 21},
        {"account_count": 19},
        {"account_count": 50001},
        {"transaction_count": 500001},
        {"transaction_count": 99},
        {"mule_percentage": 51},
        {"simulation_days": 29},
        {"simulation_days": 731},
        {"bank_count": 1},
        {"enabled_patterns": ["XYZ"]},
        {"enabled_patterns": ["GAT", "GAT"]},
        {"mule_percentage": -1},
        {"unknown_field": 1},
    ):
        response = client.post("/api/simulation/generate", json=bad)
        assert response.status_code == 422, bad
        assert response.json()["error"]["code"] == "validation_error"

    assert client.get("/api/simulation/current").json()["simulation_id"] == before


def test_generate_custom_dataset(client, db):
    before = client.get("/api/simulation/current").json()["simulation_id"]
    response = client.post("/api/simulation/generate", json=CUSTOM)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["simulation_id"] != before
    assert body["is_active"] is True
    assert body["generation_duration_seconds"] > 0
    assert body["account_count"] == 500 and body["transaction_count"] == 6000

    overview = client.get("/api/overview").json()
    assert overview["simulation_id"] == body["simulation_id"]
    assert overview["total_accounts"] == 500
    assert overview["total_transactions"] == 6000
    assert overview["total_banks"] == 3
    assert len(client.get("/api/overview/activity").json()["days"]) == 60

    active = db.scalars(select(Simulation).where(Simulation.is_active.is_(True))).all()
    assert [s.simulation_id for s in active] == [body["simulation_id"]]
    patterns = set(
        db.scalars(
            select(GroundTruth.pattern_type).where(
                GroundTruth.simulation_id == body["simulation_id"], GroundTruth.is_mule.is_(True)
            )
        ).all()
    )
    assert patterns == {"GAT", "CAL", "CBL"}


def test_comparison_follows_new_simulation(client):
    """After regeneration the comparison serves only the new simulation's results."""
    from tests.conftest import wait_for_detection  # noqa: PLC0415

    current = client.get("/api/simulation/current").json()["simulation_id"]
    status = client.get("/api/comparison/status").json()
    assert status["simulation_id"] == current
    if not status["comparison_available"]:  # detection for the new simulation still running
        assert status["readiness"] == "detection_running"
        assert client.get("/api/comparison/summary").status_code == 409
    assert wait_for_detection(client)["status"] == "completed"
    summary = client.get("/api/comparison/summary").json()
    assert summary["scope"]["simulation_id"] == current and summary["eligible_accounts"] == 500
    assert len(client.get("/api/comparison/banks").json()["items"]) == 3
    old = client.get("/api/comparison/summary", params={"simulation_id": "0" * 32})
    assert old.status_code == 409


def test_empty_body_generates_default(client):
    response = client.post("/api/simulation/generate")
    assert response.status_code == 200
    assert response.json()["account_count"] == 2000


def test_persistence_across_restart(client, db):
    current = client.get("/api/simulation/current").json()["simulation_id"]
    count = db.scalar(select(func.count()).where(Transaction.simulation_id == current))
    with TestClient(app) as restarted:  # runs startup again: must not regenerate
        assert restarted.get("/api/simulation/current").json()["simulation_id"] == current
        assert restarted.get("/api/overview").json()["total_transactions"] == count


def test_old_simulations_pruned(db):
    # Settings keep 2 inactive simulations besides the active one.
    total = db.scalar(select(func.count()).select_from(Simulation))
    assert total <= 3
