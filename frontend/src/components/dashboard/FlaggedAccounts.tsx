import { ArrowDown, ArrowDownUp, ArrowUp, ChevronLeft, ChevronRight, Grid2X2, List, Search, ShieldCheck } from 'lucide-react';
import { useId, useRef, useState, type KeyboardEvent } from 'react';
import { useNavigate } from 'react-router';
import type { Account, Bank } from '../../types/fin06';
import { number, PATTERN_DESCRIPTIONS, PATTERNS, RISK_LABELS } from '../../utils/format';
import { EmptyState, Segmented, Select } from '../ui/Controls';
import { FloatingTooltip, Tooltip, type Anchor } from '../ui/Tooltip';

const PAGE_SIZE = 7;
const columns = [
  { key: 'id', label: 'Account ID' }, { key: 'bank', label: 'Bank' }, { key: 'risk', label: 'Risk score' },
  { key: 'reason', label: 'Top reason' }, { key: 'cluster', label: 'Cluster ID' },
] as const;
type SortColumn = (typeof columns)[number]['key'];

function RiskScore({ account }: { account: Account }) {
  if (account.risk == null || !account.riskLevel) return <span>—</span>;
  const score = <span className={`risk-score risk-${account.riskLevel}`}><strong>{account.risk}</strong><i aria-hidden="true"><b style={{ width: `${account.risk}%` }} /></i></span>;
  if (!account.factors?.length) return score;
  return <Tooltip label={`Risk ${account.risk}, ${RISK_LABELS[account.riskLevel]}`} content={<>
    <strong>Contributing risk factors</strong><ul>{account.factors.map((factor) => <li key={factor}>{factor}</li>)}</ul>
  </>}>{score}</Tooltip>;
}

function RiskHeatmap({ accounts, selectedId, onSelect }: {
  accounts: Account[]; selectedId?: string; onSelect: (account: Account) => void;
}) {
  const id = useId();
  const grid = useRef<HTMLDivElement>(null);
  const [focusIndex, setFocusIndex] = useState(0);
  const [tip, setTip] = useState<{ account: Account; anchor: Anchor }>();

  function moveFocus(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    if (event.key === 'Escape') { setTip(undefined); return; }
    const buttons = grid.current?.querySelectorAll('button');
    const firstTop = buttons?.[0]?.offsetTop;
    const width = [...(buttons ?? [])].findIndex((button) => button.offsetTop !== firstTop);
    const columns = width > 0 ? width : accounts.length;
    const target = { ArrowLeft: index - 1, ArrowRight: index + 1, ArrowUp: index - columns,
      ArrowDown: index + columns, Home: 0, End: accounts.length - 1 }[event.key];
    if (target == null) return;
    event.preventDefault();
    buttons?.[Math.min(accounts.length - 1, Math.max(0, target))]?.focus();
  }

  return <div className="heatmap-body" onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) setTip(undefined); }}>
    <div className="heatmap-label"><strong>Account risk distribution</strong><span>{number.format(accounts.length)} scored accounts</span></div>
    <div className="heatmap-grid" ref={grid} role="group" aria-label="Scored accounts. Use arrow keys to move between accounts.">
      {accounts.map((account, index) => {
        const risk = account.riskLevel ? RISK_LABELS[account.riskLevel] : 'Unscored';
        const openTip = (element: HTMLElement) => {
          const rect = element.getBoundingClientRect();
          setTip({ account, anchor: { x: rect.left, y: rect.bottom } });
        };
        return <button key={account.id} type="button" className={`heat-cell risk-${account.riskLevel ?? 'low'}`}
          tabIndex={index === Math.min(focusIndex, accounts.length - 1) ? 0 : -1} aria-pressed={selectedId === account.id}
          aria-describedby={tip?.account.id === account.id ? id : undefined}
          aria-label={`${account.id}, ${account.bank}, ${risk} risk ${account.risk ?? 'unavailable'}`}
          onPointerEnter={(event) => openTip(event.currentTarget)} onPointerLeave={() => setTip(undefined)}
          onFocus={(event) => { setFocusIndex(index); openTip(event.currentTarget); }}
          onKeyDown={(event) => moveFocus(event, index)}
          onClick={(event) => { onSelect(account); if (event.detail) openTip(event.currentTarget); }} />;
      })}
    </div>
    <div className="heatmap-legend"><span>Risk level</span>{Object.entries(RISK_LABELS).map(([key, label]) => <span key={key}><i className={`risk-${key}`} />{label}</span>)}</div>
    {tip && <FloatingTooltip anchor={tip.anchor} id={id}>
      <strong className="mono">{tip.account.id}</strong><span>{tip.account.bank}</span>
      <dl><dt>Risk score</dt><dd>{tip.account.risk ?? '—'} · {tip.account.riskLevel ? RISK_LABELS[tip.account.riskLevel] : 'Unscored'}</dd>
        <dt>Transactions</dt><dd>{tip.account.transactionCount ?? '—'}</dd>
        <dt>Top reason</dt><dd>{tip.account.reason ? PATTERNS[tip.account.reason] : '—'}</dd></dl>
    </FloatingTooltip>}
  </div>;
}

export function FlaggedAccounts({ accounts, banks, selectedId, onSelect, loading, preview, simulationReady, single }: {
  accounts: Account[]; banks: Bank[]; selectedId?: string; onSelect: (account: Account) => void;
  loading: boolean; preview: boolean; simulationReady: boolean; single: boolean;
}) {
  const navigate = useNavigate();
  const [view, setView] = useState<'table' | 'heatmap'>('table');
  const [search, setSearch] = useState('');
  const [filter, setFilter] = useState('');
  const [page, setPage] = useState(1);
  const [sort, setSort] = useState<{ key: SortColumn; asc: boolean }>({ key: 'risk', asc: false });
  const term = search.trim().toLowerCase();
  const filtered = accounts.filter((account) => (!filter || account.bankId === filter) && (!term || account.id.toLowerCase().includes(term)));
  const table = filtered.filter((account) => account.flagged).sort((a, b) => {
    const first = a[sort.key];
    const second = b[sort.key];
    if (first == null) return second == null ? 0 : 1;
    if (second == null) return -1;
    const diff = typeof first === 'number' && typeof second === 'number' ? first - second : String(first).localeCompare(String(second));
    return sort.asc ? diff : -diff;
  });
  const pageCount = Math.max(1, Math.ceil(table.length / PAGE_SIZE));
  const currentPage = Math.min(page, pageCount);
  const start = (currentPage - 1) * PAGE_SIZE;
  const matches = view === 'table' ? table.length : filtered.length;

  return <section className="panel workspace-panel" aria-labelledby="flagged-title">
    <div className="panel-head">
      <div><h2 id="flagged-title">Flagged accounts</h2><p>{preview ? 'Review account-level risk signals' : 'Detection results'}</p></div>
      <Segmented label="Account risk view" value={view} onChange={setView} options={[
        { value: 'table', label: 'Table', icon: List }, { value: 'heatmap', label: 'Heatmap', icon: Grid2X2 },
      ]} />
    </div>
    <div className="account-controls">
      <label className="search-field"><Search size={15} aria-hidden="true" /><input value={search} type="search" aria-label="Search flagged accounts"
        placeholder="Search accounts…" disabled={!accounts.length} onChange={(event) => { setSearch(event.target.value); setPage(1); }} /></label>
      {!single && <Select aria-label="Filter flagged accounts by bank" value={filter} disabled={!accounts.length}
        onChange={(event) => { setFilter(event.target.value); setPage(1); }}><option value="">All banks</option>
        {banks.map((bank) => <option key={bank.id} value={bank.id}>{bank.name}</option>)}
      </Select>}
    </div>
    {matches > 0 ? view === 'heatmap' ? <RiskHeatmap accounts={filtered} selectedId={selectedId} onSelect={onSelect} /> :
      <div className="table-scroll" tabIndex={0} role="region" aria-label="Flagged account results">
        <table className="account-table">
          <thead><tr>{columns.map(({ key, label }) => {
            const active = key === sort.key;
            const Icon = active ? (sort.asc ? ArrowUp : ArrowDown) : ArrowDownUp;
            return <th key={key} scope="col" aria-sort={active ? (sort.asc ? 'ascending' : 'descending') : undefined}>
              <button type="button" onClick={() => { setSort({ key, asc: active ? !sort.asc : key !== 'risk' }); setPage(1); }}>{label} <Icon size={11} /></button>
            </th>;
          })}</tr></thead>
          <tbody>{table.slice(start, start + PAGE_SIZE).map((account) => <tr key={account.id} className={selectedId === account.id ? 'selected-row' : ''}
            onClick={() => onSelect(account)} onDoubleClick={() => navigate(`/investigation/${encodeURIComponent(account.id)}`)}>
            <td><button type="button" className="account-id mono" aria-pressed={selectedId === account.id}>{account.id}</button></td>
            <td>{account.bank}</td><td><RiskScore account={account} /></td>
            <td>{account.reason ? <Tooltip label={PATTERNS[account.reason]} content={<><strong>{PATTERNS[account.reason]}</strong><span>{PATTERN_DESCRIPTIONS[account.reason]}</span></>}>
              <span className="reason-code mono">{account.reason}</span></Tooltip> : '—'}</td>
            <td className="mono cluster-cell">{account.cluster ?? '—'}</td>
          </tr>)}</tbody>
        </table>
      </div> : <EmptyState icon={accounts.length ? Search : ShieldCheck}
        title={loading ? 'Loading accounts' : accounts.length ? 'No matching accounts' : simulationReady ? (preview ? 'No preview risk available' : 'Detection pending') : 'No active simulation'}>
        {loading ? 'Retrieving results for this view.' : accounts.length ? 'Try another account ID or bank filter.'
          : simulationReady ? (preview ? 'Choose a dataset with enabled fraud patterns.' : 'Flagged accounts and risk scores will appear after detection runs.')
            : 'Generate or connect a dataset to start.'}
      </EmptyState>}
    <div className="panel-foot table-footer">
      <span>{view === 'table' && table.length ? `${start + 1}–${Math.min(start + PAGE_SIZE, table.length)} of ${table.length} accounts`
        : view === 'heatmap' && filtered.length ? `${filtered.length} scored accounts` : '—'}</span>
      {view === 'table' && table.length > 0 && <div className="pagination" aria-label="Flagged account pages">
        <button className="icon-button" type="button" aria-label="Previous account page" disabled={currentPage <= 1} onClick={() => setPage(currentPage - 1)}><ChevronLeft size={16} /></button>
        <span className="mono">{currentPage} / {pageCount}</span>
        <button className="icon-button" type="button" aria-label="Next account page" disabled={currentPage >= pageCount} onClick={() => setPage(currentPage + 1)}><ChevronRight size={16} /></button>
      </div>}
    </div>
  </section>;
}
