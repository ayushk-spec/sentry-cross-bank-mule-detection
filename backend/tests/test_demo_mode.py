"""Public demo mode: smaller generator limits and a pause between generations.

Demo rules are checked before any data is generated, so these tests are fast and leave
the shared test database unchanged.
"""

import time

import pytest

from app.core.config import Settings
from app.core.errors import AppError
from app.schemas.simulation import SimulationConfig
from app.services import simulation_service


def demo_settings(**overrides) -> Settings:
    values = {"demo_mode": True, "demo_max_accounts": 5_000, "demo_max_transactions": 60_000,
              "demo_generation_cooldown_seconds": 30}
    values.update(overrides)
    return Settings(**values)


def test_health_reports_full_limits_outside_demo_mode(client):
    body = client.get("/api/health").json()
    assert body["demo_mode"] is False
    limits = body["generation_limits"]
    assert limits["bank_count"] == {"min": 2, "max": 20}
    assert limits["account_count"] == {"min": 20, "max": 50_000}
    assert limits["transaction_count"] == {"min": 100, "max": 500_000}
    assert limits["mule_percentage"] == {"min": 0, "max": 50}
    assert limits["simulation_days"] == {"min": 30, "max": 730}


def test_demo_limits_lower_only_accounts_and_transactions():
    full = simulation_service.generation_limits(Settings())
    demo = simulation_service.generation_limits(demo_settings())
    assert demo["account_count"] == {"min": 20, "max": 5_000}
    assert demo["transaction_count"] == {"min": 100, "max": 60_000}
    for field in ("bank_count", "mule_percentage", "simulation_days", "seed"):
        assert demo[field] == full[field]


@pytest.mark.parametrize("config", [
    SimulationConfig(account_count=5_001),
    SimulationConfig(account_count=4_000, transaction_count=60_001),
])
def test_demo_rejects_large_datasets(db, config):
    with pytest.raises(AppError) as error:
        simulation_service.create_simulation(db, config, demo_settings())
    assert error.value.status_code == 422
    assert error.value.code == "demo_limit_exceeded"
    assert "5,000 accounts" in error.value.message


def test_demo_cooldown_between_generations(db, monkeypatch):
    monkeypatch.setattr(simulation_service, "_last_generation", time.monotonic())
    with pytest.raises(AppError) as error:
        simulation_service.create_simulation(db, SimulationConfig(), demo_settings())
    assert error.value.status_code == 429
    assert error.value.code == "generation_cooldown"
    assert 0 < error.value.details["retry_after_seconds"] <= 30


def test_large_dataset_still_allowed_outside_demo_mode():
    # The demo rules are skipped entirely when demo mode is off.
    simulation_service._check_demo_rules(SimulationConfig(account_count=50_000, transaction_count=500_000), Settings())


def test_generation_lock_released_after_demo_rejection(db):
    with pytest.raises(AppError):
        simulation_service.create_simulation(db, SimulationConfig(account_count=10_000), demo_settings())
    assert simulation_service._generation_lock.acquire(blocking=False)
    simulation_service._generation_lock.release()


def test_cors_origin_regex_setting():
    settings = Settings(cors_origin_regex=r"https://sentry-[a-z0-9-]+\.vercel\.app")
    assert settings.cors_origin_regex == r"https://sentry-[a-z0-9-]+\.vercel\.app"
    assert Settings().cors_origin_regex is None


def test_startup_generation_does_not_start_the_cooldown(monkeypatch):
    """The startup dataset skips the demo limits and leaves the cooldown unset."""
    calls = []

    def stop_before_generating(*args, **kwargs):
        calls.append(args)
        raise RuntimeError("stop")

    monkeypatch.setattr(simulation_service, "_last_generation", None)
    monkeypatch.setattr(simulation_service, "generate_dataset", stop_before_generating)
    with pytest.raises(RuntimeError):
        simulation_service.create_simulation(
            None, SimulationConfig(account_count=10_000), demo_settings(), by_visitor=False
        )
    assert calls
    assert simulation_service._last_generation is None
