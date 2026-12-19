"""Simulation configuration and metadata schemas."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

PatternCode = Literal["GAT", "DMR", "RBF", "CAL", "AEV", "CBL"]
ALL_PATTERNS: list[PatternCode] = ["GAT", "DMR", "RBF", "CAL", "AEV", "CBL"]


class SimulationConfig(BaseModel):
    """Input for POST /api/simulation/generate. All fields are optional and default to
    the standard hackathon dataset."""

    model_config = ConfigDict(extra="forbid")

    seed: int = Field(42, ge=0, le=2**32 - 1)
    bank_count: int = Field(5, ge=2, le=20)
    account_count: int = Field(2000, ge=20, le=50_000)
    transaction_count: int = Field(30_000, ge=100, le=500_000)
    mule_percentage: float = Field(5.0, ge=0, le=50)
    simulation_days: int = Field(90, ge=30, le=730)
    enabled_patterns: list[PatternCode] = Field(default_factory=lambda: list(ALL_PATTERNS))

    @field_validator("enabled_patterns")
    @classmethod
    def _unique_patterns(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("enabled_patterns must not contain duplicates")
        return value


class SimulationMeta(BaseModel):
    simulation_id: str
    simulation_mode: bool = True
    seed: int
    bank_count: int
    account_count: int
    transaction_count: int
    mule_percentage: float
    simulation_days: int
    enabled_patterns: list[str]
    reference_date: datetime
    period_start: datetime
    period_end: datetime
    currency: str
    amount_unit: str
    created_at: datetime
    is_active: bool


class GenerateResponse(SimulationMeta):
    generation_duration_seconds: float
