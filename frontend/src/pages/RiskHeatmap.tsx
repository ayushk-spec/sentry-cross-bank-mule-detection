import { ArrowUpRight, Grid2X2, List, RotateCcw, Search } from 'lucide-react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router';
import { DetectionState, ScopeControls } from '../components/detection/DetectionControls';
import { HEATMAP_SCROLL, HeatmapGrid, savedHeatmap, type Density } from '../components/detection/HeatmapGrid';
import { StatusBadge } from '../components/review/ReviewBadges';
import { EmptyState, Segmented, Select } from '../components/ui/Controls';
import { isProcessing, useAnalysisScope, useHeatmap, useRunDetection } from '../hooks/useDetection';
import type { HeatmapAccount } from '../types/detection';
import { REVIEW_STATUSES } from '../types/review';
import { accountPath, displayRisk, label, RISK_TITLES, riskTone, scoreText, titleForReason } from '../utils/detection';
import { formatPercent, number } from '../utils/format';
import { statusLabel } from '../utils/review';

const CATEGORIES = ['normal', 'watch', 'high'] as const;
const PAGE_SIZE = 20;

export default function RiskHeatmap() {
  const workspace = useAnalysisScope();
  const { params, update, banks, status, scope, mode, bankId, simulation } = workspace;
  const results = useHeatmap(scope);
  const retry = useRunDetection(simulation.data?.id);
  const location = useLocation();
  const navigate = useNavigate();
  const locationKey = location.pathname + location.search;
  const initialLocation = useRef(locationKey);
  const restored = useRef(false);
  const term = params.get('q') ?? '';
  const [input, setInput] = useState(term);
  const view = params.get('view') === 'table' ? 'table' : 'heatmap';
  const sort = params.get('sort') ?? 'risk';
  const filter = params.get('risk') ?? '';
  const bankFilter = mode === 'shared' ? params.get('filter-bank') ?? '' : '';
  const flagged = params.get('flagged') === '1';
  const reviewFilter = REVIEW_STATUSES.find((value) => value === params.get('review')) ?? '';
  const group = params.get('group') === 'bank';
  const density = (['compact', 'large'].find((value) => value === params.get('density')) ?? 'standard') as Density;
  const threshold = results.heatmap.data?.threshold ?? scope?.threshold;
  const bankNames = useMemo(() => new Map(workspace.banks.map(({ id, name }) => [id, name])), [workspace.banks]);
  const all = results.heatmap.data?.items;
  // Phase 5 backends attach review_status to every item (null without a case); older ones omit it.
  const hasReview = Boolean(all?.some((account) => account.review_status !== undefined));

  useEffect(() => {
    if (input.trim() === term) return;
    const timeout = window.setTimeout(() => update({ q: input.trim(), page: undefined }), 180);
    return () => window.clearTimeout(timeout);
  }, [input, term, update]);

  useEffect(() => {
    if (restored.current || scope && !all) return;
    const position = savedHeatmap(initialLocation.current)?.page ?? 0;
    if (position > 0 && !all && (status.isLoading || simulation.isLoading)) return;
    restored.current = true;
    window.scrollTo({ top: position, behavior: 'instant' });
  }, [all, scope, simulation.isLoading, status.isLoading]);

  const distribution = useMemo(() => {
    const counts = { normal: 0, watch: 0, high: 0 };
    if (threshold != null) for (const account of all ?? []) counts[displayRisk(account.combined_score, threshold)] += 1;
    return counts;
  }, [all, threshold]);

  const accounts = useMemo(() => {
    if (!all || threshold == null) return [];
    const query = term.toLowerCase();
    return all.filter((account) => (!query || account.account_id.toLowerCase().includes(query))
      && (!bankFilter || account.bank_id === bankFilter)
      && (!filter || displayRisk(account.combined_score, threshold) === filter)
      && (!flagged || account.flagged)
      && (!reviewFilter || account.review_status === reviewFilter)).sort((a, b) => {
        const byId = a.account_id.localeCompare(b.account_id);
        if (sort === 'account') return byId;
        return (sort === 'risk-asc' ? a.combined_score - b.combined_score : b.combined_score - a.combined_score) || byId;
      });
  }, [all, bankFilter, filter, flagged, reviewFilter, sort, term, threshold]);

  const onOpen = useCallback((account: HeatmapAccount, gridScroll = 0) => {
    if (!scope) return;
    const data = { page: window.scrollY, grid: gridScroll, selected: account.account_id };
    try { sessionStorage.setItem(HEATMAP_SCROLL + locationKey, JSON.stringify(data)); } catch { /* Browser storage is optional. */ }
    void navigate(accountPath(account.account_id, scope), { state: { heatmap: locationKey } });
  }, [locationKey, navigate, scope]);

  const change = (values: Record<string, string | undefined>) => update({ ...values, page: undefined });
  const total = all?.length ?? results.summary.data?.total_scored_accounts;
  const pages = Math.max(1, Math.ceil(accounts.length / PAGE_SIZE));
  const page = Math.min(pages, Math.max(1, Math.floor(Number(params.get('page')) || 1)));
  const error = results.heatmap.error;

  return <div className="analysis-page">
    <header className="analysis-page-header">
      <div><div className="analysis-heading"><h1>Risk Heatmap</h1><span className="synthetic-badge">Synthetic data</span></div>
        <div className="analysis-meta">
          {simulation.data && <span>{simulation.data.bankCount} fictional banks</span>}
          {total != null && <span>{number.format(total)} scored accounts</span>}
          {status.data && <span className="run-status"><i />{label(status.data.status)}</span>}
        </div>
      </div>
      <ScopeControls mode={mode} bankId={bankId} banks={banks} onChange={(value, bank) => change({ mode: value === 'shared' ? undefined : value,
        bank: value === 'single_bank' ? bank ?? (bankId || banks[0]?.id) : undefined, 'filter-bank': undefined })} />
    </header>

    {!scope ? <DetectionState workspace={workspace} /> : error || !all || threshold == null ?
      <section className="panel analysis-empty"><EmptyState icon={Grid2X2} title={error ? 'Heatmap unavailable' : 'Loading risk scores'}
        action={error && <button type="button" className="button button-outline" onClick={async () => { await status.refetch(); void results.heatmap.refetch(); }}>Retry</button>}>
        {error?.message ?? 'Retrieving scored accounts for this view.'}
      </EmptyState></section> : <>
        {(isProcessing(status.data?.status) || status.data?.status === 'failed') && <p className="analysis-notice" role="status">
          {status.data.status === 'failed' ? 'The latest run failed. Showing the previous completed results.' : 'Detection is processing. Showing the previous completed results.'}
          {status.data.status === 'failed' && <button type="button" className="analysis-link" disabled={retry.isPending} onClick={() => retry.mutate()}>{retry.isPending ? 'Retrying…' : 'Retry detection'}</button>}
          {retry.error && <span> {retry.error.message}</span>}
        </p>}
        <section className="risk-summary" aria-label="Risk distribution">
          {[{ key: '', name: 'Total accounts', count: all.length }, ...CATEGORIES.map((key) => ({ key, name: `${RISK_TITLES[key]} accounts`, count: distribution[key] }))].map(({ key, name, count }) => (
            <button key={key} type="button" aria-pressed={filter === key} className={`panel risk-summary-card${key ? ` risk-tone-${key}` : ''}`} onClick={() => change({ risk: filter === key ? undefined : key })}>
              <span><i />{name}</span><strong>{number.format(count)}</strong><small>{all.length ? formatPercent(count / all.length * 100) : '—'} of scored accounts</small>
            </button>
          ))}
        </section>

        <section className="panel heatmap-panel" aria-labelledby="heatmap-title">
          <div className="analysis-panel-head"><div><h2 id="heatmap-title">Account risk distribution</h2><p>{number.format(accounts.length)} of {number.format(all.length)} accounts · Flagging threshold {scoreText(threshold)}/100</p></div>
            <Segmented label="Risk visualization" value={view} onChange={(value) => change({ view: value === 'heatmap' ? undefined : value })} options={[
              { value: 'heatmap', label: 'Heatmap', icon: Grid2X2 }, { value: 'table', label: 'Accounts table', icon: List },
            ]} />
          </div>
          <div className="heatmap-toolbar" aria-label="Account filters">
            <label className="search-field"><Search size={16} aria-hidden="true" /><input type="search" value={input} maxLength={64} aria-label="Search account IDs" placeholder="Search account ID" onChange={(event) => setInput(event.target.value)} /></label>
            {mode === 'shared' && <Select aria-label="Filter by bank" value={bankFilter} onChange={(event) => change({ 'filter-bank': event.target.value })}>
              <option value="">All banks</option>{banks.map((bank) => <option key={bank.id} value={bank.id}>{bank.name}</option>)}
            </Select>}
            <Select aria-label="Filter by risk category" value={filter} onChange={(event) => change({ risk: event.target.value })}>
              <option value="">All risk levels</option>{CATEGORIES.map((key) => <option key={key} value={key}>{RISK_TITLES[key]}</option>)}
            </Select>
            {hasReview && <Select aria-label="Filter by review status" value={reviewFilter} onChange={(event) => change({ review: event.target.value })}>
              <option value="">All accounts</option>{REVIEW_STATUSES.map((value) => <option key={value} value={value}>{value === 'PENDING' ? 'Pending review' : statusLabel(value)}</option>)}
            </Select>}
            <Select aria-label="Sort accounts" value={sort} onChange={(event) => change({ sort: event.target.value })}>
              <option value="risk">Highest risk</option><option value="risk-asc">Lowest risk</option><option value="account">Account ID</option>
            </Select>
            {view === 'heatmap' && <Select aria-label="Grid density" value={density} onChange={(event) => change({ density: event.target.value })}>
              <option value="compact">Compact</option><option value="standard">Standard</option><option value="large">Large</option>
            </Select>}
            <div className="filter-toggles">
              <label><input type="checkbox" checked={flagged} onChange={(event) => change({ flagged: event.target.checked ? '1' : undefined })} /> Flagged only</label>
              {view === 'heatmap' && mode === 'shared' && <label><input type="checkbox" checked={group} onChange={(event) => change({ group: event.target.checked ? 'bank' : undefined })} /> Group by bank</label>}
              <button type="button" className="button button-quiet" onClick={() => { setInput(''); change({ q: undefined, risk: undefined, review: undefined, 'filter-bank': undefined, flagged: undefined, group: undefined, sort: undefined, density: undefined }); }}><RotateCcw size={14} /> Reset</button>
            </div>
          </div>
          {accounts.length === 0 ? <EmptyState icon={Search} title="No matching accounts">Adjust or reset the account filters.</EmptyState> : view === 'heatmap' ?
            <HeatmapGrid key={`${scope.runId}/${locationKey}`} accounts={accounts} banks={bankNames} scope={scope} density={density} group={group && mode === 'shared'} location={locationKey} onOpen={onOpen} /> :
            <>
              <div className="analysis-table-scroll" tabIndex={0} role="region" aria-label="Scored accounts">
                <table className="analysis-table"><thead><tr><th>Account ID</th><th>Bank</th><th>Risk score</th><th>Classification</th>{hasReview && <th>Review</th>}<th>Primary reason</th><th>Cluster</th><th><span className="sr-only">Investigate</span></th></tr></thead>
                  <tbody>{accounts.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE).map((account) => <tr key={account.account_id}>
                    <td className="mono">{account.account_id}</td><td>{bankNames.get(account.bank_id) ?? account.bank_id}</td>
                    <td><strong>{scoreText(account.combined_score)}</strong>/100</td>
                    <td><span className={`analysis-risk-pill risk-tone-${riskTone(account.combined_score, threshold, account.risk_level)}`}><i />{label(account.risk_level)}{account.flagged ? ' · Flagged' : ''}</span></td>
                    {hasReview && <td>{account.review_status ? <StatusBadge status={account.review_status} size="small" /> : <span className="review-muted">—</span>}</td>}
                    <td>{titleForReason(account.primary_reason)}</td><td className="mono">{account.cluster_id ?? '—'}</td>
                    <td><button className="analysis-link" type="button" aria-label={`Investigate ${account.account_id}`} onClick={() => onOpen(account)}><ArrowUpRight size={16} /></button></td>
                  </tr>)}</tbody></table>
              </div>
              <div className="analysis-pagination"><span>{number.format((page - 1) * PAGE_SIZE + 1)}–{number.format(Math.min(accounts.length, page * PAGE_SIZE))} of {number.format(accounts.length)}</span>
                <button type="button" className="button button-outline" disabled={page === 1} onClick={() => update({ page: String(page - 1) })}>Previous</button>
                <button type="button" className="button button-outline" disabled={page === pages} onClick={() => update({ page: String(page + 1) })}>Next</button>
              </div>
            </>}
          {view === 'heatmap' && <div className="analysis-legend" aria-label="Heatmap colors">
            {CATEGORIES.map((key) => <span key={key} className={`risk-tone-${key}`}><i />{RISK_TITLES[key]}</span>)}
            <span className="risk-tone-critical"><i />Critical</span><span className="legend-guide">Each block is one account</span>
          </div>}
        </section>
      </>}
  </div>;
}
