import { RotateCcw, Search } from 'lucide-react';
import { useEffect, useId, useState } from 'react';
import { useAccountSearch } from '../../hooks/useComparison';
import type { ComparisonContext, ComparisonSummary } from '../../types/comparison';
import type { Bank } from '../../types/fin06';
import { signed, signedCount, STATUS_LABELS } from '../../utils/comparison';
import { scoreText } from '../../utils/detection';
import { number } from '../../utils/format';
import { Select } from '../ui/Controls';
import { Tooltip } from '../ui/Tooltip';

export function ComparisonHeader({ context, banks, bankId, onBank, onAccount, onReset }: {
  context?: ComparisonContext; banks: Bank[]; bankId: string;
  onBank: (bankId: string) => void; onAccount: (accountId: string) => void; onReset: () => void;
}) {
  return <header className="comparison-header">
    <div className="comparison-title">
      <div className="analysis-heading"><h1>Cross-Bank Comparison</h1><span className="synthetic-badge">Synthetic data</span></div>
      <p className="comparison-subtitle">Compare what each view can see{context && <> at threshold {scoreText(context.threshold)}/100</>}.</p>
    </div>
    <div className="comparison-controls">
      <Select aria-label="Bank" value={bankId} onChange={(event) => onBank(event.target.value)}>
        <option value="">All Banks</option>{banks.map((bank) => <option key={bank.id} value={bank.id}>{bank.name}</option>)}
      </Select>
      <AccountSearch context={context} bankId={bankId} banks={banks} onAccount={onAccount} />
      <button type="button" className="icon-button" aria-label="Reset comparison" title="Reset comparison" onClick={onReset}><RotateCcw size={15} /></button>
    </div>
  </header>;
}

function AccountSearch({ context, bankId, banks, onAccount }: { context?: ComparisonContext; bankId: string; banks: Bank[]; onAccount: (accountId: string) => void }) {
  const id = useId();
  const [input, setInput] = useState('');
  const [term, setTerm] = useState('');
  const [open, setOpen] = useState(false);
  const results = useAccountSearch(context, bankId, term);
  const items = term.length >= 2 ? results.data?.items ?? [] : [];

  useEffect(() => {
    const timer = window.setTimeout(() => setTerm(input.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [input]);

  function choose(accountId: string) {
    onAccount(accountId);
    setInput('');
    setOpen(false);
  }

  return <div className="account-search" onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false); }}>
    <label className="search-field"><Search size={15} aria-hidden="true" />
      <input type="search" role="combobox" aria-expanded={open && items.length > 0} aria-controls={id} aria-autocomplete="list" value={input} maxLength={64}
        placeholder="Search account" aria-label="Search account to compare" disabled={!context}
        onChange={(event) => { setInput(event.target.value); setOpen(true); }} onFocus={() => setOpen(true)}
        onKeyDown={(event) => {
          if (event.key === 'Enter' && items[0]) { event.preventDefault(); choose(items[0].account_id); }
          if (event.key === 'Escape') setOpen(false);
        }} /></label>
    {open && term.length >= 2 && <ul className="account-search-results" id={id} role="listbox" aria-label="Matching accounts">
      {results.isFetching && !items.length && <li className="account-search-empty">Searching…</li>}
      {!results.isFetching && !items.length && <li className="account-search-empty">No matching accounts</li>}
      {items.map((item) => <li key={item.account_id} role="option" aria-selected={false}>
        <button type="button" onClick={() => choose(item.account_id)}>
          <strong className="mono">{item.account_id}</strong>
          <span>{banks.find((bank) => bank.id === item.bank_id)?.name ?? item.bank_id} · {STATUS_LABELS[item.comparison_status]} · {scoreText(item.single_bank.combined_score)} → {scoreText(item.shared.combined_score)}</span>
        </button>
      </li>)}
    </ul>}
  </div>;
}

type CardKey = 'single' | 'shared' | 'NEWLY_FLAGGED' | 'NO_LONGER_FLAGGED' | 'connections';

/** Wireframe labels, with the full definition in each cell's tooltip. */
export function ComparisonKpis({ summary, loading, error, active, onFilter }: {
  summary?: ComparisonSummary; loading: boolean; error?: Error | null; active: string; onFilter: (key: Exclude<CardKey, 'connections'>) => void;
}) {
  if (error) return <p className="analysis-notice" role="alert">Summary unavailable: {error.message}</p>;
  if (!summary) return <section className="panel kpi-strip" aria-busy={loading} aria-label="Comparison summary">
    {Array.from({ length: 5 }, (_, index) => <div key={index} className="kpi-cell"><span className="skeleton kpi-skeleton-label" /><span className="skeleton kpi-skeleton-value" /></div>)}
  </section>;
  const reach = summary.connections.average_shared_reach_2hop != null && summary.connections.average_single_bank_reach_2hop != null
    ? summary.connections.average_shared_reach_2hop - summary.connections.average_single_bank_reach_2hop : null;
  const cells: { key: CardKey; name: string; full: string; value: string; detail: string; help: string }[] = [
    { key: 'single', name: 'Single-Bank Flags', full: 'Independently flagged', value: number.format(summary.single_bank_flagged), detail: `of ${number.format(summary.compared_accounts)} accounts`,
      help: 'Accounts at or above the threshold in their own bank’s detection run.' },
    { key: 'shared', name: 'Shared View Flags', full: 'Shared-view flagged', value: number.format(summary.shared_flagged), detail: `${signed(summary.net_flagged_change)} net flags`,
      help: 'Accounts at or above the threshold when detection sees the combined network. More flagged accounts is not by itself better detection.' },
    { key: 'NEWLY_FLAGGED', name: 'Newly Flagged', full: 'Newly flagged', value: signedCount(summary.newly_flagged), detail: 'Flagged only in Shared View',
      help: 'Below the threshold in their own bank’s view and at or above it in the shared view.' },
    { key: 'NO_LONGER_FLAGGED', name: 'No Longer Flagged', full: 'No longer flagged', value: summary.no_longer_flagged ? signed(-summary.no_longer_flagged) : '0', detail: 'Fell below the threshold',
      help: 'At or above the threshold in their own bank’s view and below it in the shared view.' },
    { key: 'connections', name: 'Added Reach', full: 'Newly visible connections', value: reach == null ? '—' : signed(Math.round(reach)),
      detail: reach == null ? 'not available' : 'Avg. extra accounts in 2 hops',
      help: `Shared-view minus single-bank 2-hop reach, averaged over the compared accounts; ${summary.connections.accounts_with_additional_reach} accounts gain reach. These relationships existed before; only their visibility changes.` },
  ];
  return <section className="panel kpi-strip" aria-label="Comparison summary">
    {cells.map((cell) => {
      const body = <>
        <span className="kpi-label">{cell.name}<Tooltip label={`About ${cell.full}`} content={cell.help}><span aria-hidden="true">?</span></Tooltip></span>
        <strong>{cell.value}</strong>
        <small>{cell.detail}</small>
      </>;
      return cell.key === 'connections' ? <div key={cell.key} className="kpi-cell" aria-label={cell.full}>{body}</div>
        : <div key={cell.key} role="button" tabIndex={0} aria-pressed={active === cell.key} aria-label={`${cell.full}: ${cell.value}. Filter the table`} className="kpi-cell kpi-clickable"
          onClick={() => onFilter(cell.key as Exclude<CardKey, 'connections'>)}
          onKeyDown={(event) => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); onFilter(cell.key as Exclude<CardKey, 'connections'>); } }}>{body}</div>;
    })}
  </section>;
}
