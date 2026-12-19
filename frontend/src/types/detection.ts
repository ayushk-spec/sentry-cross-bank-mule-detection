import type { Scope, Visibility } from './fin06';
import type { ReviewLink, ReviewStatus } from './review';

export type DetectionState = 'not_run' | 'queued' | 'running' | 'completed' | 'failed';
export type DetectionLevel = 'low' | 'medium' | 'elevated' | 'high' | 'critical';

export interface DetectionStatus {
  simulation_id: string;
  status: DetectionState;
  batch_id: string | null;
  results_available: boolean;
  results_batch_id: string | null;
  threshold: number;
  analysis_timestamp: string | null;
  error_message: string | null;
  available_modes: { visibility_mode: Visibility; bank_id: string | null; run_id: string; scored_accounts: number; flagged_accounts: number }[];
}

export interface DetectionScope extends Scope {
  batchId: string;
  runId: string;
  threshold: number;
}

interface ResultScope {
  visibility_mode: Visibility;
  bank_id: string | null;
  run_id: string;
  batch_id: string;
  analysis_timestamp: string;
  configuration_version: string;
}

export interface ScopedResult { scope: ResultScope }

export interface HeatmapAccount {
  account_id: string;
  bank_id: string;
  account_type: string;
  combined_score: number;
  risk_level: DetectionLevel;
  flagged: boolean;
  cluster_id: string | null;
  primary_reason: string | null;
  /** Phase 5: review state in this run; absent from older backends, null when the account has no case. */
  review_status?: ReviewStatus | null;
  case_id?: string | null;
}

export interface HeatmapResult extends ScopedResult {
  threshold: number;
  items: HeatmapAccount[];
}

export interface DetectionSummary extends ScopedResult {
  threshold: number;
  total_scored_accounts: number;
  flagged_accounts: number;
  risk_distribution: Record<DetectionLevel, number>;
}

interface ReasonBrief { code: string; title: string; severity: string }

export interface Reason extends ReasonBrief {
  description: string;
  source: string;
  contribution: number;
  is_primary: boolean;
  evidence: Record<string, unknown>;
}

export interface ScoredAccount extends HeatmapAccount {
  pseudonymous_id: string;
  behaviour_score: number | null;
  graph_score: number | null;
  anomaly_score: number | null;
}

export interface AccountDetection extends ScopedResult, ScoredAccount {
  threshold: number;
  reasons: Reason[];
  evidence_complete: boolean;
  community_size: number | null;
  feature_values: Record<string, unknown>;
  component_scores: Record<string, unknown>;
  /** Phase 5: review case for this account in this run. Never changes the scores above. */
  review?: ReviewLink | null;
}

export interface AccountSearch extends ScopedResult {
  items: ScoredAccount[];
}

export type NetworkDepth = 1 | 2;

export interface DetectionNode {
  id: string;
  account_id: string | null;
  pseudonymous_id: string;
  bank_id: string;
  account_type: string;
  external: boolean;
  scored: boolean;
  risk_score: number | null;
  risk_level: DetectionLevel | null;
  flagged: boolean | null;
  cluster_id: string | null;
  hop: number;
  is_center: boolean;
}

export interface DetectionEdge {
  id: string;
  source: string;
  target: string;
  total_amount: number;
  transaction_count: number;
  first_timestamp: string;
  last_timestamp: string;
  cross_bank: boolean;
}

export interface DetectionNetwork extends ScopedResult {
  center: string;
  truncated: boolean;
  nodes: DetectionNode[];
  edges: DetectionEdge[];
}

export interface Fingerprint extends ScopedResult {
  account_id: string;
  amount_unit: string;
  historical: Record<string, number | null>;
  recent: Record<string, number | null>;
  changes: { metric: string; direction: string; ratio?: number | null }[];
  history_sufficient: boolean;
  windows: { baseline_start: string; recent_start: string; as_of: string; baseline_days: number; recent_days: number };
}

export interface Transaction {
  transaction_id: string;
  timestamp: string;
  sender_id: string;
  receiver_id: string;
  sender_bank_id: string;
  receiver_bank_id: string;
  is_cross_bank: boolean;
  amount: number;
  transaction_channel: string;
  synthetic_device_id: string;
  synthetic_location: string;
}

export interface TransactionPage {
  items: Transaction[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
  visibility_mode: Visibility;
  viewer_bank_id: string | null;
  identifier_type: string;
  currency: string;
  amount_unit: string;
}
