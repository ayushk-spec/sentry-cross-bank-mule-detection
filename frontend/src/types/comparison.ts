import type { DetectionLevel, Reason } from './detection';

export type ComparisonStatus = 'NEWLY_FLAGGED' | 'FLAGGED_IN_BOTH' | 'NO_LONGER_FLAGGED' | 'UNFLAGGED_IN_BOTH' | 'INSUFFICIENT_DATA';
export type ComparisonReadiness = 'ready' | 'partial' | 'detection_running' | 'detection_failed' | 'not_run' | 'unavailable';
export type ComparisonDepth = 1 | 2 | 3;

export interface ComparisonScope {
  simulation_id: string;
  batch_id: string;
  shared_run_id: string;
  single_bank_run_ids: Record<string, string>;
  analysis_timestamp: string;
  configuration_version: string;
  readiness: ComparisonReadiness;
}

export interface Scoped { scope: ComparisonScope; threshold: number }

/** The run identity every comparison query is keyed by; it changes on a new simulation or detection batch. */
export interface ComparisonContext {
  simulationId: string;
  batchId: string;
  sharedRunId: string;
  bankRunIds: Record<string, string>;
  threshold: number;
  readiness: ComparisonReadiness;
}

interface RunInfo {
  scope: string;
  visibility_mode: 'shared' | 'single_bank';
  bank_id: string | null;
  run_id: string | null;
  status: string | null;
  scored_accounts: number | null;
  compatible: boolean;
  issues: string[];
}

export interface ComparisonStatusPayload {
  comparison_available: boolean;
  readiness: ComparisonReadiness;
  simulation_id: string | null;
  detection_status: string | null;
  results_batch_id: string | null;
  newer_detection_in_progress: boolean;
  threshold: number;
  shared_run: RunInfo | null;
  bank_runs: RunInfo[];
  missing_runs: string[];
  incompatible_runs: string[];
  message: string;
}

export interface ViewEvaluationHeadline {
  precision: number | null;
  recall: number | null;
  f1_score: number | null;
  false_positive_count: number | null;
  false_negative_count: number | null;
  verified_rings_detected: number | null;
  verified_rings_missed: number | null;
  rings_with_flagged_member: number | null;
}

export interface ComparisonSummary extends Scoped {
  comparison_scope: 'global' | 'selected_bank';
  bank_id: string | null;
  eligible_accounts: number;
  compared_accounts: number;
  insufficient_data_accounts: number;
  single_bank_flagged: number;
  shared_flagged: number;
  newly_flagged: number;
  flagged_in_both: number;
  no_longer_flagged: number;
  unflagged_in_both: number;
  net_flagged_change: number;
  average_single_bank_risk: number | null;
  average_shared_risk: number | null;
  average_risk_delta: number | null;
  average_behaviour_delta: number | null;
  average_graph_delta: number | null;
  accounts_with_higher_risk: number;
  accounts_with_lower_risk: number;
  accounts_with_unchanged_risk: number;
  connections: { average_single_bank_reach_2hop: number | null; average_shared_reach_2hop: number | null; accounts_with_additional_reach: number };
  clusters: { single_bank_suspicious_clusters: number; shared_suspicious_clusters: number; cross_bank_suspicious_clusters: number };
  transactions: { simulation_total: number; cross_bank_total?: number; visible_to_bank?: number; cross_bank_touching_bank?: number };
  verified_additional_detections: number | null;
  evaluation: { single_bank: ViewEvaluationHeadline; shared: ViewEvaluationHeadline; previously_detected_mules_missed: number | null } | null;
  evaluation_note: string;
}

export interface ViewResult {
  available: boolean;
  behaviour_score: number | null;
  graph_score: number | null;
  anomaly_score: number | null;
  combined_score: number | null;
  risk_level: DetectionLevel | null;
  flagged: boolean | null;
  cluster_id: string | null;
  primary_reason: string | null;
  reason_codes: string[];
  in_suspicious_cluster: boolean | null;
}

export interface Connections {
  direct_counterparties: number | null;
  single_bank_reach_2hop: number | null;
  shared_reach_2hop: number | null;
  additional_reach_2hop: number | null;
}

export interface ComparisonAccount {
  account_id: string;
  pseudonymous_id: string;
  bank_id: string;
  account_type: string;
  single_bank: ViewResult;
  shared: ViewResult;
  risk_delta: number | null;
  behaviour_delta: number | null;
  graph_delta: number | null;
  comparison_status: ComparisonStatus;
  new_reason_codes: string[];
  removed_reason_codes: string[];
  connections: Connections;
}

export interface ComparisonPage extends Scoped {
  items: ComparisonAccount[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

export interface ClusterContext {
  cluster_id: string;
  community_size: number | null;
  suspicious_members: number | null;
  is_suspicious: boolean;
  cluster_risk: number | null;
  is_member: boolean;
}

export interface ViewDetail extends ViewResult {
  reasons: Reason[];
  cluster: ClusterContext | null;
  components: Record<string, unknown>;
}

export interface ExplanationCode { code: string; title: string; detail: string; evidence: Record<string, unknown> }
export interface ValueChange { single_bank: number | null; shared: number | null; delta: number | null }

export interface ComparisonDetail extends ComparisonAccount, Scoped {
  single_bank: ViewDetail;
  shared: ViewDetail;
  explanation: {
    summary: string;
    codes: ExplanationCode[];
    metrics: Record<string, unknown>;
    feature_changes: (ValueChange & { feature: string; group: string })[];
    component_changes: (ValueChange & { component: string })[];
  };
}

export type NodeVisibility = 'own_account' | 'external_counterparty' | 'own_bank' | 'other_bank';
export type NodeStatus = 'common' | 'new' | 'limit_affected';
export type EdgeVisibility = 'common' | 'limit_affected' | 'bank_visible_newly_linked' | 'shared_only';

export interface ComparisonNode {
  id: string;
  account_id: string | null;
  bank_id: string;
  account_type: string | null;
  risk_score: number | null;
  risk_level: DetectionLevel | null;
  flagged: boolean | null;
  cluster_id: string | null;
  visibility_status: NodeVisibility;
  hop: number;
  is_center: boolean;
  single_bank_risk_score?: number | null;
  risk_delta?: number | null;
  comparison_status?: ComparisonStatus | null;
  node_status?: NodeStatus | null;
  single_bank_hop?: number | null;
}

export interface ComparisonEdge {
  id: string;
  source: string;
  target: string;
  transaction_count: number;
  total_amount: number;
  cross_bank: boolean;
  first_timestamp: string;
  last_timestamp: string;
  newly_visible: boolean;
  visibility: EdgeVisibility | null;
}

export interface ComparisonGraph {
  nodes: ComparisonNode[];
  edges: ComparisonEdge[];
  truncated: boolean;
  full_neighbourhood: { nodes: number; edges: number };
}

export interface ComparisonNetwork extends Scoped {
  account_id: string;
  center_id: string;
  bank_id: string;
  depth: number;
  max_nodes: number;
  max_edges: number;
  comparison_status: ComparisonStatus;
  risk_delta: number | null;
  single_bank_graph: ComparisonGraph;
  shared_graph: ComparisonGraph;
  differences: {
    common_node_ids: string[];
    new_node_ids: string[];
    limit_affected_node_ids: string[];
    common_edge_ids: string[];
    new_edge_ids: string[];
    limit_affected_edge_ids: string[];
    newly_visible_banks: string[];
    additional_connections: number;
    additional_connections_shown: number;
    additional_edges: number;
    new_nodes_by_hop: Record<string, number>;
    closer_in_shared_view: number;
    neighbourhood_size_change: number;
    note: string;
  };
}

export interface RelatedGroup {
  group: string;
  bank_id: string;
  cluster_id: string;
  overlap: number;
  jaccard: number;
  significant: boolean;
  is_suspicious_in_bank_view: boolean;
}

export interface SharedCluster {
  cluster_id: string;
  label: string;
  member_count: number;
  suspicious_member_count: number;
  bank_count: number;
  bank_ids: string[];
  suspicious_member_banks: string[];
  internal_transaction_count: number;
  total_transaction_volume: number;
  cluster_risk: number | null;
  flagged_account_count: number;
  single_bank_flagged_count: number;
  newly_flagged_count: number;
  single_bank_groups: number;
  merged: boolean;
  related_single_bank_clusters: RelatedGroup[];
  membership_overlap: { members_in_suspicious_single_bank_clusters: number; share_in_suspicious_single_bank_clusters: number | null; matched_members: number };
  newly_visible_connections: number;
  newly_visible_connection_value: number;
  internal_pairs: number;
  cross_bank_internal_pairs: number;
  comparison_tags: string[];
}

export interface SingleBankCluster {
  group: string;
  bank_id: string;
  cluster_id: string;
  label: string;
  own_member_count: number;
  community_size_in_bank_view: number;
  suspicious_member_count: number;
  cluster_risk: number | null;
  fragmented: boolean;
  comparison_status: 'matched' | 'fragmented' | 'not_suspicious_in_shared_view';
  related_shared_clusters: { cluster_id: string; overlap: number; jaccard: number; significant: boolean; is_suspicious_in_shared_view: boolean }[];
}

export interface ClusterList extends Scoped {
  summary: {
    single_bank_suspicious_clusters: number;
    shared_suspicious_clusters: number;
    cross_bank_suspicious_clusters: number;
    merged_shared_clusters: number;
    new_in_shared_view: number;
    fragmented_single_bank_clusters: number;
    matching_method: string;
  };
  shared_clusters: SharedCluster[];
  single_bank_clusters: SingleBankCluster[];
}

export interface ClusterMember {
  id: string;
  account_id: string;
  bank_id: string;
  account_type: string;
  shared_risk_score: number | null;
  shared_risk_level: DetectionLevel | null;
  single_bank_risk_score: number | null;
  single_bank_risk_level: DetectionLevel | null;
  risk_delta: number | null;
  comparison_status: ComparisonStatus;
  shared_flagged: boolean | null;
  single_bank_flagged: boolean | null;
  single_bank_group: string | null;
  suspicious_member: boolean;
}

export interface ClusterEdge {
  id: string;
  source: string;
  target: string;
  transaction_count: number;
  total_amount: number;
  cross_bank: boolean;
  first_timestamp: string;
  last_timestamp: string;
  connects_separate_groups: boolean;
}

export interface ClusterDetail extends SharedCluster, Scoped {
  nodes: ClusterMember[];
  edges: ClusterEdge[];
  edges_truncated: boolean;
  max_edges: number;
  bank_breakdown: { bank_id: string; members: number; suspicious_members: number; shared_flagged: number; single_bank_flagged: number; single_bank_groups: string[] }[];
}

export interface BankComparison {
  bank_id: string;
  bank_name: string;
  eligible_accounts: number;
  compared_accounts: number;
  insufficient_data_accounts: number;
  single_bank_flagged: number;
  shared_flagged: number;
  newly_flagged: number;
  flagged_in_both: number;
  no_longer_flagged: number;
  net_flagged_change: number;
  average_single_bank_risk: number | null;
  average_shared_risk: number | null;
  average_risk_delta: number | null;
  transactions_visible_to_bank: number;
  transactions_not_visible_to_bank: number;
  connected_bank_count: number;
}

export interface BankComparisonList extends Scoped { items: BankComparison[] }

export type HighlightType = 'newly_flagged' | 'largest_graph_score_increase' | 'most_new_connections' | 'largest_risk_reduction'
  | 'largest_risk_increase' | 'multi_bank_suspicious_community';

export interface Highlight {
  type: HighlightType;
  title: string;
  account_id: string | null;
  bank_id: string | null;
  cluster_id: string | null;
  summary: string;
}

export interface HighlightList extends Scoped { items: Highlight[] }

interface Confusion { true_positives: number; true_negatives: number; false_positives: number; false_negatives: number }
interface EvaluationView {
  flagged_accounts: number;
  confusion_matrix: Confusion;
  metrics: { precision: number | null; recall: number | null; f1_score: number | null };
  ranking?: { roc_auc: number | null; average_precision: number | null };
}
interface RingSummary { structurally_matched: number; planted_rings: number; rings_with_flagged_member: number }

export interface EvaluationComparison {
  threshold: number;
  population: { evaluated_accounts: number; actual_mules: number };
  single_bank: EvaluationView;
  shared: EvaluationView;
  rings: { single_bank: RingSummary; shared: RingSummary };
  differences: {
    additional_mules_detected: number;
    previously_detected_mules_missed: number;
    new_false_positives: number;
    false_positives_removed: number;
    mules_detected_in_both: number;
    flagged_change: number;
    precision_change_pp: number | null;
    recall_change_pp: number | null;
    f1_score_change_pp: number | null;
  };
  scope: { simulation_id: string; batch_id: string };
  evaluation_scope: 'global' | 'bank';
  bank_id: string | null;
  interpretation_note?: string;
  data_note?: string;
}
