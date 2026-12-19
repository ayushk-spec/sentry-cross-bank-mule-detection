import { ArrowDownUp, ArrowUpRight, RotateCcw, Search, X } from 'lucide-react';
import { useEffect, useState } from 'react';
import { useComparisonAccounts } from '../../hooks/useComparison';
import type { ComparisonContext } from '../../types/comparison';
import { changeDirection, isStatus, nodeTone, signed, STATUS_LABELS, STATUS_TABS, statusClass } from '../../utils/comparison';
import { scoreText, titleForReason } from '../../utils/detection';
import { number } from '../../utils/format';
import { EmptyState, Select } from '../ui/Controls';

const PAGE_SIZE = 20;
const SORTS = [
  { value: 'risk_delta_desc', label: 'Largest increase' }, { value: 'risk_delta_asc', label: 'Largest decrease' },
  { value: 'shared_score_desc', label: 'Shared score' }, { value: 'single_bank_score_desc', label: 'Single-bank score' }, { value: 'account_id', label: 'Account ID' },
];
export const FLAG_FILTERS: Record<string, string> = { single: 'Independently flagged', shared: 'Shared-view flagged' };

export function ComparisonTable({ context, bankId, params, update, banks, selected, onFocus, onInvestigate }: {
  context: ComparisonContext; bankId: string; params: URLSearchParams; update: (changes: Record<string, string | undefined>, replace?: boolean) => void;
  banks: Map<string, string>; selected?: string; onFocus: (accountId: string) => void; onInvestigate: (accountId: string) => void;
}) {
  const term = params.get('q') ?? '';
  const [input, setInput] = useState(term);
  const [seenTerm, setSeenTerm] = useState(term);
  if (seenTerm !== term) { setSeenTerm(term); setInput(term); }
  const tabParam = params.get('tab');
  const tab = isStatus(tabParam) ? tabParam : '';
  const flag = params.get('flag') ?? '';
  const sort = SORTS.some(({ value }) => value === params.get('sort')) ? params.get('sort')! : 'risk_delta_desc';
  const page = Math.max(1, Math.floor(Number(params.get('page')) || 1));
  const result = useComparisonAccounts(context, {
    bankId: bankId || undefined, search: term || undefined, status: tab || undefined, sort, page, pageSize: PAGE_SIZE,
    singleFlagged: flag === 'single' ? true : undefined, sharedFlagged: flag === 'shared' ? true : undefined,
  });
  const data = result.data;
  const change = (values: Record<string, string | undefined>) => update({ ...values, page: undefined });

  useEffect(() => {
    if (input.trim() === term) return;
    const timer = window.setTimeout(() => update({ q: input.trim() || undefined, page: undefined }), 250);
    return () => window.clearTimeout(timer);
  }, [input, term, update]);

  const toggleSort = (descending: string, ascending?: string) => change({ sort: sort === descending && ascending ? ascending : descending });

  return <section className="panel comparison-table-panel" id="comparison-table" aria-labelledby="comparison-table-title">
    <div className="analysis-panel-head"><div><h2 id="comparison-table-title">Compared accounts</h2>
      <p>{data ? `${number.format(data.total)} accounts` : 'Accounts'} · threshold {scoreText(context.threshold)}{bankId ? ` · ${banks.get(bankId) ?? bankId}` : ''}</p></div></div>
    <div className="comparison-tabs" role="tablist" aria-label="Comparison status">
      {STATUS_TABS.map(({ value, label }) => <button key={value || 'all'} type="button" role="tab" aria-selected={tab === value}
        onClick={() => change({ tab: value || undefined })}>{label}</button>)}
    </div>
    <div className="heatmap-toolbar comparison-table-toolbar">
      <label className="search-field"><Search size={15} aria-hidden="true" /><input type="search" value={input} maxLength={64} aria-label="Search account or pseudonymous ID"
        placeholder="Search account ID" onChange={(event) => setInput(event.target.value)} /></label>
      <Select aria-label="Sort accounts" value={sort} onChange={(event) => change({ sort: event.target.value })}>
        {SORTS.map(({ value, label }) => <option key={value} value={value}>{label}</option>)}
      </Select>
      {flag && FLAG_FILTERS[flag] && <button type="button" className="filter-chip" onClick={() => change({ flag: undefined })}>{FLAG_FILTERS[flag]} <X size={13} aria-label="Remove filter" /></button>}
      <button type="button" className="button button-quiet" onClick={() => { setInput(''); change({ q: undefined, tab: undefined, flag: undefined, sort: undefined }); }}><RotateCcw size={14} /> Reset filters</button>
    </div>
    {result.error ? <EmptyState icon={Search} title="Comparison table unavailable" action={<button type="button" className="button button-outline" onClick={() => void result.refetch()}>Retry</button>}>{result.error.message}</EmptyState>
      : !data ? <div className="table-skeleton" aria-busy="true">{Array.from({ length: 6 }, (_, index) => <span key={index} className="skeleton" />)}</div>
        : data.items.length === 0 ? <EmptyState icon={Search} title="No matching accounts">{tab === 'NEWLY_FLAGGED' ? 'No account crosses the threshold only in the shared view for this selection.' : 'Adjust or reset the table filters.'}</EmptyState>
          : <>
            <div className="analysis-table-scroll comparison-table-scroll" tabIndex={0} role="region" aria-label="Compared accounts" aria-busy={result.isFetching}>
              <table className="analysis-table comparison-table">
                <thead><tr>
                  <th scope="col">Account</th><th scope="col">Bank</th><th scope="col">Single-bank</th>
                  <th scope="col"><button type="button" onClick={() => toggleSort('shared_score_desc')}>Shared <ArrowDownUp size={12} aria-hidden="true" /></button></th>
                  <th scope="col"><button type="button" onClick={() => toggleSort('risk_delta_desc', 'risk_delta_asc')}>Change <ArrowDownUp size={12} aria-hidden="true" /></button></th>
                  <th scope="col">Status</th><th scope="col">Primary reason</th><th scope="col"><span className="sr-only">Investigate</span></th>
                </tr></thead>
                <tbody>{data.items.map((item) => <tr key={item.account_id} className={item.account_id === selected ? 'row-selected' : ''} onClick={() => onFocus(item.account_id)}>
                  <td data-label="Account"><button type="button" className="analysis-link mono" onClick={(event) => { event.stopPropagation(); onFocus(item.account_id); }}
                    aria-label={`Compare ${item.account_id} in both graphs`}>{item.account_id}</button></td>
                  <td data-label="Bank">{banks.get(item.bank_id) ?? item.bank_id}</td>
                  <td data-label="Single-bank"><span className={`score-dot risk-tone-${nodeTone(item.single_bank.combined_score, context.threshold, item.single_bank.risk_level)}`}><i />{scoreText(item.single_bank.combined_score)}</span></td>
                  <td data-label="Shared"><span className={`score-dot risk-tone-${nodeTone(item.shared.combined_score, context.threshold, item.shared.risk_level)}`}><i />{scoreText(item.shared.combined_score)}</span></td>
                  <td data-label="Change"><span className={`delta delta-${changeDirection(item.risk_delta)}`}>{signed(item.risk_delta)}</span></td>
                  <td data-label="Status"><span className={`status-chip ${statusClass(item.comparison_status)}`}>{STATUS_LABELS[item.comparison_status]}</span></td>
                  <td data-label="Primary reason">{titleForReason(item.shared.primary_reason ?? item.single_bank.primary_reason)}</td>
                  <td><button type="button" className="analysis-link" aria-label={`Investigate ${item.account_id}`} title="Open investigation"
                    onClick={(event) => { event.stopPropagation(); onInvestigate(item.account_id); }}><ArrowUpRight size={16} /></button></td>
                </tr>)}</tbody>
              </table>
            </div>
            <div className="analysis-pagination"><span>{number.format((data.page - 1) * data.page_size + 1)}–{number.format(Math.min(data.total, data.page * data.page_size))} of {number.format(data.total)}</span>
              <button type="button" className="button button-outline" disabled={data.page <= 1} onClick={() => update({ page: String(data.page - 1) })}>Previous</button>
              <button type="button" className="button button-outline" disabled={data.page >= data.pages} onClick={() => update({ page: String(data.page + 1) })}>Next</button>
            </div>
          </>}
  </section>;
}
