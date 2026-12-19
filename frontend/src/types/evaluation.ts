/** Phase 4 evaluation API types (backend app/schemas/evaluation.py). Ratios are 0-1; null means mathematically undefined. */

export type EvaluationMode = 'shared' | 'single_bank';
export type EvaluationReadiness = 'ready' | 'partial' | 'detection_running' | 'detection_failed' | 'not_run' | 'unavailable' | 'ground_truth_missing' | string;

export interface EvaluationScope {
  simulation_id: string;
  batch_id: string;
  shared_run_id: string;
  single_bank_run_ids: Record<string, string>;
  analysis_timestamp: string;
  configuration_version: string;
  readiness: string;
  label_version: string;
}

export interface ConfusionCounts { true_positives: number; true_negatives: number; false_positives: number; false_negatives: number }

export interface Metrics {
  precision: number | null;
  recall: number | null;
  f1_score: number | null;
  accuracy: number | null;
  false_positive_rate: number | null;
  false_negative_rate: number | null;
  specificity: number | null;
  balanced_accuracy: number | null;
}

export interface RankingMetrics { roc_auc: number | null; average_precision: number | null; positive_prevalence: number | null }

export interface Population {
  accounts_in_scope: number;
  evaluated_accounts: number;
  actual_mules: number;
  legitimate_accounts: number;
  excluded: Record<string, number>;
  excluded_total: number;
  duplicate_predictions_dropped: number;
}

export interface ViewEvaluation {
  visibility_mode: EvaluationMode;
  flagged_accounts: number;
  confusion_matrix: ConfusionCounts;
  metrics: Metrics;
  undefined_metrics: Record<string, string>;
  ranking?: RankingMetrics | null;
}

export interface RingSummary {
  planted_rings: number;
  fully_flagged: number;
  partially_flagged: number;
  missed: number;
  no_eligible_members: number;
  rings_with_flagged_member: number;
  ring_memberships: number;
  ring_memberships_flagged: number;
  member_coverage: number | null;
  identified_together: number;
  structurally_matched: number;
  detected_suspicious_clusters: number;
  suspicious_clusters_matching_a_ring: number;
  suspicious_clusters_not_matching_a_ring: number;
  distinct_ring_members: number;
  distinct_ring_members_flagged: number;
}

export interface EvaluationStatus {
  evaluation_available: boolean;
  readiness: EvaluationReadiness;
  simulation_id: string;
  detection_status: string;
  results_batch_id: string | null;
  shared_run_id: string | null;
  single_bank_run_ids: Record<string, string>;
  configuration_version: string | null;
  analysis_timestamp: string | null;
  missing_prerequisites: string[];
  missing_runs: string[];
  incompatible_runs: Record<string, unknown>[];
  ground_truth: { available: boolean; actual_mules: number; planted_rings: number; patterns_present: string[]; version: string | null; labelled_accounts: number };
  default_threshold: number;
  independent_validation: { available: boolean; simulation_id: string | null };
  message: string;
  data_note: string;
}

interface Scoped { scope: EvaluationScope }

export interface SweepPoint {
  threshold: number;
  flagged_accounts: number;
  true_positives: number;
  false_positives: number;
  false_negatives: number;
  true_negatives: number;
  precision: number | null;
  recall: number | null;
  f1_score: number | null;
  accuracy: number | null;
  false_positive_rate: number | null;
  false_negative_rate: number | null;
  rings_with_flagged_member?: number | null;
  rings_fully_flagged?: number | null;
  rings_missed?: number | null;
  rings_partially_flagged?: number | null;
}

export interface ThresholdSweep extends Scoped {
  visibility_mode: EvaluationMode;
  bank_id: string | null;
  step: number;
  default_threshold: number;
  population: Population;
  rings_evaluated: number;
  thresholds: SweepPoint[];
  data_note: string;
}

export interface ThresholdCandidate {
  criterion: string;
  title: string;
  threshold: number | null;
  explanation: string;
  cost: number | null;
  selection_metrics: SweepPoint | null;
  test_metrics: SweepPoint | null;
}

export interface OptimalThreshold extends Scoped {
  visibility_mode: EvaluationMode;
  methodology: 'independent_validation' | 'exploratory_in_sample';
  methodology_note: string;
  default_threshold: number;
  candidates: ThresholdCandidate[];
  applied: boolean;
  limitations: string[];
}

export interface ViewComparison extends Scoped {
  evaluation_scope: 'global' | 'selected_bank';
  bank_id: string | null;
  threshold: number;
  population: Population;
  single_bank: ViewEvaluation;
  shared: ViewEvaluation;
  rings: { single_bank: RingSummary; shared: RingSummary };
  differences: Record<string, number | null>;
  interpretation_note: string;
  data_note: string;
}

export interface ReasonCount { code: string; false_positives: number; share: number | null }

export interface FalsePositiveView {
  correctly_unflagged: number;
  incorrectly_flagged: number;
  false_positive_rate: number | null;
  average_risk_score: number | null;
  median_risk_score: number | null;
  top_reason_codes: ReasonCount[];
}

export interface FalsePositiveGroup {
  account_type: string;
  label: string;
  legitimate_accounts: number;
  single_bank: FalsePositiveView;
  shared: FalsePositiveView;
  false_positive_change: number;
  false_positive_rate_change_pp: number | null;
}

export interface FalsePositiveBreakdown extends Scoped {
  bank_id: string | null;
  threshold: number;
  evaluated_legitimate_accounts: number;
  items: FalsePositiveGroup[];
  note: string;
}

export interface PatternView {
  flagged: number;
  missed: number;
  recall: number | null;
  average_risk_score: number | null;
  median_risk_score: number | null;
  flagged_with_pattern_reason: number;
  pattern_reason_rate: number | null;
  flagged_with_pattern_as_primary_reason: number;
  pattern_reason_present_any_score: number;
}

export interface PatternPerformance {
  pattern: string;
  pattern_name: string;
  participating_accounts: number;
  accounts_also_in_other_patterns: number;
  available: boolean;
  single_bank: PatternView | null;
  shared: PatternView | null;
  recall_change_pp?: number | null;
  additional_flagged_in_shared_view?: number | null;
}

export interface PatternList extends Scoped {
  bank_id: string | null;
  threshold: number;
  actual_mules: number;
  accounts_in_multiple_patterns: number;
  items: PatternPerformance[];
  note: string;
}

export type RingStatus = 'FULLY_FLAGGED' | 'PARTIALLY_FLAGGED' | 'MISSED' | 'NO_ELIGIBLE_MEMBERS';

export interface RingViewResult {
  eligible_members: number;
  flagged_members: number;
  missed_members: number;
  coverage: number | null;
  status: RingStatus;
  identified_together: boolean;
  structurally_matched: boolean;
  matched_cluster: string | null;
  match_jaccard: number | null;
}

export interface RingResult {
  planted_ring: string;
  pattern: string | null;
  member_count: number;
  bank_count: number;
  bank_ids: string[];
  single_bank: RingViewResult;
  shared: RingViewResult;
}

export interface RingEvaluation extends Scoped {
  bank_id: string | null;
  threshold: number;
  summary: { single_bank: RingSummary; shared: RingSummary };
  differences: Record<string, number>;
  matching_method: Record<string, string>;
  items: RingResult[];
  note: string;
}

export interface RocPoint { threshold: number | null; false_positive_rate: number | null; true_positive_rate: number | null }
export interface PrPoint { threshold: number | null; precision: number | null; recall: number | null }

export interface ViewCurves {
  roc_auc: number | null;
  average_precision: number | null;
  roc_curve: RocPoint[];
  precision_recall_curve: PrPoint[];
  undefined_metrics: Record<string, string>;
}

export interface CurvesResponse extends Scoped {
  bank_id: string | null;
  population: Population;
  positive_prevalence: number | null;
  precision_recall_baseline: number | null;
  roc_baseline: string;
  single_bank: ViewCurves;
  shared: ViewCurves;
  note: string;
}

export interface BankEvaluation {
  bank_id: string;
  bank_name: string;
  eligible_accounts: number;
  actual_mules: number;
  legitimate_accounts: number;
  excluded_accounts: number;
  single_bank: ViewEvaluation;
  shared: ViewEvaluation;
  precision_change_pp: number | null;
  recall_change_pp: number | null;
  f1_score_change_pp: number | null;
}

export interface BankEvaluationList extends Scoped { threshold: number; items: BankEvaluation[]; note: string }

/** The detection runs an evaluation belongs to. Every response is checked against it, so results from different runs never mix. */
export interface EvaluationContext {
  simulationId: string;
  batchId: string;
  sharedRunId: string;
  configurationVersion: string;
  defaultThreshold: number;
}
