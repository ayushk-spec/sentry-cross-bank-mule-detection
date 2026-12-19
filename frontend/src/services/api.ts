import type { Account, ActivityPoint, Bank, Edge, Neighbourhood, Scope, Simulation, SimulationConfig, Stats } from '../types/fin06';
import type { AccountDetection, AccountSearch, DetectionNetwork, DetectionScope, DetectionState, DetectionStatus, DetectionSummary, Fingerprint, HeatmapResult, NetworkDepth, ScopedResult, TransactionPage } from '../types/detection';
import type { BankEvaluationList, CurvesResponse, EvaluationContext, EvaluationMode, EvaluationScope, EvaluationStatus, FalsePositiveBreakdown, OptimalThreshold, PatternList, RingEvaluation, ThresholdSweep, ViewComparison } from '../types/evaluation';
import type { AccountReview, ActionResult, AuditEvent, AuditPage, AuditQuery, AuditSummary, CasePage, CaseQuery, ExportDataset, NoteRequest, NoteResult, ReasonCatalogue, ReviewActionRequest, ReviewCaseDetail, ReviewSummary } from '../types/review';
import type { BankComparisonList, ClusterDetail, ClusterList, ComparisonContext, ComparisonDepth, ComparisonDetail, ComparisonNetwork, ComparisonPage, ComparisonStatusPayload, ComparisonSummary, EvaluationComparison, HighlightList, Scoped } from '../types/comparison';

const configuredBase = import.meta.env.VITE_API_BASE_URL?.trim();
export const apiConfigured = Boolean(configuredBase);
const apiBase = configuredBase?.replace(/\/+$/, '') ?? '';

export class ApiError extends Error {
  constructor(message: string, public status?: number, public code?: string, public details?: unknown) {
    super(message);
    this.name = 'ApiError';
  }
}

async function request<T>(path: string, { signal, body, method, headers }: {
  signal?: AbortSignal; body?: SimulationConfig | object; method?: 'POST'; headers?: Record<string, string>;
} = {}) {
  let response: Response;
  try {
    response = await fetch(`${apiBase}${path}`, {
      signal,
      cache: 'no-store',
      headers: { ...(body ? { 'Content-Type': 'application/json', Accept: 'application/json' } : { Accept: 'application/json' }), ...headers },
      method: method ?? (body ? 'POST' : 'GET'),
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch (error) {
    if (signal?.aborted) throw error;
    throw new ApiError('The backend could not be reached. Check the API URL and try again.');
  }
  if (!response.ok) {
    const payload = await response.json().catch(() => null) as { error?: { code?: string; message?: string; details?: unknown } } | null;
    throw new ApiError(payload?.error?.message ?? `The backend returned HTTP ${response.status}.`, response.status, payload?.error?.code, payload?.error?.details);
  }
  try {
    return await response.json() as T;
  } catch (error) {
    if (signal?.aborted) throw error;
    throw new ApiError('The backend returned an unexpected response. Check that the API URL points to SENTRY.');
  }
}

export type Params = Record<string, string | number | boolean | undefined>;

function route(path: string, query: Params) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) if (value !== undefined) params.set(key, String(value));
  return `${path}?${params}`;
}

interface SimulationPayload { simulation_id: string; seed: number; bank_count: number; simulation_days: number }
interface BankPayload { bank_id: string; bank_name: string; account_count: number }
interface OverviewPayload {
  simulation_id: string;
  total_transactions: number;
  total_accounts: number;
  flagged_accounts: number | null;
  rings_detected: number | null;
  precision: number | null;
  recall: number | null;
  detection_status: string;
}
interface ActivityPayload { simulation_id: string; days: { date: string; transaction_count: number }[] }
interface AccountPayload { account_id: string; pseudonymous_id: string; bank_id: string; bank_name: string; account_type: string }
interface AccountDetailPayload extends AccountPayload { stats: { incoming_count: number; outgoing_count: number } }
function simulation(data: SimulationPayload): Simulation {
  return { id: data.simulation_id, seed: data.seed, bankCount: data.bank_count, days: data.simulation_days };
}

function ensureVersion(expected: string, actual: string) {
  if (expected !== actual) throw new ApiError('The active simulation changed. Refresh the simulation and try again.');
}

async function transactions(scope: Scope, query: Params, signal: AbortSignal) {
  const bank = scope.mode === 'single_bank' ? { bank_id: scope.bankId } : {};
  const page = await request<TransactionPage>(route('/api/transactions', { ...query, ...bank, visibility_mode: scope.mode }), { signal });
  const isShared = scope.mode === 'shared';
  if (page.visibility_mode !== scope.mode || page.viewer_bank_id !== (isShared ? null : scope.bankId)
      || page.identifier_type !== (isShared ? 'pseudonymous_id' : 'account_id')) {
    throw new ApiError('The response does not match the selected visibility scope.');
  }
  if (page.currency !== 'INR' || page.amount_unit !== 'paise') throw new ApiError('The transaction currency or amount unit is unsupported.');
  return page;
}

const DETECTION = '/api/detection';
const detectionAccountPath = (accountId: string) => `/accounts/${encodeURIComponent(accountId)}`;

async function detectionResult<T extends ScopedResult>(path: string, scope: DetectionScope, query: Params, signal: AbortSignal) {
  const data = await request<T>(route(`${DETECTION}${path}`, {
    ...query,
    visibility_mode: scope.mode,
    bank_id: scope.mode === 'single_bank' ? scope.bankId : undefined,
  }), { signal });
  if (data.scope.visibility_mode !== scope.mode || data.scope.bank_id !== (scope.mode === 'single_bank' ? scope.bankId : null)
      || data.scope.batch_id !== scope.batchId || data.scope.run_id !== scope.runId) {
    throw new ApiError('The detection run or visibility scope changed. Refresh detection status and try again.', 409, 'detection_scope_changed');
  }
  return data;
}

const COMPARISON = '/api/comparison';

/** Reads a comparison endpoint for the active simulation and rejects results from another run. */
async function comparisonResult<T extends Scoped>(path: string, context: ComparisonContext, query: Params, signal: AbortSignal) {
  const data = await request<T>(route(`${COMPARISON}${path}`, { ...query, simulation_id: context.simulationId, threshold: context.threshold }), { signal });
  if (data.scope.simulation_id !== context.simulationId || data.scope.batch_id !== context.batchId || data.scope.shared_run_id !== context.sharedRunId) {
    throw new ApiError('The detection results changed. Refresh the comparison and try again.', 409, 'comparison_scope_changed');
  }
  return data;
}

export interface ComparisonAccountQuery {
  bankId?: string;
  search?: string;
  status?: string;
  singleFlagged?: boolean;
  sharedFlagged?: boolean;
  sort?: string;
  page?: number;
  pageSize?: number;
}

const comparisonAccountPath = (accountId: string) => `/accounts/${encodeURIComponent(accountId)}`;

export const comparisonApi = {
  async status(simulationId: string, signal: AbortSignal) {
    const status = await request<ComparisonStatusPayload>(`${COMPARISON}/status`, { signal });
    if (status.simulation_id) ensureVersion(simulationId, status.simulation_id);
    return status;
  },
  summary: (context: ComparisonContext, bankId: string | undefined, signal: AbortSignal) =>
    comparisonResult<ComparisonSummary>('/summary', context, { bank_id: bankId }, signal),
  accounts: (context: ComparisonContext, query: ComparisonAccountQuery, signal: AbortSignal) =>
    comparisonResult<ComparisonPage>('/accounts', context, {
      bank_id: query.bankId, account_id: query.search || undefined, status: query.status, single_bank_flagged: query.singleFlagged,
      shared_flagged: query.sharedFlagged, sort: query.sort, page: query.page, page_size: query.pageSize,
    }, signal),
  newlyFlagged: (context: ComparisonContext, bankId: string | undefined, pageSize: number, signal: AbortSignal) =>
    comparisonResult<ComparisonPage>('/newly-flagged', context, { bank_id: bankId, page_size: pageSize }, signal),
  account: (context: ComparisonContext, accountId: string, signal: AbortSignal) =>
    comparisonResult<ComparisonDetail>(comparisonAccountPath(accountId), context, {}, signal),
  network: (context: ComparisonContext, accountId: string, depth: ComparisonDepth, signal: AbortSignal) =>
    comparisonResult<ComparisonNetwork>(`${comparisonAccountPath(accountId)}/network`, context,
      { depth, max_nodes: depth === 3 ? 110 : 84, max_edges: depth === 3 ? 260 : 210 }, signal),
  clusters: (context: ComparisonContext, bankId: string | undefined, signal: AbortSignal) =>
    comparisonResult<ClusterList>('/clusters', context, { bank_id: bankId }, signal),
  cluster: (context: ComparisonContext, clusterId: string, signal: AbortSignal) =>
    comparisonResult<ClusterDetail>(`/clusters/${encodeURIComponent(clusterId)}`, context, { max_edges: 320 }, signal),
  banks: (context: ComparisonContext, signal: AbortSignal) => comparisonResult<BankComparisonList>('/banks', context, {}, signal),
  highlights: (context: ComparisonContext, signal: AbortSignal) => comparisonResult<HighlightList>('/highlights', context, {}, signal),
  async evaluation(context: ComparisonContext, bankId: string | undefined, signal: AbortSignal) {
    const data = await request<EvaluationComparison>(route('/api/evaluation/comparison', {
      simulation_id: context.simulationId, threshold: context.threshold, bank_id: bankId,
    }), { signal });
    if (data.scope.simulation_id !== context.simulationId || data.scope.batch_id !== context.batchId) {
      throw new ApiError('The evaluation results belong to another detection run.', 409, 'comparison_scope_changed');
    }
    return data;
  },
};

const EVALUATION = '/api/evaluation';

/**
 * Reads an evaluation endpoint for the active simulation and rejects results from another detection run,
 * so statistics from different simulations or batches are never combined.
 */
async function evaluationResult<T extends { scope: EvaluationScope }>(path: string, context: EvaluationContext, query: Params, signal: AbortSignal) {
  const data = await request<T>(route(`${EVALUATION}${path}`, { ...query, simulation_id: context.simulationId }), { signal });
  if (data.scope.simulation_id !== context.simulationId || data.scope.batch_id !== context.batchId
      || data.scope.shared_run_id !== context.sharedRunId || data.scope.configuration_version !== context.configurationVersion) {
    throw new ApiError('The detection results changed. Refresh the evaluation and try again.', 409, 'evaluation_scope_changed');
  }
  return data;
}

export interface EvaluationSnapshot {
  threshold: number;
  precision: number | null;
  recall: number | null;
  f1: number | null;
  verifiedRings: number;
  plantedRings: number;
  singleRecall: number | null;
  recallChangePp: number | null;
}

export const evaluationApi = {
  /** Headline figures at the operational threshold for the Overview page. */
  async snapshot(simulationId: string, signal: AbortSignal): Promise<EvaluationSnapshot> {
    const data = await request<ViewComparison>(route(`${EVALUATION}/comparison`, { simulation_id: simulationId }), { signal });
    ensureVersion(simulationId, data.scope.simulation_id);
    return {
      threshold: data.threshold,
      precision: data.shared.metrics.precision,
      recall: data.shared.metrics.recall,
      f1: data.shared.metrics.f1_score,
      verifiedRings: data.rings.shared.structurally_matched,
      plantedRings: data.rings.shared.planted_rings,
      singleRecall: data.single_bank.metrics.recall,
      recallChangePp: data.differences.recall_change_pp ?? null,
    };
  },
  async status(simulationId: string, signal: AbortSignal) {
    const status = await request<EvaluationStatus>(route(`${EVALUATION}/status`, { simulation_id: simulationId }), { signal });
    ensureVersion(simulationId, status.simulation_id);
    return status;
  },
  sweep: (context: EvaluationContext, mode: EvaluationMode, bankId: string | undefined, signal: AbortSignal) =>
    evaluationResult<ThresholdSweep>('/threshold-sweep', context, { visibility_mode: mode, bank_id: bankId, step: 1 }, signal),
  optimal: (context: EvaluationContext, mode: EvaluationMode, signal: AbortSignal) =>
    evaluationResult<OptimalThreshold>('/optimal-threshold', context, { visibility_mode: mode }, signal),
  comparison: (context: EvaluationContext, threshold: number, bankId: string | undefined, signal: AbortSignal) =>
    evaluationResult<ViewComparison>('/comparison', context, { threshold, bank_id: bankId }, signal),
  falsePositives: (context: EvaluationContext, threshold: number, bankId: string | undefined, signal: AbortSignal) =>
    evaluationResult<FalsePositiveBreakdown>('/false-positives', context, { threshold, bank_id: bankId, top_reasons: 4 }, signal),
  patterns: (context: EvaluationContext, threshold: number, bankId: string | undefined, signal: AbortSignal) =>
    evaluationResult<PatternList>('/patterns', context, { threshold, bank_id: bankId }, signal),
  rings: (context: EvaluationContext, threshold: number, bankId: string | undefined, signal: AbortSignal) =>
    evaluationResult<RingEvaluation>('/rings', context, { threshold, bank_id: bankId }, signal),
  curves: (context: EvaluationContext, bankId: string | undefined, signal: AbortSignal) =>
    evaluationResult<CurvesResponse>('/curves', context, { bank_id: bankId }, signal),
  banks: (context: EvaluationContext, threshold: number, signal: AbortSignal) =>
    evaluationResult<BankEvaluationList>('/banks', context, { threshold }, signal),
};

const REVIEWS = '/api/reviews';
const AUDIT = '/api/audit';
const casePath = (caseId: string) => `${REVIEWS}/cases/${encodeURIComponent(caseId)}`;

function caseParams(query: CaseQuery): Params {
  return {
    simulation_id: query.simulationId, run_scope: query.runScope, account_id: query.accountId, bank_id: query.bankId, status: query.status,
    priority: query.priority, visibility_mode: query.visibilityMode, created_from: query.createdFrom, created_to: query.createdTo,
    sort: query.sort, page: query.page, page_size: query.pageSize,
  };
}

function auditParams(query: AuditQuery): Params {
  return {
    simulation_id: query.allSimulations ? undefined : query.simulationId, all_simulations: query.allSimulations || undefined,
    account_id: query.accountId, case_id: query.caseId, bank_id: query.bankId, analyst_id: query.analystId, event_type: query.eventType,
    updated_status: query.updatedStatus, priority: query.priority, visibility_mode: query.visibilityMode, start: query.start, end: query.end,
    order: query.order, page: query.page, page_size: query.pageSize,
  };
}

/** Rejects review data that belongs to another simulation than the one requested. */
function ensureSimulation<T extends { simulation_id: string | null }>(data: T, simulationId: string | undefined) {
  if (simulationId && data.simulation_id && data.simulation_id !== simulationId) {
    throw new ApiError('The review data belongs to another simulation. Refresh and try again.', 409, 'review_scope_changed');
  }
  return data;
}

export const reviewApi = {
  reasons: (signal: AbortSignal) => request<ReasonCatalogue>(`${REVIEWS}/reasons`, { signal }),
  async summary(query: CaseQuery, signal: AbortSignal) {
    return ensureSimulation(await request<ReviewSummary>(route(`${REVIEWS}/summary`, caseParams(query)), { signal }), query.simulationId);
  },
  async cases(query: CaseQuery, signal: AbortSignal) {
    return ensureSimulation(await request<CasePage>(route(`${REVIEWS}/cases`, caseParams(query)), { signal }), query.simulationId);
  },
  case: (caseId: string, signal: AbortSignal) => request<ReviewCaseDetail>(casePath(caseId), { signal }),
  /** The account's case in one detection run. Read-only: the backend never opens a case here. */
  async account(scope: DetectionScope, accountId: string, signal: AbortSignal) {
    const data = await request<AccountReview>(route(`${REVIEWS}/accounts/${encodeURIComponent(accountId)}`, {
      simulation_id: scope.simulationId, visibility_mode: scope.mode, bank_id: scope.mode === 'single_bank' ? scope.bankId : undefined,
      detection_run_id: scope.runId,
    }), { signal });
    if (data.simulation_id !== scope.simulationId || data.detection_run_id !== scope.runId) {
      throw new ApiError('The detection run changed. Refresh the investigation and try again.', 409, 'review_scope_changed');
    }
    return data;
  },
  act: (caseId: string, request_: ReviewActionRequest, idempotencyKey: string) =>
    request<ActionResult>(`${casePath(caseId)}/${request_.action}`, { body: request_.body, method: 'POST', headers: { 'Idempotency-Key': idempotencyKey } }),
  addNote: (caseId: string, body: NoteRequest, idempotencyKey: string) =>
    request<NoteResult>(`${casePath(caseId)}/notes`, { body, method: 'POST', headers: { 'Idempotency-Key': idempotencyKey } }),
};

export interface CsvDownload { blob: Blob; filename: string; rows: number | null }

export const auditApi = {
  async events(query: AuditQuery, signal: AbortSignal) {
    return ensureSimulation(await request<AuditPage>(route(AUDIT, auditParams(query)), { signal }), query.allSimulations ? undefined : query.simulationId);
  },
  async summary(query: AuditQuery, signal: AbortSignal) {
    return ensureSimulation(await request<AuditSummary>(route(`${AUDIT}/summary`, auditParams(query)), { signal }), query.allSimulations ? undefined : query.simulationId);
  },
  event: (eventId: string, signal: AbortSignal) => request<AuditEvent>(`${AUDIT}/${encodeURIComponent(eventId)}`, { signal }),
  caseHistory: (caseId: string, signal: AbortSignal) => request<AuditEvent[]>(`${AUDIT}/cases/${encodeURIComponent(caseId)}`, { signal }),
  /** Every matching record as CSV (not just one page). The backend names the file and records the export. */
  async exportCsv(query: AuditQuery, dataset: ExportDataset): Promise<CsvDownload> {
    const filters: AuditQuery = { ...query, page: undefined, pageSize: undefined, order: undefined };
    let response: Response;
    try {
      response = await fetch(`${apiBase}${route(`${AUDIT}/export`, { ...auditParams(filters), dataset })}`, { cache: 'no-store', headers: { Accept: 'text/csv' } });
    } catch {
      throw new ApiError('The backend could not be reached, so the CSV was not exported.');
    }
    if (!response.ok) {
      const payload = await response.json().catch(() => null) as { error?: { code?: string; message?: string } } | null;
      throw new ApiError(payload?.error?.message ?? `The export failed with HTTP ${response.status}.`, response.status, payload?.error?.code);
    }
    const disposition = response.headers.get('Content-Disposition') ?? '';
    const filename = /filename="?([^";]+)"?/i.exec(disposition)?.[1] ?? `SENTRY_Audit_Log_${new Date().toISOString().slice(0, 10)}.csv`;
    const rows = Number(response.headers.get('X-Export-Rows'));
    return { blob: await response.blob(), filename, rows: Number.isFinite(rows) && response.headers.has('X-Export-Rows') ? rows : null };
  },
};

export const api = {
  transactions,

  async detectionStatus(simulationId: string, signal: AbortSignal) {
    const status = await request<DetectionStatus>(`${DETECTION}/status`, { signal });
    ensureVersion(simulationId, status.simulation_id);
    return status;
  },

  async runDetection(simulationId: string) {
    const data = await request<{ simulation_id: string; batch_id: string; status: DetectionState }>(`${DETECTION}/run`, { method: 'POST' });
    ensureVersion(simulationId, data.simulation_id);
    return data;
  },

  heatmap: (scope: DetectionScope, signal: AbortSignal) => detectionResult<HeatmapResult>('/heatmap', scope, { threshold: scope.threshold }, signal),
  detectionSummary: (scope: DetectionScope, signal: AbortSignal) => detectionResult<DetectionSummary>('/summary', scope, { threshold: scope.threshold }, signal),
  scoredAccounts: (scope: DetectionScope, accountId: string, signal: AbortSignal) => detectionResult<AccountSearch>('/accounts', scope, {
    search: accountId, page_size: 10, threshold: scope.threshold,
  }, signal),
  detectionAccount: (scope: DetectionScope, accountId: string, signal: AbortSignal) => detectionResult<AccountDetection>(detectionAccountPath(accountId), scope, { threshold: scope.threshold }, signal),
  fingerprint: (scope: DetectionScope, accountId: string, signal: AbortSignal) => detectionResult<Fingerprint>(`${detectionAccountPath(accountId)}/fingerprint`, scope, {}, signal),
  detectionNetwork: (scope: DetectionScope, accountId: string, hops: NetworkDepth, signal: AbortSignal) => detectionResult<DetectionNetwork>(`${detectionAccountPath(accountId)}/network`, scope,
    { threshold: scope.threshold, hops, max_nodes: hops === 1 ? 42 : 76, max_edges: hops === 1 ? 75 : 132 }, signal),

  health: (signal: AbortSignal) => request<{ status: string; database: string; active_simulation_id: string | null;
    demo_mode?: boolean; generation_limits?: Record<string, { min: number; max: number }> }>('/api/health', { signal }),

  async current(signal: AbortSignal) {
    return simulation(await request<SimulationPayload>('/api/simulation/current', { signal }));
  },

  async generate(body: SimulationConfig) {
    return simulation(await request<SimulationPayload>('/api/simulation/generate', { body }));
  },

  async banks(signal: AbortSignal): Promise<Bank[]> {
    const payload = await request<BankPayload[]>('/api/banks', { signal });
    return payload.map((bank) => ({ id: bank.bank_id, name: bank.bank_name, accountCount: bank.account_count }));
  },

  async stats(scope: Scope, banks: Bank[], signal: AbortSignal): Promise<Stats> {
    if (scope.mode === 'single_bank') {
      const bank = banks.find(({ id }) => id === scope.bankId);
      if (!bank) throw new ApiError('The selected bank is unavailable.');
      const page = await transactions(scope, { page_size: 1 }, signal);
      return { transactions: page.total, accounts: bank.accountCount, flagged: null, rings: null, precision: null, recall: null };
    }
    const data = await request<OverviewPayload>('/api/overview', { signal });
    ensureVersion(scope.simulationId, data.simulation_id);
    return {
      transactions: data.total_transactions,
      accounts: data.total_accounts,
      flagged: data.flagged_accounts,
      rings: data.rings_detected,
      precision: data.precision,
      recall: data.recall,
    };
  },

  async activity(scope: Scope, signal: AbortSignal): Promise<ActivityPoint[]> {
    const data = await request<ActivityPayload>('/api/overview/activity', { signal });
    ensureVersion(scope.simulationId, data.simulation_id);
    return data.days.map(({ date, transaction_count }) => ({ date, count: transaction_count }));
  },

  async search(scope: Scope, search: string, signal: AbortSignal): Promise<Account[]> {
    const bank = scope.mode === 'single_bank' ? { bank_id: scope.bankId } : {};
    const data = await request<{ items: AccountPayload[] }>(route('/api/accounts', { page_size: 8, search, ...bank }), { signal });
    return data.items.map((item) => ({
      id: scope.mode === 'shared' ? item.pseudonymous_id : item.account_id,
      bankId: item.bank_id,
      bank: item.bank_name,
      type: item.account_type,
    }));
  },

  async detail(scope: Scope, account: Account, signal: AbortSignal): Promise<number | undefined> {
    if (scope.mode !== 'single_bank' || scope.bankId !== account.bankId) return;
    const data = await request<AccountDetailPayload>(`/api/accounts/${encodeURIComponent(account.id)}`, { signal });
    return data.stats.incoming_count + data.stats.outgoing_count;
  },

  async neighbourhood(scope: Scope, account: Account, banks: Bank[], signal: AbortSignal): Promise<Neighbourhood> {
    const page = await transactions(scope, { account_id: account.id, page_size: 64, sort: 'desc' }, signal);

    const names = new Map(banks.map((bank) => [bank.id, bank.name]));
    const nodes = new Map<string, Account>([[account.id, account]]);
    const grouped = new Map<string, Edge>();
    for (const item of page.items) {
      const source = item.sender_id;
      const target = item.receiver_id;
      const other = source === account.id ? target : source;
      const otherBank = source === account.id ? item.receiver_bank_id : item.sender_bank_id;
      if (source !== account.id && target !== account.id) continue;
      if (!nodes.has(other)) nodes.set(other, { id: other, bankId: otherBank, bank: names.get(otherBank) ?? otherBank });
      const key = `${source}:${target}`;
      const edge = grouped.get(key) ?? { id: key, source, target, crossBank: item.is_cross_bank, amountPaise: 0, transfers: [] };
      edge.amountPaise += item.amount;
      edge.transfers.push({ id: item.transaction_id, date: item.timestamp, channel: item.transaction_channel, amountPaise: item.amount });
      grouped.set(key, edge);
    }

    const amounts = new Map<string, number>();
    for (const edge of grouped.values()) {
      const counterparty = edge.source === account.id ? edge.target : edge.source;
      amounts.set(counterparty, (amounts.get(counterparty) ?? 0) + edge.amountPaise);
    }
    const best = [...amounts.entries()].sort((left, right) => right[1] - left[1]).slice(0, 11);
    const visible = new Set([account.id, ...best.map(([id]) => id)]);
    return {
      centre: account,
      nodes: [...nodes.values()].filter(({ id }) => visible.has(id)),
      edges: [...grouped.values()].filter(({ source, target }) => visible.has(source) && visible.has(target)),
      totalTransactions: page.total,
      sampledTransactions: page.items.length,
    };
  },
};
