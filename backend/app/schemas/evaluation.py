"""Evaluation response schemas (Phase 4). Ratios are 0-1; None means mathematically
undefined, with the reason in undefined_metrics. Only aggregate figures are returned:
no endpoint lists which individual accounts are mules."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

VisibilityMode = Literal["shared", "single_bank"]
RingStatus = Literal["FULLY_FLAGGED", "PARTIALLY_FLAGGED", "MISSED", "NO_ELIGIBLE_MEMBERS"]


class EvaluationScope(BaseModel):
    simulation_id: str
    batch_id: str
    shared_run_id: str
    single_bank_run_ids: dict[str, str]
    analysis_timestamp: datetime
    configuration_version: str
    readiness: str
    label_version: str


class ConfusionCounts(BaseModel):
    true_positives: int
    true_negatives: int
    false_positives: int
    false_negatives: int


class Metrics(BaseModel):
    precision: float | None
    recall: float | None
    f1_score: float | None
    accuracy: float | None
    false_positive_rate: float | None
    false_negative_rate: float | None
    specificity: float | None
    balanced_accuracy: float | None


class RankingMetrics(BaseModel):
    roc_auc: float | None
    average_precision: float | None
    positive_prevalence: float | None


class Population(BaseModel):
    accounts_in_scope: int
    evaluated_accounts: int
    actual_mules: int
    legitimate_accounts: int
    excluded: dict[str, int]
    excluded_total: int
    duplicate_predictions_dropped: int


class ViewEvaluation(BaseModel):
    visibility_mode: VisibilityMode
    flagged_accounts: int
    confusion_matrix: ConfusionCounts
    metrics: Metrics
    undefined_metrics: dict[str, str]
    ranking: RankingMetrics | None = None


class RingSummary(BaseModel):
    planted_rings: int
    fully_flagged: int
    partially_flagged: int
    missed: int
    no_eligible_members: int
    rings_with_flagged_member: int
    ring_memberships: int
    ring_memberships_flagged: int
    member_coverage: float | None
    identified_together: int
    structurally_matched: int
    detected_suspicious_clusters: int
    suspicious_clusters_matching_a_ring: int
    suspicious_clusters_not_matching_a_ring: int
    distinct_ring_members: int
    distinct_ring_members_flagged: int


class GroundTruthStatus(BaseModel):
    available: bool
    label_rows: int
    labelled_accounts: int
    inconsistent_accounts: int
    actual_mules: int
    planted_rings: int
    patterns_present: list[str]
    version: str | None


class ValidationAvailability(BaseModel):
    available: bool
    simulation_id: str | None
    rejected: list[dict]


class EvaluationStatus(BaseModel):
    evaluation_available: bool
    readiness: str
    simulation_id: str
    detection_status: str
    results_batch_id: str | None
    shared_run_id: str | None
    single_bank_run_ids: dict[str, str]
    configuration_version: str | None
    analysis_timestamp: datetime | None
    missing_prerequisites: list[str]
    missing_runs: list[str]
    incompatible_runs: list[dict]
    ground_truth: GroundTruthStatus
    default_threshold: float
    independent_validation: ValidationAvailability
    message: str
    data_note: str


class EvaluationSummary(ViewEvaluation):
    scope: EvaluationScope
    evaluation_scope: Literal["global", "selected_bank"]
    bank_id: str | None
    threshold: float
    operational_threshold: float
    population: Population
    rings: RingSummary
    data_note: str
    threshold_note: str


class ConfusionMatrixGrid(BaseModel):
    labels: list[str]
    rows: str
    columns: str
    values: list[list[int]]


class ConfusionMatrixResponse(BaseModel):
    scope: EvaluationScope
    visibility_mode: VisibilityMode
    bank_id: str | None
    threshold: float
    population: Population
    flagged_accounts: int
    confusion_matrix: ConfusionCounts
    matrix: ConfusionMatrixGrid
    total_matches_population: bool
    data_note: str


class ThresholdEvaluation(ViewEvaluation):
    scope: EvaluationScope
    bank_id: str | None
    threshold: float
    operational_threshold: float
    evaluated_accounts: int
    actual_mules: int
    rings: RingSummary
    threshold_note: str


class SweepPoint(BaseModel):
    threshold: float
    flagged_accounts: int
    true_positives: int
    false_positives: int
    false_negatives: int
    true_negatives: int
    precision: float | None
    recall: float | None
    f1_score: float | None
    accuracy: float | None
    false_positive_rate: float | None
    false_negative_rate: float | None
    rings_with_flagged_member: int | None = None
    rings_fully_flagged: int | None = None
    rings_missed: int | None = None
    rings_partially_flagged: int | None = None


class ThresholdSweep(BaseModel):
    scope: EvaluationScope
    visibility_mode: VisibilityMode
    bank_id: str | None
    step: float
    default_threshold: float
    population: Population
    rings_evaluated: int
    thresholds: list[SweepPoint]
    data_note: str


class ThresholdCandidate(BaseModel):
    criterion: str
    title: str
    threshold: float | None
    explanation: str
    cost: float | None
    selection_metrics: SweepPoint | None
    test_metrics: SweepPoint | None
    comparison_with_default: dict[str, float | int | None] | None


class OptimalThreshold(BaseModel):
    scope: EvaluationScope
    visibility_mode: VisibilityMode
    methodology: Literal["independent_validation", "exploratory_in_sample"]
    methodology_note: str
    validation: dict | None
    validation_candidates_rejected: list[dict]
    test_population: Population
    parameters: dict[str, float]
    default_threshold: float
    default_threshold_metrics: SweepPoint
    candidates: list[ThresholdCandidate]
    applied: bool
    limitations: list[str]
    data_note: str


class ViewComparison(BaseModel):
    scope: EvaluationScope
    evaluation_scope: Literal["global", "selected_bank"]
    bank_id: str | None
    threshold: float
    population: Population
    single_bank: ViewEvaluation
    shared: ViewEvaluation
    rings: dict[str, RingSummary]
    differences: dict[str, float | int | None]
    interpretation_note: str
    data_note: str


class ReasonCount(BaseModel):
    code: str
    false_positives: int
    share: float | None


class FalsePositiveView(BaseModel):
    correctly_unflagged: int
    incorrectly_flagged: int
    false_positive_rate: float | None
    average_risk_score: float | None
    median_risk_score: float | None
    top_reason_codes: list[ReasonCount]


class FalsePositiveGroup(BaseModel):
    account_type: str
    label: str
    legitimate_accounts: int
    single_bank: FalsePositiveView
    shared: FalsePositiveView
    false_positive_change: int
    false_positive_rate_change_pp: float | None


class FalsePositiveBreakdown(BaseModel):
    scope: EvaluationScope
    bank_id: str | None
    threshold: float
    evaluated_legitimate_accounts: int
    population: Population
    items: list[FalsePositiveGroup]
    note: str
    data_note: str


class PatternView(BaseModel):
    flagged: int
    missed: int
    recall: float | None
    average_risk_score: float | None
    median_risk_score: float | None
    flagged_with_pattern_reason: int
    pattern_reason_rate: float | None
    flagged_with_pattern_as_primary_reason: int
    pattern_reason_present_any_score: int


class PatternPerformance(BaseModel):
    pattern: str
    pattern_name: str
    participating_accounts: int
    accounts_also_in_other_patterns: int
    available: bool
    single_bank: PatternView | None
    shared: PatternView | None
    recall_change_pp: float | None = None
    additional_flagged_in_shared_view: int | None = None


class PatternList(BaseModel):
    scope: EvaluationScope
    bank_id: str | None
    threshold: float
    actual_mules: int
    accounts_in_multiple_patterns: int
    items: list[PatternPerformance]
    note: str
    data_note: str


class RingViewResult(BaseModel):
    eligible_members: int
    flagged_members: int
    missed_members: int
    coverage: float | None
    status: RingStatus
    max_member_score: float | None
    min_member_score: float | None
    largest_group_in_one_cluster: int
    largest_group_cluster: str | None
    largest_group_share: float | None
    identified_together: bool
    structurally_matched: bool
    matched_cluster: str | None
    match_jaccard: float | None


class RingResult(BaseModel):
    planted_ring: str  # generator's ring label, e.g. GAT-01
    pattern: str | None
    member_count: int
    bank_count: int
    bank_ids: list[str]
    single_bank: RingViewResult
    shared: RingViewResult


class RingEvaluation(BaseModel):
    scope: EvaluationScope
    bank_id: str | None
    threshold: float
    summary: dict[str, RingSummary]
    differences: dict[str, int]
    matching_method: dict[str, str]
    items: list[RingResult]
    note: str
    data_note: str


class RocPoint(BaseModel):
    threshold: float | None
    false_positive_rate: float | None
    true_positive_rate: float | None


class PrPoint(BaseModel):
    threshold: float | None
    precision: float | None
    recall: float | None


class ViewCurves(BaseModel):
    roc_auc: float | None
    average_precision: float | None
    roc_curve: list[RocPoint]
    precision_recall_curve: list[PrPoint]
    undefined_metrics: dict[str, str]


class CurvesResponse(BaseModel):
    scope: EvaluationScope
    bank_id: str | None
    population: Population
    positive_prevalence: float | None
    precision_recall_baseline: float | None
    roc_baseline: str
    single_bank: ViewCurves
    shared: ViewCurves
    note: str
    data_note: str


class BankEvaluation(BaseModel):
    bank_id: str
    bank_name: str
    single_bank_run_id: str | None
    eligible_accounts: int
    actual_mules: int
    legitimate_accounts: int
    excluded_accounts: int
    single_bank: ViewEvaluation
    shared: ViewEvaluation
    precision_change_pp: float | None
    recall_change_pp: float | None
    f1_score_change_pp: float | None


class BankEvaluationList(BaseModel):
    scope: EvaluationScope
    threshold: float
    items: list[BankEvaluation]
    note: str
    data_note: str
