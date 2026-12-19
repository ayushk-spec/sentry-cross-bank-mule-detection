import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ChevronDown, ChevronRight, Search } from 'lucide-react';
import { Fragment, useEffect, useMemo, useState } from 'react';
import { detectionKey } from '../../hooks/useDetection';
import { api, ApiError } from '../../services/api';
import type { AccountDetection, DetectionScope, Transaction } from '../../types/detection';
import { formatRupees, formatSimulationTime, number } from '../../utils/format';
import { Select } from '../ui/Controls';

const PAGE_SIZE = 15;
type Sort = 'newest' | 'oldest' | 'amount-high' | 'amount-low' | 'id-asc' | 'id-desc';
type Direction = '' | 'incoming' | 'outgoing';
type Filters = { from: string; to: string; min: string; max: string; cross: boolean; direction: Direction };
const initial: Filters = { from: '', to: '', min: '', max: '', cross: false, direction: '' };

function paise(value: string) { return value === '' ? undefined : Math.round(Number(value) * 100); }

function scopeIdentifier(id: string, bank: string, scope: DetectionScope) {
  return scope.mode === 'single_bank' && bank !== scope.bankId ? 'External account' : id;
}

async function wholeHistory(scope: DetectionScope, query: Parameters<typeof api.transactions>[1], signal: AbortSignal) {
  const first = await api.transactions(scope, { ...query, page_size: 500, page: 1 }, signal);
  const items = [...first.items];
  for (let index = 2; index <= first.pages; index += 4) {
    const pages = Array.from({ length: Math.min(4, first.pages - index + 1) }, (_, offset) => index + offset);
    const batch = await Promise.all(pages.map((page) => api.transactions(scope, { ...query, page_size: 500, page }, signal)));
    for (const page of batch) items.push(...page.items);
  }
  return { ...first, items };
}

export function TransactionHistory({ detail, scope, banks, onOpen }: {
  detail: AccountDetection; scope: DetectionScope; banks: Map<string, string>; onOpen: (id: string) => void;
}) {
  const [filters, setFilters] = useState(initial);
  const [search, setSearch] = useState('');
  const [term, setTerm] = useState('');
  const [sort, setSort] = useState<Sort>('newest');
  const [page, setPage] = useState(1);
  const [expanded, setExpanded] = useState<string>();
  const viewerId = scope.mode === 'shared' ? detail.pseudonymous_id : detail.account_id;
  const minimum = paise(filters.min);
  const maximum = paise(filters.max);
  const invalid = (filters.from && filters.to && filters.from > filters.to) || [minimum, maximum].some((value) => value != null && (!Number.isSafeInteger(value) || value < 1))
    || (minimum != null && maximum != null && minimum > maximum);
  const local = Boolean(term || filters.direction || sort.startsWith('amount') || sort.startsWith('id'));
  const wire = { account_id: viewerId, date_from: filters.from || undefined, date_to: filters.to || undefined, amount_min: minimum, amount_max: maximum,
    cross_bank_only: filters.cross || undefined, sort: sort === 'oldest' && !local ? 'asc' : 'desc' };
  const result = useQuery({
    queryKey: [...detectionKey(scope), 'transactions', detail.account_id, wire, local ? 'full' : page],
    queryFn: ({ signal }) => local ? wholeHistory(scope, wire, signal) : api.transactions(scope, { ...wire, page, page_size: PAGE_SIZE }, signal),
    enabled: !invalid && Boolean(viewerId), staleTime: 30_000,
  });
  const client = useQueryClient();
  const counterparty = useMutation({
    mutationFn: async (id: string) => {
      if (scope.mode === 'single_bank') return id;
      const response = await client.fetchQuery({ queryKey: [...detectionKey(scope), 'resolve-account', id],
        queryFn: ({ signal }) => api.scoredAccounts(scope, id, signal), staleTime: 90_000 });
      const matches = response.items.filter((item) => item.pseudonymous_id === id);
      if (matches.length !== 1) throw new ApiError('This counterparty is unavailable in the selected detection scope.');
      return matches[0].account_id;
    },
  });

  useEffect(() => {
    const timeout = window.setTimeout(() => { setTerm(search.trim().toLowerCase()); setPage(1); }, 200);
    return () => window.clearTimeout(timeout);
  }, [search]);

  const visible = useMemo(() => {
    const items = result.data?.items ?? [];
    if (!local) return items;
    return items.filter((item) => {
      const incoming = item.receiver_id === viewerId;
      return (!filters.direction || filters.direction === (incoming ? 'incoming' : 'outgoing'))
        && (!term || [item.transaction_id, scopeIdentifier(item.sender_id, item.sender_bank_id, scope), scopeIdentifier(item.receiver_id, item.receiver_bank_id, scope)]
          .some((value) => value.toLowerCase().includes(term)));
    }).sort((a, b) => {
      if (sort === 'amount-high') return b.amount - a.amount;
      if (sort === 'amount-low') return a.amount - b.amount;
      if (sort === 'id-asc') return a.transaction_id.localeCompare(b.transaction_id);
      if (sort === 'id-desc') return b.transaction_id.localeCompare(a.transaction_id);
      return sort === 'oldest' ? a.timestamp.localeCompare(b.timestamp) : b.timestamp.localeCompare(a.timestamp);
    });
  }, [filters.direction, local, result.data, scope, sort, term, viewerId]);
  const total = local ? visible.length : result.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const current = Math.min(page, pages);
  const rows = local ? visible.slice((current - 1) * PAGE_SIZE, current * PAGE_SIZE) : visible;

  function filter<T extends keyof Filters>(key: T, value: Filters[T]) {
    setFilters((existing) => ({ ...existing, [key]: value }));
    setPage(1);
  }

  function sortable(first: Sort, second: Sort) {
    setSort(sort === first ? second : first);
    setPage(1);
  }

  function endpoint(item: Transaction, side: 'sender' | 'receiver') {
    const id = item[`${side}_id`];
    const bank = item[`${side}_bank_id`];
    const text = scopeIdentifier(id, bank, scope);
    if (id === viewerId || text !== id) return <span className="mono">{text}</span>;
    return <button type="button" className="analysis-link mono" disabled={counterparty.isPending} onClick={() => counterparty.mutate(id, { onSuccess: onOpen })}>{text}</button>;
  }

  return <section className="panel transaction-history" aria-labelledby="transaction-history-title">
    <div className="analysis-panel-head"><div><h2 id="transaction-history-title">Transaction history</h2><p>Visible account transfers in Indian rupees</p></div></div>
    <div className="history-controls">
      <label className="search-field"><Search size={15} /><input type="search" aria-label="Search transaction history" placeholder="Search transaction or account ID" value={search} onChange={(event) => setSearch(event.target.value)} /></label>
      <Select aria-label="Direction" value={filters.direction} onChange={(event) => filter('direction', event.target.value as Direction)}>
        <option value="">All directions</option><option value="incoming">Incoming</option><option value="outgoing">Outgoing</option>
      </Select>
      <label><span>From</span><input type="date" aria-label="Date from" value={filters.from} onChange={(event) => filter('from', event.target.value)} /></label>
      <label><span>To</span><input type="date" aria-label="Date to" value={filters.to} onChange={(event) => filter('to', event.target.value)} /></label>
      <label><span>Min ₹</span><input type="number" min="0.01" step="0.01" aria-label="Minimum amount in rupees" value={filters.min} onChange={(event) => filter('min', event.target.value)} /></label>
      <label><span>Max ₹</span><input type="number" min="0.01" step="0.01" aria-label="Maximum amount in rupees" value={filters.max} onChange={(event) => filter('max', event.target.value)} /></label>
      <label className="history-cross"><input type="checkbox" checked={filters.cross} onChange={(event) => filter('cross', event.target.checked)} /> Cross-bank only</label>
    </div>
    {counterparty.error && <p className="analysis-panel-message" role="alert">{counterparty.error.message}</p>}
    {invalid ? <p className="analysis-panel-message" role="alert">Enter a valid date range and positive amounts, with the minimum no higher than the maximum.</p>
      : result.error ? <div className="analysis-panel-message" role="alert">{result.error.message} <button type="button" className="button button-outline" onClick={() => void result.refetch()}>Retry</button></div>
        : result.isLoading ? <p className="analysis-panel-message" role="status">Loading transaction history…</p>
          : !rows.length ? <p className="analysis-panel-message">No visible transactions match the current filters.</p> : <>
            <div className="analysis-table-scroll" tabIndex={0} role="region" aria-label="Transaction results">
              <table className="analysis-table history-table"><thead><tr>
                <th aria-sort={sort === 'id-asc' ? 'ascending' : sort === 'id-desc' ? 'descending' : undefined}><button type="button" onClick={() => sortable('id-asc', 'id-desc')}>Transaction ID <ChevronDown size={13} /></button></th>
                <th aria-sort={sort === 'oldest' ? 'ascending' : sort === 'newest' ? 'descending' : undefined}><button type="button" onClick={() => sortable('newest', 'oldest')}>Date and time <ChevronDown size={13} /></button></th>
                <th>Sender</th><th>Receiver</th><th>Sender bank</th><th>Receiver bank</th>
                <th aria-sort={sort === 'amount-high' ? 'descending' : sort === 'amount-low' ? 'ascending' : undefined}><button type="button" onClick={() => sortable('amount-high', 'amount-low')}>Amount <ChevronDown size={13} /></button></th>
                <th>Direction</th><th>Transfer</th>
              </tr></thead><tbody>{rows.map((item) => <Fragment key={item.transaction_id}><tr>
                <td><button className="analysis-link mono expandable-transaction" type="button" aria-expanded={expanded === item.transaction_id}
                  onClick={() => setExpanded(expanded === item.transaction_id ? undefined : item.transaction_id)}><ChevronRight size={14} />{item.transaction_id}</button></td>
                <td>{formatSimulationTime(item.timestamp)}</td><td>{endpoint(item, 'sender')}</td><td>{endpoint(item, 'receiver')}</td>
                <td>{banks.get(item.sender_bank_id) ?? item.sender_bank_id}</td><td>{banks.get(item.receiver_bank_id) ?? item.receiver_bank_id}</td>
                <td className="mono">{formatRupees(item.amount)}</td><td>{item.receiver_id === viewerId ? 'Incoming' : 'Outgoing'}</td><td>{item.is_cross_bank ? 'Cross-bank' : 'Same bank'}</td>
              </tr>{expanded === item.transaction_id && <tr className="transaction-expansion"><td colSpan={9}><dl>
                <div><dt>Channel</dt><dd>{item.transaction_channel || '—'}</dd></div>
                <div><dt>Synthetic device</dt><dd className="mono">{item.synthetic_device_id || '—'}</dd></div>
                <div><dt>Synthetic location</dt><dd>{item.synthetic_location || '—'}</dd></div>
              </dl></td></tr>}</Fragment>)}</tbody></table>
            </div>
            <div className="analysis-pagination"><span>{number.format((current - 1) * PAGE_SIZE + 1)}–{number.format(Math.min(current * PAGE_SIZE, total))} of {number.format(total)}</span>
              <button type="button" className="button button-outline" disabled={current <= 1} onClick={() => setPage(current - 1)}>Previous</button>
              <button type="button" className="button button-outline" disabled={current >= pages} onClick={() => setPage(current + 1)}>Next</button>
            </div>
          </>}
  </section>;
}
