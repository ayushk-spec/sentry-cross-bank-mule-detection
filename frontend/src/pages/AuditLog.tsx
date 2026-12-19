import { CircleAlert, ClipboardList, History, RefreshCw, Search, X } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { useLocation, useNavigate, useSearchParams } from 'react-router';
import { CasesTable, EventsTable, NoResults, Pagination } from '../components/audit/AuditTables';
import { EventDrawer } from '../components/audit/EventDrawer';
import { ExportMenu } from '../components/audit/ExportMenu';
import { StatusBadge } from '../components/review/ReviewBadges';
import { EmptyState, Select, Toast } from '../components/ui/Controls';
import { useBanks, useSimulation } from '../hooks/useDashboard';
import { useAuditEvents, useAuditSummary, useCases, useReasons, useReviewCase, useReviewSummary } from '../hooks/useReview';
import { ApiError } from '../services/api';
import type { Visibility } from '../types/fin06';
import type { AuditEvent, AuditEventType, AuditQuery, CaseQuery, ReviewCase, ReviewPriority, ReviewStatus } from '../types/review';
import { AUDIT_EVENT_TYPES, REVIEW_PRIORITIES, REVIEW_STATUSES } from '../types/review';
import { number } from '../utils/format';
import { dayBoundary, eventLabel, PRIORITY_LABELS, statusLabel } from '../utils/review';

const CASE_PAGE = 20;
const EVENT_PAGE = 25;
const CASE_PATTERN = /^CASE-\d{1,9}$/i;
const SORTS = ['risk_desc', 'risk_asc', 'case_id', 'updated_desc'];
const FILTER_KEYS = ['q', 'bank', 'status', 'priority', 'type', 'analyst', 'mode', 'from', 'to', 'case', 'all', 'runs'] as const;
type Tab = 'cases' | 'activity';

const pick = <T extends string>(value: string | null, allowed: readonly T[]) => allowed.includes(value as T) ? value as T : undefined;

export default function AuditLog() {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const location = useLocation();
  const simulation = useSimulation(false);
  const activeId = simulation.data?.id;
  const requested = params.get('simulation') ?? undefined;
  const simulationId = requested ?? activeId;
  const historical = Boolean(requested && activeId && requested !== activeId);
  const bankData = useBanks(activeId, false).data;
  const banks = useMemo(() => bankData ?? [], [bankData]);
  const bankNames = useMemo(() => new Map(banks.map(({ id, name }) => [id, name])), [banks]);
  const reasons = useReasons();
  const labels = useMemo(() => new Map([...(reasons.data?.dismissal ?? []), ...(reasons.data?.escalation ?? []), ...(reasons.data?.reopen ?? [])]
    .map(({ code, label }) => [code, label])), [reasons.data]);

  const tab: Tab = params.get('tab') === 'activity' ? 'activity' : 'cases';
  const term = params.get('q') ?? '';
  const [input, setInput] = useState(term);
  const bankId = params.get('bank') ?? undefined;
  const status = pick<ReviewStatus>(params.get('status'), REVIEW_STATUSES);
  const priority = pick<ReviewPriority>(params.get('priority'), REVIEW_PRIORITIES);
  const eventType = pick<AuditEventType>(params.get('type'), AUDIT_EVENT_TYPES);
  const analystId = params.get('analyst') ?? undefined;
  const mode = pick<Visibility>(params.get('mode'), ['shared', 'single_bank']);
  const from = params.get('from') ?? '';
  const to = params.get('to') ?? '';
  const caseFilter = params.get('case') ?? undefined;
  const allSimulations = tab === 'activity' && params.get('all') === '1';
  const runScope = params.get('runs') === 'all' ? 'all' : 'current';
  const sort = pick(params.get('sort'), SORTS) ?? 'risk_desc';
  const order = params.get('order') === 'oldest' ? 'oldest' : 'newest';
  const page = Math.max(1, Math.floor(Number(params.get('page')) || 1));
  const openEvent = params.get('event') ?? undefined;
  const [notice, setNotice] = useState<string>();
  const [exportError, setExportError] = useState<string>();

  const searchCase = CASE_PATTERN.test(term) ? term.toUpperCase() : undefined;
  const searchAccount = term && !searchCase ? term.toUpperCase() : undefined;
  const caseId = caseFilter ?? searchCase;

  useEffect(() => {
    if (input.trim() === term) return;
    const timer = window.setTimeout(() => change({ q: input.trim() || undefined }), 300);
    return () => window.clearTimeout(timer);
  });
  useEffect(() => {
    if (!notice) return;
    const timer = window.setTimeout(() => setNotice(undefined), 4_000);
    return () => window.clearTimeout(timer);
  }, [notice]);

  /** Updates URL filters; filter changes return to page 1 and keep any open event. */
  function change(values: Record<string, string | undefined>, keepPage = false) {
    setParams((current) => {
      const next = new URLSearchParams(current);
      for (const [name, value] of Object.entries(values)) {
        if (value) next.set(name, value);
        else next.delete(name);
      }
      if (!keepPage) next.delete('page');
      return next;
    }, { replace: true, preventScrollReset: true });
  }

  const start = from ? dayBoundary(from, false) : undefined;
  const end = to ? dayBoundary(to, true) : undefined;
  const invalidRange = Boolean(start && end && start > end);
  const caseQuery: CaseQuery = { simulationId, runScope, accountId: searchAccount, bankId, status, priority, visibilityMode: mode,
    createdFrom: invalidRange ? undefined : start, createdTo: invalidRange ? undefined : end, sort, page, pageSize: CASE_PAGE };
  const auditScope: AuditQuery = { simulationId, allSimulations };
  const auditFilters: AuditQuery = { ...auditScope, accountId: searchAccount, caseId, bankId, analystId, eventType, updatedStatus: status, priority,
    visibilityMode: mode, start: invalidRange ? undefined : start, end: invalidRange ? undefined : end };
  const eventQuery: AuditQuery = { ...auditFilters, order, page, pageSize: EVENT_PAGE };

  const summary = useReviewSummary({ simulationId, runScope, bankId, visibilityMode: mode });
  const cases = useCases(caseQuery, tab === 'cases' && !searchCase);
  const singleCase = useReviewCase(simulationId, tab === 'cases' ? searchCase : undefined);
  const events = useAuditEvents(eventQuery, tab === 'activity');
  const eventSummary = useAuditSummary(auditFilters);

  // A case-ID search reads that one case; the other filters still apply to it.
  const matchesFilters = (item: ReviewCase) => (!status || item.status === status) && (!bankId || item.bank_id === bankId)
    && (!priority || item.priority === priority) && (!mode || item.visibility_mode === mode);
  const caseRows: ReviewCase[] | undefined = searchCase ? (singleCase.data ? [singleCase.data].filter(matchesFilters) : singleCase.error ? [] : undefined) : cases.data?.items;
  const caseTotal = searchCase ? caseRows?.length ?? 0 : cases.data?.total ?? 0;
  const casePages = searchCase ? 1 : cases.data?.pages ?? 1;
  const filtered = FILTER_KEYS.some((key) => params.has(key)) || Boolean(term);
  const pageError = tab === 'cases' ? (searchCase ? (singleCase.error instanceof ApiError && singleCase.error.status === 404 ? undefined : singleCase.error) : cases.error) : events.error;
  const noSimulation = simulation.error instanceof ApiError && simulation.error.code === 'no_active_simulation';
  // A backend before Phase 5 has no review routes, so every review request returns 404.
  const unsupported = summary.error instanceof ApiError && summary.error.status === 404;

  const chipList: [key: string, text: string, show: unknown][] = [
    ['q', `${searchCase ? 'Case' : 'Account'} ${term.toUpperCase()}`, term],
    ['case', `Case ${caseFilter}`, caseFilter],
    ['bank', bankId ? bankNames.get(bankId) ?? bankId : '', bankId],
    ['status', `${tab === 'activity' ? 'Updated to' : 'Status'} ${statusLabel(status)}`, status],
    ['priority', priority ? `${PRIORITY_LABELS[priority]} priority` : '', priority],
    ['type', eventType ? eventLabel(eventType) : '', eventType && tab === 'activity'],
    ['analyst', analystId === 'SYSTEM' ? 'System' : analystId ?? '', analystId && tab === 'activity'],
    ['mode', mode === 'shared' ? 'Shared view' : 'Single-bank views', mode],
    ['from', `From ${from}`, from],
    ['to', `To ${to}`, to],
    ['all', 'All simulations', allSimulations],
    ['runs', 'All detection runs', runScope === 'all' && tab === 'cases'],
  ];
  const chips = chipList.filter(([, , show]) => Boolean(show)).map(([key, text]) => ({ key, text }));

  function clearFilters() {
    setInput('');
    change(Object.fromEntries(FILTER_KEYS.map((key) => [key, undefined])));
  }

  function investigate(target: { account_id: string | null; visibility_mode: Visibility | null; bank_id: string | null; simulation_id: string | null }, bank?: string | null) {
    if (!target.account_id || !target.visibility_mode || !target.simulation_id) return;
    const query = new URLSearchParams({ simulation: target.simulation_id });
    if (target.visibility_mode === 'single_bank') { query.set('mode', 'single_bank'); query.set('bank', bank ?? target.bank_id ?? ''); }
    void navigate(`/investigation/${encodeURIComponent(target.account_id)}?${query}`, { state: { audit: location.pathname + location.search } });
  }

  function caseHistory(id: string) {
    setInput('');
    change({ tab: 'activity', case: id, q: undefined, status: undefined, type: undefined, event: undefined, order: 'oldest' });
  }

  const cards: { key: ReviewStatus | ''; name: string; count?: number; detail?: string }[] = [
    { key: '', name: 'Total cases', count: summary.data?.total_cases, detail: summary.data ? `${number.format(summary.data.unique_accounts)} accounts` : undefined },
    { key: 'PENDING', name: 'Pending', count: summary.data?.pending, detail: 'Awaiting review' },
    { key: 'UNDER_REVIEW', name: 'Reviewing', count: summary.data?.under_review, detail: 'In progress' },
    { key: 'DISMISSED', name: 'Dismissed', count: summary.data?.dismissed, detail: 'Closed, no action' },
    { key: 'ESCALATED', name: 'Escalated', count: summary.data?.escalated, detail: summary.data ? `${summary.data.critical_escalations} critical · ${summary.data.high_priority_escalations} high` : undefined },
  ];
  const completion = summary.data?.completion_percentage;
  const selectedEvent = events.data?.items.find((item) => item.event_id === openEvent);

  return <div className="analysis-page audit-page">
    <header className="analysis-page-header audit-header">
      <div>
        <div className="analysis-heading"><h1>Audit Log</h1><span className="synthetic-badge">Synthetic data</span></div>
        <p className="audit-subtitle">Track investigation decisions and analyst activity.</p>
        <div className="analysis-meta">
          {historical && <span className="audit-historical-chip">Historical simulation</span>}
          {historical && activeId && <button type="button" className="analysis-link" onClick={() => change({ simulation: undefined, all: undefined })}>Return to active simulation</button>}
          {reasons.data && <span>Analyst <strong>{reasons.data.analyst.display_name}</strong> · simulated identity</span>}
          {eventSummary.data && <span>{number.format(eventSummary.data.total_events)} audit events · {number.format(eventSummary.data.cases_with_events)} cases</span>}
        </div>
      </div>
      {!unsupported && <div className="audit-header-actions">
        <button type="button" className="button button-outline" aria-label="Refresh audit log" onClick={() => { void summary.refetch(); void eventSummary.refetch(); void (tab === 'cases' ? (searchCase ? singleCase.refetch() : cases.refetch()) : events.refetch()); }}>
          <RefreshCw size={14} className={summary.isFetching || cases.isFetching || events.isFetching ? 'review-spin' : undefined} aria-hidden="true" />Refresh</button>
        <ExportMenu filtered={auditFilters} scope={auditScope} caseId={caseId} filteredCount={eventSummary.data?.total_events}
          onDone={(message) => { setExportError(undefined); setNotice(message); }} onError={setExportError} />
      </div>}
    </header>
    {exportError && <p className="analysis-notice audit-error" role="alert"><CircleAlert size={14} aria-hidden="true" /> CSV export failed: {exportError}</p>}

    {unsupported ? <section className="panel analysis-empty"><EmptyState icon={ClipboardList} title="Review and audit are not available">
      The connected backend has no review or audit API. Start the API from <code>backend-phase5</code> and point <code>VITE_API_BASE_URL</code> at it.</EmptyState></section>
    : noSimulation ? <section className="panel analysis-empty"><EmptyState icon={ClipboardList} title="No active simulation">Generate a dataset on the Overview page to start reviewing cases.</EmptyState></section> : <>
      <section className="audit-summary" aria-label="Investigation cases by review status">
        {cards.map(({ key, name, count, detail }) => {
          const pressed = tab === 'cases' && (key ? status === key : !status);
          return <button key={name} type="button" aria-pressed={pressed} className={`panel audit-card${key ? ` audit-card-${key.toLowerCase()}` : ''}`}
            onClick={() => change({ tab: undefined, status: key && status !== key ? key : undefined, event: undefined })}>
            <span>{key ? <StatusBadge status={key} size="small" /> : name}</span>
            <strong>{count == null ? <i className="audit-card-skeleton" /> : number.format(count)}</strong>
            {key === '' && completion != null ? <span className="audit-progress" aria-label={`${completion}% reviewed`}><i style={{ width: `${Math.min(100, completion)}%` }} /></span> : null}
            <small>{key === '' && completion != null ? `${completion}% reviewed · unique cases` : detail ?? ' '}</small>
          </button>;
        })}
      </section>
      {summary.data?.reopened ? <p className="audit-summary-note"><button type="button" className="analysis-link" onClick={() => change({ tab: undefined, status: 'REOPENED' })}>{summary.data.reopened} reopened</button></p> : null}
      {summary.error && <p className="analysis-notice" role="alert">{summary.error.message}</p>}

      <section className="panel audit-panel">
        <div className="audit-tabs" role="tablist" aria-label="Audit views">
          {([['cases', 'Investigation Cases', ClipboardList, caseTotal], ['activity', 'Activity History', History, eventSummary.data?.total_events]] as const).map(([value, text, Icon, count]) =>
            <button key={value} type="button" role="tab" aria-selected={tab === value} aria-controls={`audit-${value}`} id={`audit-tab-${value}`}
              onClick={() => change({ tab: value === 'cases' ? undefined : value, event: undefined, all: undefined })}>
              <Icon size={14} aria-hidden="true" />{text}{count != null && <span>{number.format(count)}{value === 'activity' ? ' events' : ''}</span>}</button>)}
        </div>

        <div className="audit-toolbar" aria-label="Filters">
          <label className="search-field"><Search size={15} aria-hidden="true" /><input type="search" value={input} maxLength={40} aria-label={tab === 'cases' ? 'Search account or case ID' : 'Search account or case ID in activity'}
            placeholder="Search account or case ID…" onChange={(event) => setInput(event.target.value)} /></label>
          <Select aria-label="Filter by bank" value={bankId ?? ''} onChange={(event) => change({ bank: event.target.value || undefined })}>
            <option value="">All banks</option>{banks.map((bank) => <option key={bank.id} value={bank.id}>{bank.name}</option>)}
          </Select>
          <Select aria-label={tab === 'cases' ? 'Filter by review status' : 'Filter by updated status'} value={status ?? ''} onChange={(event) => change({ status: event.target.value || undefined })}>
            <option value="">{tab === 'cases' ? 'All statuses' : 'Any updated status'}</option>{REVIEW_STATUSES.map((value) => <option key={value} value={value}>{statusLabel(value)}</option>)}
          </Select>
          <Select aria-label="Filter by priority" value={priority ?? ''} onChange={(event) => change({ priority: event.target.value || undefined })}>
            <option value="">All priorities</option>{REVIEW_PRIORITIES.map((value) => <option key={value} value={value}>{PRIORITY_LABELS[value]}</option>)}
          </Select>
          {tab === 'activity' && <>
            <Select aria-label="Filter by event type" value={eventType ?? ''} onChange={(event) => change({ type: event.target.value || undefined })}>
              <option value="">All events</option>{AUDIT_EVENT_TYPES.map((value) => <option key={value} value={value}>{eventLabel(value)}</option>)}
            </Select>
            <Select aria-label="Filter by analyst" value={analystId ?? ''} onChange={(event) => change({ analyst: event.target.value || undefined })}>
              <option value="">All analysts</option>
              {reasons.data && <option value={reasons.data.analyst.analyst_id}>{reasons.data.analyst.display_name}</option>}
              <option value="SYSTEM">System (detection)</option>
            </Select>
          </>}
          <Select aria-label="Filter by visibility mode" value={mode ?? ''} onChange={(event) => change({ mode: event.target.value || undefined })}>
            <option value="">All views</option><option value="shared">Shared view</option><option value="single_bank">Single-bank views</option>
          </Select>
          <label className="audit-date"><span>From</span><input type="date" value={from} max={to || undefined} onChange={(event) => change({ from: event.target.value || undefined })} /></label>
          <label className="audit-date"><span>To</span><input type="date" value={to} min={from || undefined} onChange={(event) => change({ to: event.target.value || undefined })} /></label>
          {tab === 'cases' ? <Select aria-label="Detection runs" value={runScope} onChange={(event) => change({ runs: event.target.value === 'all' ? 'all' : undefined })}>
            <option value="current">Current detection run</option><option value="all">All detection runs</option>
          </Select> : <label className="audit-toggle"><input type="checkbox" checked={allSimulations} onChange={(event) => change({ all: event.target.checked ? '1' : undefined })} /> Include earlier simulations</label>}
        </div>
        {(chips.length > 0 || invalidRange) && <div className="audit-chips" aria-label="Active filters">
          {chips.map((chip) => <button key={chip.key} type="button" className="audit-chip" onClick={() => { if (chip.key === 'q') setInput(''); change({ [chip.key]: undefined }); }} aria-label={`Remove filter ${chip.text}`}>
            {chip.text}<X size={12} aria-hidden="true" /></button>)}
          {invalidRange && <span className="review-field-error" role="alert">The start date is after the end date; dates are ignored.</span>}
          {chips.length > 0 && <button type="button" className="button button-quiet" onClick={clearFilters}>Clear Filters</button>}
        </div>}
        {tab === 'cases' && caseFilter && <p className="audit-hint">The case filter applies to Activity History. <button type="button" className="analysis-link" onClick={() => change({ tab: 'activity' })}>Show its history</button></p>}

        <div role="tabpanel" id={`audit-${tab}`} aria-labelledby={`audit-tab-${tab}`}>
          {pageError ? <EmptyState icon={CircleAlert} title={tab === 'cases' ? 'Cases unavailable' : 'Audit history unavailable'}
            action={<button type="button" className="button button-outline" onClick={() => void (tab === 'cases' ? cases.refetch() : events.refetch())}>Retry</button>}>
            {pageError instanceof ApiError && pageError.status === 404 ? 'This backend does not expose the review and audit API.' : pageError.message}
          </EmptyState> : tab === 'cases' ? <>
            <CasesTable cases={caseRows} loading={!caseRows} fetching={cases.isPlaceholderData} banks={bankNames} sort={sort}
              onSort={(value) => change({ sort: value === 'risk_desc' ? undefined : value })} empty={<NoResults filtered={filtered} kind="cases" />}
              onInvestigate={(item) => investigate(item, item.scope_bank_id)} onHistory={(item) => caseHistory(item.case_id)} />
            <Pagination page={page} pages={casePages} total={caseTotal} size={CASE_PAGE} onPage={(value) => change({ page: String(value) }, true)} />
          </> : <>
            <EventsTable events={events.data?.items} loading={!events.data} fetching={events.isPlaceholderData} banks={bankNames} order={order} labels={labels}
              onOrder={() => change({ order: order === 'newest' ? 'oldest' : undefined })} selected={openEvent} showSimulation={allSimulations}
              onOpen={(event: AuditEvent) => change({ event: event.event_id }, true)} empty={<NoResults filtered={filtered} kind="events" />} />
            <Pagination page={page} pages={events.data?.pages ?? 1} total={events.data?.total ?? 0} size={EVENT_PAGE} onPage={(value) => change({ page: String(value) }, true)} />
          </>}
        </div>
      </section>
    </>}

    {openEvent && <EventDrawer key={openEvent} eventId={openEvent} initial={selectedEvent} activeSimulationId={activeId} banks={bankNames} labels={labels}
      onClose={() => change({ event: undefined }, true)} onInvestigate={(event) => investigate(event)} onCaseHistory={(id) => caseHistory(id)} />}
    {notice && <Toast>{notice}</Toast>}
  </div>;
}
