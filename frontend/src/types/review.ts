import type { Visibility } from './fin06';
import type { DetectionLevel } from './detection';

/** Phase 5 human review and audit log, mirroring backend-phase5 app/schemas/review.py and audit.py. */
export type ReviewStatus = 'PENDING' | 'UNDER_REVIEW' | 'DISMISSED' | 'ESCALATED' | 'REOPENED';
export type ReviewPriority = 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL';
export type ReviewAction = 'start' | 'dismiss' | 'escalate' | 'reopen' | 'change_priority' | 'add_note';
export type DecisionType = 'START_REVIEW' | 'DISMISS' | 'ESCALATE' | 'REOPEN' | 'PRIORITY_CHANGE';
export type AuditEventType = 'CASE_CREATED' | 'REVIEW_STARTED' | 'CASE_DISMISSED' | 'CASE_ESCALATED' | 'CASE_REOPENED'
  | 'NOTE_ADDED' | 'PRIORITY_CHANGED' | 'REPORT_EXPORTED';

export const REVIEW_STATUSES: ReviewStatus[] = ['PENDING', 'UNDER_REVIEW', 'DISMISSED', 'ESCALATED', 'REOPENED'];
export const REVIEW_PRIORITIES: ReviewPriority[] = ['LOW', 'MEDIUM', 'HIGH', 'CRITICAL'];
export const AUDIT_EVENT_TYPES: AuditEventType[] = ['CASE_CREATED', 'REVIEW_STARTED', 'CASE_DISMISSED', 'CASE_ESCALATED',
  'CASE_REOPENED', 'NOTE_ADDED', 'PRIORITY_CHANGED', 'REPORT_EXPORTED'];

export interface Analyst {
  analyst_id: string;
  display_name: string;
  role: string;
  simulated_identity: boolean;
}

export interface LatestDecision {
  decision_id: string;
  decision_type: DecisionType;
  reason_code: string | null;
  reason_label: string | null;
  updated_status: ReviewStatus;
  created_at: string;
}

/** One case as listed in queues (CaseSummary). Scores are the detection snapshot taken when the case opened. */
export interface ReviewCase {
  case_id: string;
  simulation_id: string;
  batch_id: string;
  detection_run_id: string;
  configuration_version: string;
  account_id: string;
  bank_id: string;
  account_type: string;
  visibility_mode: Visibility;
  scope_bank_id: string | null;
  status: ReviewStatus;
  priority: ReviewPriority | null;
  initial_risk_score: number;
  risk_level: DetectionLevel;
  behaviour_score: number | null;
  graph_score: number | null;
  primary_reason: string | null;
  reason_codes: string[];
  cluster_id: string | null;
  assigned_analyst: Analyst | null;
  latest_decision: LatestDecision | null;
  previous_case_id: string | null;
  created_at: string;
  updated_at: string;
  reviewed_at: string | null;
  version: number;
  is_current_run: boolean;
  simulation_active: boolean;
  available_actions: ReviewAction[];
}

export interface ReviewDecision {
  decision_id: string;
  case_id: string;
  decision_type: DecisionType;
  reason_code: string | null;
  reason_label: string | null;
  priority: ReviewPriority | null;
  notes: string | null;
  previous_status: ReviewStatus;
  updated_status: ReviewStatus;
  case_version: number;
  analyst: Analyst;
  risk_score_snapshot: number;
  behavioural_score_snapshot: number | null;
  graph_score_snapshot: number | null;
  created_at: string;
}

export interface InvestigationNote {
  note_id: string;
  case_id: string;
  analyst: Analyst;
  content: string;
  referenced_note_id: string | null;
  created_at: string;
}

export interface EvidenceReason {
  code: string;
  title: string;
  severity: string;
  source: string;
  contribution: number;
  is_primary: boolean;
  description: string;
}

export interface AuditEvent {
  event_id: string;
  sequence: number;
  action_type: AuditEventType;
  case_id: string | null;
  simulation_id: string | null;
  batch_id: string | null;
  detection_run_id: string | null;
  account_id: string | null;
  bank_id: string | null;
  visibility_mode: Visibility | null;
  analyst_id: string;
  analyst_name: string;
  analyst_role: string;
  previous_status: ReviewStatus | null;
  updated_status: ReviewStatus | null;
  priority: ReviewPriority | null;
  reason_code: string | null;
  notes: string | null;
  note_id: string | null;
  decision_id: string | null;
  risk_score: number | null;
  behaviour_score: number | null;
  graph_score: number | null;
  risk_level: DetectionLevel | null;
  reason_codes: string[] | null;
  cluster_id: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface ReviewCaseDetail extends ReviewCase {
  account: { account_id: string; bank_id: string; bank_name: string | null; account_type: string; pseudonymous_id: string | null; available: boolean };
  evidence: {
    risk_score: number; risk_level: DetectionLevel; behaviour_score: number | null; graph_score: number | null; flag_threshold: number;
    cluster_id: string | null; primary_reason: string | null; reason_codes: string[]; reasons: EvidenceReason[]; evidence_complete: boolean | null;
  };
  decisions: ReviewDecision[];
  notes: InvestigationNote[];
  history: AuditEvent[];
  simulation_note: string;
}

interface Paged<T> { items: T[]; total: number; page: number; page_size: number; pages: number }

export interface CasePage extends Paged<ReviewCase> {
  simulation_id: string;
  run_scope: 'current' | 'all';
  batch_id: string | null;
}

export interface AuditPage extends Paged<AuditEvent> { simulation_id: string | null }

export interface ReviewSummary {
  simulation_id: string;
  run_scope: 'current' | 'all';
  batch_id: string | null;
  total_cases: number;
  unique_accounts: number;
  pending: number;
  under_review: number;
  dismissed: number;
  escalated: number;
  reopened: number;
  critical_escalations: number;
  high_priority_escalations: number;
  reviewed_cases: number;
  completion_percentage: number | null;
  by_visibility_mode: Record<Visibility, number>;
  by_priority: Record<ReviewPriority, number>;
  note: string;
}

export interface AuditSummary {
  simulation_id: string | null;
  total_events: number;
  events_by_type: Record<AuditEventType, number>;
  total_review_decisions: number;
  total_dismissals: number;
  total_escalations: number;
  total_reopenings: number;
  total_notes: number;
  total_exports: number;
  cases_with_events: number;
  cases_ever_dismissed: number;
  cases_ever_escalated: number;
  cases_ever_reopened: number;
  analysts_involved: number;
  first_event_at: string | null;
  last_event_at: string | null;
  recent_activity: AuditEvent[];
  note: string;
}

export interface AccountReview {
  account_id: string;
  simulation_id: string;
  visibility_mode: Visibility;
  scope_bank_id: string | null;
  detection_run_id: string | null;
  flagged: boolean | null;
  case: ReviewCase | null;
  message: string;
  history: ReviewCase[];
}

export interface ReasonOption { code: string; label: string; notes_required: boolean }

export interface ReasonCatalogue {
  dismissal: ReasonOption[];
  escalation: ReasonOption[];
  reopen: ReasonOption[];
  priorities: ReasonOption[];
  statuses: ReviewStatus[];
  transitions: Record<ReviewStatus, ReviewStatus[]>;
  note_max_length: number;
  meaningful_notes_min_length: number;
  analyst: Analyst;
}

export interface ActionResult { case: ReviewCase; decision: ReviewDecision; audit_event_id: string; replayed: boolean }
export interface NoteResult { note: InvestigationNote; audit_event_id: string | null; replayed: boolean }

/** Compact review state the detection API attaches to an account (null when no case exists). */
export interface ReviewLink {
  case_id: string;
  status: ReviewStatus;
  priority: ReviewPriority | null;
  assigned_analyst_id: string | null;
  latest_decision: LatestDecision | null;
  reviewed_at: string | null;
  version: number;
  available_actions: ReviewAction[];
}

export type DecisionAction = 'start' | 'dismiss' | 'escalate' | 'reopen';

/** Request bodies. The server supplies the analyst, scores and resulting status. */
export type ReviewActionRequest =
  | { action: 'start'; body: { expected_version: number } }
  | { action: 'dismiss'; body: { expected_version: number; reason: string; notes?: string } }
  | { action: 'escalate'; body: { expected_version: number; reason: string; priority: ReviewPriority; notes: string } }
  | { action: 'reopen'; body: { expected_version: number; reason: string; notes: string } };

export interface NoteRequest { content: string; referenced_note_id?: string }

export interface CaseQuery {
  simulationId?: string;
  runScope?: 'current' | 'all';
  accountId?: string;
  bankId?: string;
  status?: ReviewStatus;
  priority?: ReviewPriority;
  visibilityMode?: Visibility;
  createdFrom?: string;
  createdTo?: string;
  sort?: string;
  page?: number;
  pageSize?: number;
}

export interface AuditQuery {
  simulationId?: string;
  allSimulations?: boolean;
  accountId?: string;
  caseId?: string;
  bankId?: string;
  analystId?: string;
  eventType?: AuditEventType;
  updatedStatus?: ReviewStatus;
  priority?: ReviewPriority;
  visibilityMode?: Visibility;
  start?: string;
  end?: string;
  order?: 'newest' | 'oldest';
  page?: number;
  pageSize?: number;
}

export type ExportDataset = 'events' | 'decisions';
