"""Application settings, read from environment variables (prefix FIN06_) or a .env file."""

from datetime import datetime
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = BACKEND_DIR / "data" / "fin06.db"

APP_NAME = "SENTRY Cross-Bank Mule Network Detection (SIMULATION)"
APP_VERSION = "0.1.0"
CURRENCY = "INR"
AMOUNT_UNIT = "paise"

# Fictional observable account types. "mule" is never one of them.
ACCOUNT_TYPES = ("individual", "merchant", "payroll", "remittance")
PATTERN_CODES = ("GAT", "DMR", "RBF", "CAL", "AEV", "CBL")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="FIN06_",
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = f"sqlite:///{DEFAULT_DB_PATH.as_posix()}"
    # Secret key for HMAC-SHA256 pseudonymous IDs. Override it in .env.
    pseudonym_secret: str = "dev-only-change-me"
    # Fixed simulation start date, so data never depends on the system clock.
    simulation_reference_date: datetime = datetime(2026, 1, 1)
    auto_generate_on_startup: bool = True
    # Older inactive simulations beyond this number are deleted after a new one is activated.
    keep_inactive_simulations: int = 2
    # Phase 2 detection
    detection_threshold: float = 70.0  # flagging only; stored scores never depend on it
    detection_auto_run: bool = True  # run detection after each new simulation and on first start
    keep_detection_batches: int = 2  # completed batches kept per simulation
    # Phase 5 human review. A server-configured, simulated analyst identity: not authentication.
    # Clients cannot choose who they act as; a real login would replace app/core/identity.py.
    review_analyst_id: str = "ANALYST-001"
    review_analyst_name: str = "Analyst 01"
    review_analyst_role: str = "Fraud Investigator"
    cors_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]
    # Optional regular expression for more allowed origins, for example Vercel preview URLs:
    # FIN06_CORS_ORIGIN_REGEX=https://sentry-[a-z0-9-]+\.vercel\.app
    cors_origin_regex: str | None = None
    # Public demo deployment. Lowers the largest dataset a visitor can generate and adds a
    # pause between generations, so one visitor cannot exhaust a small free server.
    # Detection, scoring and evaluation are unchanged.
    demo_mode: bool = False
    demo_max_accounts: int = 5_000
    demo_max_transactions: int = 60_000
    demo_generation_cooldown_seconds: int = 30


@lru_cache
def get_settings() -> Settings:
    return Settings()
