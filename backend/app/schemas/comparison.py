"""Cross-bank comparison API schemas. Scores are 0-100; amounts are integer paise.

single_bank = the account's result in its OWN bank's detection run.
shared = the account's result in the shared (all banks, pseudonymised) detection run.
risk_delta = shared combined score - single-bank combined score."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.schemas.common import Page

ComparisonStatus = Literal["NEWLY_FLAGGED", "FLAGGED_IN_BOTH", "NO_LONGER_FLAGGED", "UNFLAGGED_IN_BOTH",
                           "INSUFFICIENT_DATA"]


class ComparisonScope(BaseModel):
    simulation_id: str
    batch_id: str | None
    shared_run_id: str | None
    single_bank_run_ids: dict[str, str]
    analysis_timestamp: datetime | None
    configuration_version: str | None
    readiness: str


class RunState(BaseModel):
    scope: str
    visibility_mode: str
    bank_id: str | None
    run_id: str | None
    status: str
    analysis_timestamp: datetime | None
    configuration_version: str | None
    scored_accounts: int | None
    visible_transactions: int | None
    compatible: bool
    issues: list[str]


class ComparisonStatusResponse(BaseModel):
    comparison_available: bool
    readiness: str
    simulation_id: str
    detection_status: str
    results_batch_id: str | None
    newer_detection_in_progress: bool
    threshold: float
    shared_run: RunState
    bank_runs: list[RunState]
    missing_runs: list[str]
    incompatible_runs: list[dict]
    compatibility_checks: dict[str, bool]
    eligibility: list[dict]
    message: str


class ViewResult(BaseModel):
    available: bool
    behaviour_score: float | None
    graph_score: float | None
    anomaly_score: float | None
    combined_score: float | None
    risk_level: str | None
    flagged: bool | None
    cluster_id: str | None
    primary_reason: str | None
    reason_codes: list[str]
    in_suspicious_cluster: bool | None


class Connections(BaseModel):
    direct_counterparties: int
    single_bank_reach_2hop: int
    shared_reach_2hop: int
    additional_reach_2hop: int


class AccountComparison(BaseModel):
    account_id: str
    pseudonymous_id: str
    bank_id: str
    account_type: str
    single_bank: ViewResult
    shared: ViewResult
    risk_delta: float | None
    behaviour_delta: float | None
    graph_delta: float | None
    comparison_status: ComparisonStatus
    new_reason_codes: list[str]
    removed_reason_codes: list[str]
    connections: Connections


class AccountComparisonPage(Page[AccountComparison]):
    scope: ComparisonScope
    threshold: float


class ViewDetail(ViewResult):
    reasons: list[dict]
    cluster: dict | None
    components: dict | None


class Explanation(BaseModel):
    summary: str
    codes: list[dict]
    metrics: dict
    feature_changes: list[dict]
    component_changes: list[dict]


class AccountComparisonDetail(AccountComparison):
    single_bank: ViewDetail
    shared: ViewDetail
    scope: ComparisonScope
    threshold: float
    explanation: Explanation


class ComparisonSummary(BaseModel):
    scope: ComparisonScope
    comparison_scope: Literal["global", "selected_bank"]
    bank_id: str | None
    threshold: float
    eligible_accounts: int
    compared_accounts: int
    insufficient_data_accounts: int
    single_bank_flagged: int
    shared_flagged: int
    newly_flagged: int
    flagged_in_both: int
    no_longer_flagged: int
    unflagged_in_both: int
    net_flagged_change: int
    average_single_bank_risk: float | None
    average_shared_risk: float | None
    average_risk_delta: float | None
    average_behaviour_delta: float | None
    average_graph_delta: float | None
    accounts_with_higher_risk: int
    accounts_with_lower_risk: int
    accounts_with_unchanged_risk: int
    risk_level_transitions: dict[str, dict[str, int]]
    connections: dict
    clusters: dict[str, int]
    transactions: dict[str, int]
    verified_additional_detections: int | None  # actual mules flagged only in the shared view
    evaluation: "ComparisonEvaluation | None"
    evaluation_note: str


class ViewEvaluationHeadline(BaseModel):
    precision: float | None
    recall: float | None
    f1_score: float | None
    false_positive_count: int
    false_negative_count: int
    verified_rings_detected: int  # planted rings matched by a detected suspicious cluster
    verified_rings_missed: int
    rings_with_flagged_member: int


class ComparisonEvaluation(BaseModel):
    """Aggregate evaluation figures (from the evaluation module) for the compared accounts."""
    single_bank: ViewEvaluationHeadline
    shared: ViewEvaluationHeadline
    previously_detected_mules_missed: int
    evaluated_accounts: int
    label_version: str


class SingleGraphNode(BaseModel):
    id: str
    account_id: str | None
    bank_id: str
    account_type: str | None
    risk_score: float | None
    risk_level: str | None
    flagged: bool | None
    cluster_id: str | None
    visibility_status: Literal["own_account", "external_counterparty"]
    hop: int
    is_center: bool


class SharedGraphNode(BaseModel):
    id: str
    account_id: str
    bank_id: str
    account_type: str
    risk_score: float | None
    risk_level: str | None
    flagged: bool | None
    cluster_id: str | None
    single_bank_risk_score: float | None
    risk_delta: float | None
    comparison_status: ComparisonStatus
    visibility_status: Literal["own_bank", "other_bank"]
    node_status: Literal["common", "new", "limit_affected"]
    hop: int
    single_bank_hop: int | None
    is_center: bool


class GraphEdge(BaseModel):
    id: str
    source: str
    target: str
    transaction_count: int
    total_amount: int
    cross_bank: bool
    first_timestamp: datetime
    last_timestamp: datetime
    newly_visible: bool | None
    visibility: Literal["common", "limit_affected", "bank_visible_newly_linked", "shared_only"] | None = None


class SingleGraph(BaseModel):
    nodes: list[SingleGraphNode]
    edges: list[GraphEdge]
    truncated: bool
    full_neighbourhood: dict[str, int]


class SharedGraph(BaseModel):
    nodes: list[SharedGraphNode]
    edges: list[GraphEdge]
    truncated: bool
    full_neighbourhood: dict[str, int]


class NetworkDifferences(BaseModel):
    common_node_ids: list[str]
    new_node_ids: list[str]
    limit_affected_node_ids: list[str]
    common_edge_ids: list[str]
    new_edge_ids: list[str]
    limit_affected_edge_ids: list[str]
    newly_visible_banks: list[str]
    additional_connections: int
    additional_connections_shown: int
    additional_edges: int
    new_nodes_by_hop: dict[str, int]
    closer_in_shared_view: int
    neighbourhood_size_change: int
    note: str


class NetworkComparison(BaseModel):
    scope: ComparisonScope
    threshold: float
    account_id: str
    center_id: str
    bank_id: str
    depth: int
    max_nodes: int
    max_edges: int
    comparison_status: ComparisonStatus
    risk_delta: float | None
    single_bank_graph: SingleGraph
    shared_graph: SharedGraph
    differences: NetworkDifferences


class SharedClusterComparison(BaseModel):
    cluster_id: str
    label: str
    member_count: int
    suspicious_member_count: int
    bank_count: int
    bank_ids: list[str]
    suspicious_member_banks: list[str]
    internal_transaction_count: int
    total_transaction_volume: int
    cluster_risk: float
    flagged_account_count: int
    single_bank_flagged_count: int
    newly_flagged_count: int
    single_bank_groups: int
    significant_single_bank_groups: list[str]
    merged: bool
    related_single_bank_clusters: list[dict]
    membership_overlap: dict
    newly_visible_connections: int
    newly_visible_connection_value: int
    internal_pairs: int
    cross_bank_internal_pairs: int
    comparison_tags: list[str]
    supporting_evidence: dict


class SingleBankClusterComparison(BaseModel):
    group: str
    bank_id: str
    cluster_id: str
    label: str
    own_member_count: int
    community_size_in_bank_view: int
    suspicious_member_count: int
    cluster_risk: float
    related_shared_clusters: list[dict]
    fragmented: bool
    comparison_status: str
    supporting_evidence: dict


class ClusterComparisonList(BaseModel):
    scope: ComparisonScope
    threshold: float
    summary: dict
    shared_clusters: list[SharedClusterComparison]
    single_bank_clusters: list[SingleBankClusterComparison]


class ClusterEdge(BaseModel):
    id: str
    source: str
    target: str
    transaction_count: int
    total_amount: int
    cross_bank: bool
    first_timestamp: datetime
    last_timestamp: datetime
    connects_separate_groups: bool


class ClusterComparisonDetail(SharedClusterComparison):
    scope: ComparisonScope
    threshold: float
    nodes: list[dict]
    edges: list[ClusterEdge]
    edges_truncated: bool
    max_edges: int
    bank_breakdown: list[dict]


class BankComparison(BaseModel):
    bank_id: str
    bank_name: str
    single_bank_run_id: str | None
    eligible_accounts: int
    compared_accounts: int
    insufficient_data_accounts: int
    single_bank_flagged: int
    shared_flagged: int
    newly_flagged: int
    flagged_in_both: int
    no_longer_flagged: int
    net_flagged_change: int
    average_single_bank_risk: float | None
    average_shared_risk: float | None
    average_risk_delta: float | None
    transactions_visible_to_bank: int
    transactions_not_visible_to_bank: int
    cross_bank_transactions: int
    connected_bank_count: int
    connected_banks: list[str]
    single_bank_suspicious_clusters: int
    shared_suspicious_clusters: int
    cross_bank_suspicious_clusters: int


class BankComparisonList(BaseModel):
    scope: ComparisonScope
    threshold: float
    items: list[BankComparison]
    totals: dict


class Highlight(BaseModel):
    type: str
    title: str
    account_id: str | None
    pseudonymous_id: str | None
    bank_id: str | None
    cluster_id: str | None
    comparison_status: str | None
    single_bank_score: float | None
    shared_score: float | None
    risk_delta: float | None
    metric: str
    value: float | int | None
    summary: str


class HighlightList(BaseModel):
    scope: ComparisonScope
    threshold: float
    items: list[Highlight]
    selection_note: str
