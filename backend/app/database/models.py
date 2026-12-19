"""Database models.

Every table carries simulation_id, so several datasets can be stored side by side and
one of them is marked active. Amounts are integer paise.

GroundTruth holds the planted labels. It is written only by the generator service and
must never be read by detection engines or exposed by public API routes.
"""

from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Simulation(Base):
    __tablename__ = "simulations"

    simulation_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    seed: Mapped[int] = mapped_column(BigInteger, nullable=False)
    bank_count: Mapped[int] = mapped_column(Integer, nullable=False)
    account_count: Mapped[int] = mapped_column(Integer, nullable=False)
    transaction_count: Mapped[int] = mapped_column(Integer, nullable=False)
    mule_percentage: Mapped[float] = mapped_column(Float, nullable=False)
    simulation_days: Mapped[int] = mapped_column(Integer, nullable=False)
    configuration: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    __table_args__ = (
        # At most one active simulation.
        Index(
            "uq_simulations_single_active",
            "is_active",
            unique=True,
            sqlite_where=text("is_active = 1"),
        ),
    )


class Bank(Base):
    __tablename__ = "banks"

    simulation_id: Mapped[str] = mapped_column(
        ForeignKey("simulations.simulation_id", ondelete="CASCADE"), primary_key=True
    )
    bank_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    bank_name: Mapped[str] = mapped_column(String(64), nullable=False)


class Account(Base):
    __tablename__ = "accounts"

    simulation_id: Mapped[str] = mapped_column(
        ForeignKey("simulations.simulation_id", ondelete="CASCADE"), primary_key=True
    )
    account_id: Mapped[str] = mapped_column(String(24), primary_key=True)
    bank_id: Mapped[str] = mapped_column(String(16), nullable=False)
    account_type: Mapped[str] = mapped_column(String(16), nullable=False)
    account_created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    opening_balance: Mapped[int] = mapped_column(BigInteger, nullable=False)
    current_balance: Mapped[int] = mapped_column(BigInteger, nullable=False)
    pseudonymous_id: Mapped[str] = mapped_column(String(64), nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["simulation_id", "bank_id"],
            ["banks.simulation_id", "banks.bank_id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("opening_balance >= 0", name="ck_accounts_opening_nonneg"),
        CheckConstraint("current_balance >= 0", name="ck_accounts_current_nonneg"),
        CheckConstraint(
            "account_type IN ('individual','merchant','payroll','remittance')",
            name="ck_accounts_type",
        ),
        UniqueConstraint("simulation_id", "pseudonymous_id", name="uq_accounts_pseudonym"),
        Index("ix_accounts_sim_bank", "simulation_id", "bank_id"),
        Index("ix_accounts_sim_type", "simulation_id", "account_type"),
    )


class Transaction(Base):
    __tablename__ = "transactions"

    simulation_id: Mapped[str] = mapped_column(
        ForeignKey("simulations.simulation_id", ondelete="CASCADE"), primary_key=True
    )
    # Sequential in chronological order within a simulation (TX00000001, ...).
    transaction_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    sender_account_id: Mapped[str] = mapped_column(String(24), nullable=False)
    receiver_account_id: Mapped[str] = mapped_column(String(24), nullable=False)
    # Denormalised from accounts so bank and cross-bank filters need no joins.
    sender_bank_id: Mapped[str] = mapped_column(String(16), nullable=False)
    receiver_bank_id: Mapped[str] = mapped_column(String(16), nullable=False)
    is_cross_bank: Mapped[bool] = mapped_column(Boolean, nullable=False)
    amount: Mapped[int] = mapped_column(BigInteger, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    transaction_channel: Mapped[str] = mapped_column(String(16), nullable=False)
    synthetic_device_id: Mapped[str] = mapped_column(String(32), nullable=False)
    synthetic_location: Mapped[str] = mapped_column(String(64), nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["simulation_id", "sender_account_id"],
            ["accounts.simulation_id", "accounts.account_id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["simulation_id", "receiver_account_id"],
            ["accounts.simulation_id", "accounts.account_id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("amount > 0", name="ck_transactions_amount_positive"),
        CheckConstraint(
            "sender_account_id <> receiver_account_id", name="ck_transactions_no_self_transfer"
        ),
        Index("ix_tx_sim_time", "simulation_id", "timestamp"),
        Index("ix_tx_sim_sender", "simulation_id", "sender_account_id"),
        Index("ix_tx_sim_receiver", "simulation_id", "receiver_account_id"),
        Index("ix_tx_sim_sender_bank", "simulation_id", "sender_bank_id"),
        Index("ix_tx_sim_receiver_bank", "simulation_id", "receiver_bank_id"),
    )


class GroundTruth(Base):
    """Hidden labels. One row per (account, pattern, ring) participation; legitimate
    accounts get one row with is_mule = False and no pattern."""

    __tablename__ = "ground_truth"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    simulation_id: Mapped[str] = mapped_column(String(32), nullable=False)
    account_id: Mapped[str] = mapped_column(String(24), nullable=False)
    is_mule: Mapped[bool] = mapped_column(Boolean, nullable=False)
    pattern_type: Mapped[str | None] = mapped_column(String(8), nullable=True)
    ring_id: Mapped[str | None] = mapped_column(String(32), nullable=True)

    __table_args__ = (
        ForeignKeyConstraint(
            ["simulation_id", "account_id"],
            ["accounts.simulation_id", "accounts.account_id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "simulation_id", "account_id", "pattern_type", "ring_id", name="uq_ground_truth_row"
        ),
        Index("ix_gt_sim_account", "simulation_id", "account_id"),
        Index("ix_gt_sim_ring", "simulation_id", "ring_id"),
    )


# --------------------------------------------------------------------------------------
# Phase 2: detection results. Written only by the detection service. Never joined with
# ground_truth by detection code.
# --------------------------------------------------------------------------------------


class DetectionBatch(Base):
    """One detection job for a simulation: the shared scope plus one scope per bank.
    Results become visible (is_current) only after every scope completed."""

    __tablename__ = "detection_batches"

    batch_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    simulation_id: Mapped[str] = mapped_column(
        ForeignKey("simulations.simulation_id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    requested_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime)
    execution_duration: Mapped[float | None] = mapped_column(Float)
    configuration_version: Mapped[str] = mapped_column(String(64), nullable=False)
    analysis_timestamp: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error_message: Mapped[str | None] = mapped_column(String(1000))

    __table_args__ = (
        CheckConstraint(
            "status IN ('queued','running','completed','failed')", name="ck_batch_status"
        ),
        Index("ix_batches_sim_status", "simulation_id", "status"),
        Index(
            "uq_batches_current_per_sim",
            "simulation_id",
            unique=True,
            sqlite_where=text("is_current = 1"),
        ),
    )


class DetectionRun(Base):
    """One visibility scope inside a batch."""

    __tablename__ = "detection_runs"

    run_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    batch_id: Mapped[str] = mapped_column(
        ForeignKey("detection_batches.batch_id", ondelete="CASCADE"), nullable=False
    )
    simulation_id: Mapped[str] = mapped_column(String(32), nullable=False)
    visibility_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    bank_id: Mapped[str | None] = mapped_column(String(16))
    scope_key: Mapped[str] = mapped_column(String(32), nullable=False)  # "shared" / "bank:BANK_A"
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    analysis_timestamp: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime)
    configuration_version: Mapped[str] = mapped_column(String(64), nullable=False)
    execution_duration: Mapped[float | None] = mapped_column(Float)
    error_message: Mapped[str | None] = mapped_column(String(1000))
    scored_accounts: Mapped[int | None] = mapped_column(Integer)
    visible_transactions: Mapped[int | None] = mapped_column(Integer)
    graph_nodes: Mapped[int | None] = mapped_column(Integer)
    graph_edges: Mapped[int | None] = mapped_column(Integer)
    model_info: Mapped[dict | None] = mapped_column(JSON)
    data_quality: Mapped[dict | None] = mapped_column(JSON)

    __table_args__ = (
        UniqueConstraint("batch_id", "scope_key", name="uq_runs_batch_scope"),
        CheckConstraint("status IN ('queued','running','completed','failed')", name="ck_run_status"),
        CheckConstraint("visibility_mode IN ('shared','single_bank')", name="ck_run_mode"),
        Index("ix_runs_sim", "simulation_id"),
    )


class AccountRiskScore(Base):
    __tablename__ = "account_risk_scores"

    run_id: Mapped[str] = mapped_column(
        ForeignKey("detection_runs.run_id", ondelete="CASCADE"), primary_key=True
    )
    account_id: Mapped[str] = mapped_column(String(24), primary_key=True)
    node_id: Mapped[str] = mapped_column(String(64), nullable=False)  # pseudonym the engines saw
    bank_id: Mapped[str] = mapped_column(String(16), nullable=False)
    account_type: Mapped[str] = mapped_column(String(16), nullable=False)
    behaviour_score: Mapped[float | None] = mapped_column(Float)
    graph_score: Mapped[float | None] = mapped_column(Float)
    anomaly_score: Mapped[float | None] = mapped_column(Float)
    combined_score: Mapped[float] = mapped_column(Float, nullable=False)
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False)
    evidence_complete: Mapped[bool] = mapped_column(Boolean, nullable=False)
    cluster_id: Mapped[str | None] = mapped_column(String(16))
    primary_reason: Mapped[str | None] = mapped_column(String(32))
    calculated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    component_scores: Mapped[dict] = mapped_column(JSON, nullable=False)
    feature_values: Mapped[dict] = mapped_column(JSON, nullable=False)

    __table_args__ = (
        CheckConstraint("combined_score >= 0 AND combined_score <= 100", name="ck_score_range"),
        Index("ix_scores_run_score", "run_id", "combined_score"),
        Index("ix_scores_run_bank", "run_id", "bank_id"),
        Index("ix_scores_run_cluster", "run_id", "cluster_id"),
        Index("ix_scores_run_level", "run_id", "risk_level"),
    )


class AccountReason(Base):
    __tablename__ = "account_reasons"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(32), nullable=False)
    account_id: Mapped[str] = mapped_column(String(24), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(128), nullable=False)
    source_engine: Mapped[str] = mapped_column(String(16), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    strength: Mapped[float] = mapped_column(Float, nullable=False)
    contribution: Mapped[float] = mapped_column(Float, nullable=False)
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False)
    description: Mapped[str] = mapped_column(String(1000), nullable=False)
    evidence_json: Mapped[dict] = mapped_column(JSON, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["run_id", "account_id"],
            ["account_risk_scores.run_id", "account_risk_scores.account_id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("run_id", "account_id", "reason_code", name="uq_reason_per_account"),
        Index("ix_reasons_run_code", "run_id", "reason_code"),
    )


class BehaviouralFingerprint(Base):
    __tablename__ = "behavioural_fingerprints"

    run_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    account_id: Mapped[str] = mapped_column(String(24), primary_key=True)
    historical_features: Mapped[dict] = mapped_column(JSON, nullable=False)
    recent_features: Mapped[dict] = mapped_column(JSON, nullable=False)
    feature_changes: Mapped[list] = mapped_column(JSON, nullable=False)
    history_sufficient: Mapped[bool] = mapped_column(Boolean, nullable=False)
    peak_activity_window: Mapped[dict | None] = mapped_column(JSON)
    windows: Mapped[dict] = mapped_column(JSON, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["run_id", "account_id"],
            ["account_risk_scores.run_id", "account_risk_scores.account_id"],
            ondelete="CASCADE",
        ),
    )


class DetectedCluster(Base):
    """Louvain communities containing at least one elevated account. is_suspicious needs
    supporting evidence; a detected cluster is not a verified fraud ring."""

    __tablename__ = "detected_clusters"

    run_id: Mapped[str] = mapped_column(
        ForeignKey("detection_runs.run_id", ondelete="CASCADE"), primary_key=True
    )
    cluster_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    community_size: Mapped[int] = mapped_column(Integer, nullable=False)
    member_count: Mapped[int] = mapped_column(Integer, nullable=False)  # suspicious members
    bank_count: Mapped[int] = mapped_column(Integer, nullable=False)
    bank_ids: Mapped[list] = mapped_column(JSON, nullable=False)
    transaction_count: Mapped[int] = mapped_column(Integer, nullable=False)
    transaction_volume: Mapped[int] = mapped_column(BigInteger, nullable=False)
    cluster_risk: Mapped[float] = mapped_column(Float, nullable=False)
    is_suspicious: Mapped[bool] = mapped_column(Boolean, nullable=False)
    supporting_evidence: Mapped[dict] = mapped_column(JSON, nullable=False)

    __table_args__ = (Index("ix_clusters_run_risk", "run_id", "cluster_risk"),)


class ClusterMember(Base):
    """Suspicious (elevated-score) members of a stored cluster."""

    __tablename__ = "cluster_members"

    run_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    cluster_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    account_id: Mapped[str] = mapped_column(String(24), primary_key=True)

    __table_args__ = (
        ForeignKeyConstraint(
            ["run_id", "cluster_id"],
            ["detected_clusters.run_id", "detected_clusters.cluster_id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["run_id", "account_id"],
            ["account_risk_scores.run_id", "account_risk_scores.account_id"],
            ondelete="CASCADE",
        ),
    )


# --------------------------------------------------------------------------------------
# Phase 5: human review and audit log.
#
# These tables deliberately have NO foreign keys to simulations, detection runs or
# accounts: simulations and detection batches are pruned with cascading deletes, and
# review history must outlive them. Each case keeps the identifiers and a snapshot of
# the detection evidence it was opened on. Within the module, foreign keys use
# ON DELETE RESTRICT, and SQLite triggers (below) reject UPDATE/DELETE on the
# append-only tables. Ground truth is never read or written here.
# --------------------------------------------------------------------------------------

REVIEW_STATUSES = ("PENDING", "UNDER_REVIEW", "DISMISSED", "ESCALATED", "REOPENED")
REVIEW_PRIORITIES = ("LOW", "MEDIUM", "HIGH", "CRITICAL")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({','.join(repr(v) for v in values)})"


class Analyst(Base):
    """Investigators and the SYSTEM actor. Seeded from settings; ready for real accounts."""

    __tablename__ = "analysts"

    analyst_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(64), nullable=False)
    role: Mapped[str] = mapped_column(String(64), nullable=False)
    is_system: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class ReviewCase(Base):
    """One flagged account in one detection run. Mutable only through the review service,
    with an optimistic-concurrency version."""

    __tablename__ = "review_cases"
    __table_args__ = (
        UniqueConstraint("detection_run_id", "account_id", name="uq_case_run_account"),
        CheckConstraint(_in("status", REVIEW_STATUSES), name="ck_case_status"),
        CheckConstraint(f"priority IS NULL OR {_in('priority', REVIEW_PRIORITIES)}", name="ck_case_priority"),
        CheckConstraint("visibility_mode IN ('shared','single_bank')", name="ck_case_mode"),
        CheckConstraint("version >= 1", name="ck_case_version"),
        Index("ix_cases_sim_status", "simulation_id", "status"),
        Index("ix_cases_sim_account", "simulation_id", "account_id"),
        Index("ix_cases_batch", "batch_id"),
        Index("ix_cases_bank", "simulation_id", "bank_id"),
        Index("ix_cases_created", "created_at"),
        Index("ix_cases_updated", "updated_at"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[str] = mapped_column(String(16), unique=True, nullable=False)  # CASE-000124
    simulation_id: Mapped[str] = mapped_column(String(32), nullable=False)
    batch_id: Mapped[str] = mapped_column(String(32), nullable=False)
    detection_run_id: Mapped[str] = mapped_column(String(32), nullable=False)
    configuration_version: Mapped[str] = mapped_column(String(64), nullable=False)
    analysis_timestamp: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    account_id: Mapped[str] = mapped_column(String(24), nullable=False)
    bank_id: Mapped[str] = mapped_column(String(16), nullable=False)
    account_type: Mapped[str] = mapped_column(String(16), nullable=False)
    visibility_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    scope_bank_id: Mapped[str | None] = mapped_column(String(16))  # the viewing bank for single_bank runs
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    priority: Mapped[str | None] = mapped_column(String(16))
    # Detection evidence when the case was opened (copied from account_risk_scores).
    flag_threshold: Mapped[float] = mapped_column(Float, nullable=False)
    initial_risk_score: Mapped[float] = mapped_column(Float, nullable=False)
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False)
    behaviour_score: Mapped[float | None] = mapped_column(Float)
    graph_score: Mapped[float | None] = mapped_column(Float)
    cluster_id: Mapped[str | None] = mapped_column(String(16))
    primary_reason: Mapped[str | None] = mapped_column(String(32))
    reason_codes: Mapped[list] = mapped_column(JSON, nullable=False)
    evidence_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    assigned_analyst_id: Mapped[str | None] = mapped_column(ForeignKey("analysts.analyst_id", ondelete="RESTRICT"))
    previous_case_id: Mapped[str | None] = mapped_column(String(16))  # same account and scope, earlier run
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime)  # last dismissal or escalation
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class ReviewDecision(Base):
    """Append-only record of each status-changing action on a case."""

    __tablename__ = "review_decisions"
    __table_args__ = (
        UniqueConstraint("case_id", "idempotency_key", name="uq_decision_idempotency"),
        Index("ix_decisions_case_time", "case_id", "created_at"),
        Index("ix_decisions_type", "decision_type"),
    )

    decision_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    case_id: Mapped[str] = mapped_column(ForeignKey("review_cases.case_id", ondelete="RESTRICT"), nullable=False)
    analyst_id: Mapped[str] = mapped_column(ForeignKey("analysts.analyst_id", ondelete="RESTRICT"), nullable=False)
    decision_type: Mapped[str] = mapped_column(String(24), nullable=False)
    reason_code: Mapped[str | None] = mapped_column(String(40))
    priority: Mapped[str | None] = mapped_column(String(16))
    notes: Mapped[str | None] = mapped_column(String(2000))
    previous_status: Mapped[str] = mapped_column(String(16), nullable=False)
    updated_status: Mapped[str] = mapped_column(String(16), nullable=False)
    case_version: Mapped[int] = mapped_column(Integer, nullable=False)  # version after this decision
    risk_score_snapshot: Mapped[float] = mapped_column(Float, nullable=False)
    behavioural_score_snapshot: Mapped[float | None] = mapped_column(Float)
    graph_score_snapshot: Mapped[float | None] = mapped_column(Float)
    evidence_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(80))
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class InvestigationNote(Base):
    """Append-only plain-text notes. A correction is a new note referencing the old one."""

    __tablename__ = "investigation_notes"
    __table_args__ = (
        UniqueConstraint("case_id", "idempotency_key", name="uq_note_idempotency"),
        Index("ix_notes_case_time", "case_id", "created_at"),
    )

    note_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    case_id: Mapped[str] = mapped_column(ForeignKey("review_cases.case_id", ondelete="RESTRICT"), nullable=False)
    analyst_id: Mapped[str] = mapped_column(ForeignKey("analysts.analyst_id", ondelete="RESTRICT"), nullable=False)
    content: Mapped[str] = mapped_column(String(2000), nullable=False)
    referenced_note_id: Mapped[str | None] = mapped_column(ForeignKey("investigation_notes.note_id", ondelete="RESTRICT"))
    idempotency_key: Mapped[str | None] = mapped_column(String(80))
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class AuditEvent(Base):
    """Append-only audit trail. Denormalised so every event reads on its own, even after
    the detection run it refers to has been pruned."""

    __tablename__ = "audit_events"
    __table_args__ = (
        Index("ix_audit_created", "created_at"),
        Index("ix_audit_case", "case_id", "sequence"),
        Index("ix_audit_sim_account", "simulation_id", "account_id"),
        Index("ix_audit_action", "action_type"),
        Index("ix_audit_analyst", "analyst_id"),
        {"sqlite_autoincrement": True},
    )

    sequence: Mapped[int] = mapped_column(Integer, primary_key=True)  # insertion order
    event_id: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    action_type: Mapped[str] = mapped_column(String(24), nullable=False)
    case_id: Mapped[str | None] = mapped_column(ForeignKey("review_cases.case_id", ondelete="RESTRICT"))
    simulation_id: Mapped[str | None] = mapped_column(String(32))
    batch_id: Mapped[str | None] = mapped_column(String(32))
    detection_run_id: Mapped[str | None] = mapped_column(String(32))
    account_id: Mapped[str | None] = mapped_column(String(24))
    bank_id: Mapped[str | None] = mapped_column(String(16))
    visibility_mode: Mapped[str | None] = mapped_column(String(16))
    analyst_id: Mapped[str] = mapped_column(ForeignKey("analysts.analyst_id", ondelete="RESTRICT"), nullable=False)
    analyst_name: Mapped[str] = mapped_column(String(64), nullable=False)
    analyst_role: Mapped[str] = mapped_column(String(64), nullable=False)
    previous_status: Mapped[str | None] = mapped_column(String(16))
    updated_status: Mapped[str | None] = mapped_column(String(16))
    priority: Mapped[str | None] = mapped_column(String(16))
    reason_code: Mapped[str | None] = mapped_column(String(40))
    notes: Mapped[str | None] = mapped_column(String(2000))
    note_id: Mapped[str | None] = mapped_column(String(32))
    decision_id: Mapped[str | None] = mapped_column(String(32))
    risk_score: Mapped[float | None] = mapped_column(Float)
    behaviour_score: Mapped[float | None] = mapped_column(Float)
    graph_score: Mapped[float | None] = mapped_column(Float)
    risk_level: Mapped[str | None] = mapped_column(String(16))
    reason_codes: Mapped[list | None] = mapped_column(JSON)
    cluster_id: Mapped[str | None] = mapped_column(String(16))
    metadata_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


def _append_only(table: str) -> list[str]:
    return [
        f"CREATE TRIGGER IF NOT EXISTS trg_{table}_no_update BEFORE UPDATE ON {table} "
        f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END",
        f"CREATE TRIGGER IF NOT EXISTS trg_{table}_no_delete BEFORE DELETE ON {table} "
        f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END",
    ]


# Database-level guard (SQLite) behind the application's append-only rule. Anyone with
# write access to the database file can still drop these triggers: this is not tamper-proof.
APPEND_ONLY_DDL = [
    *_append_only("audit_events"),
    *_append_only("review_decisions"),
    *_append_only("investigation_notes"),
    "CREATE TRIGGER IF NOT EXISTS trg_review_cases_no_delete BEFORE DELETE ON review_cases "
    "BEGIN SELECT RAISE(ABORT, 'review cases are never deleted'); END",
]
