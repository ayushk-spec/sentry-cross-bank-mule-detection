"""Investigator identity for the human review module (Phase 5).

SIMULATED IDENTITY - NOT AUTHENTICATION. Every review action is attributed to one analyst
configured on the server (FIN06_REVIEW_ANALYST_ID / _NAME / _ROLE, default ANALYST-001).
Request bodies have no analyst field, so a client cannot act as another investigator, but
anyone who can reach the API acts as this analyst.

To add real authentication later, replace get_current_analyst() with a dependency that
resolves the logged-in user to a row of the analysts table. Routes and services already
receive the analyst through this one dependency, and every stored record references
analysts.analyst_id, so nothing else needs to change.
"""

from dataclasses import dataclass

from app.core.config import get_settings


@dataclass(frozen=True)
class Analyst:
    analyst_id: str
    display_name: str
    role: str
    is_system: bool = False


# Actor for automatic events, e.g. cases opened when detection completes.
SYSTEM_ANALYST = Analyst("SYSTEM", "SENTRY detection pipeline", "System", is_system=True)


def configured_analyst() -> Analyst:
    s = get_settings()
    return Analyst(s.review_analyst_id, s.review_analyst_name, s.review_analyst_role)


def get_current_analyst() -> Analyst:
    """FastAPI dependency: the analyst performing the request."""
    return configured_analyst()
