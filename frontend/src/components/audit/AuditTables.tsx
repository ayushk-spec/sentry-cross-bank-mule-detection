import { ArrowDown, ArrowUp, ArrowUpDown, ArrowUpRight, History, Inbox } from 'lucide-react';
import type { KeyboardEvent, ReactNode } from 'react';
import type { AuditEvent, ReviewCase } from '../../types/review';
import { label, scoreText } from '../../utils/detection';
import { eventIcon, eventLabel, formatReviewTime, reasonText } from '../../utils/review';
import { number } from '../../utils/format';
import { EmptyState } from '../ui/Controls';
import { PriorityBadge, StatusBadge } from '../review/ReviewBadges';

export function SkeletonRows({ columns, rows = 7 }: { columns: number; rows?: number }) {
  return <>{Array.from({ length: rows }, (_, row) => <tr key={row} className="audit-skeleton-row" aria-hidden="true">
    {Array.from({ length: columns }, (__, column) => <td key={column}><i style={{ width: `${48 + ((row * 7 + column * 13) % 40)}%` }} /></td>)}
  </tr>)}</>;
}

function SortHeader({ children, active, direction, onClick }: { children: ReactNode; active: boolean; direction?: 'asc' | 'desc'; onClick: () => void }) {
  const Icon = !active ? ArrowUpDown : direction === 'asc' ? ArrowUp : ArrowDown;
  return <button type="button" className={active ? 'audit-sort-active' : undefined} onClick={onClick}>{children}<Icon size={12} aria-hidden="true" /></button>;
}

/** Arrow keys move between rows; Enter or Space opens the focused row. */
function rowKeys(event: KeyboardEvent<HTMLTableRowElement>, open: () => void) {
  if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); open(); return; }
  const next = event.key === 'ArrowDown' ? event.currentTarget.nextElementSibling : event.key === 'ArrowUp' ? event.currentTarget.previousElementSibling : null;
  if (next instanceof HTMLElement) { event.preventDefault(); next.focus(); }
}

export function Pagination({ page, pages, total, size, onPage }: { page: number; pages: number; total: number; size: number; onPage: (page: number) => void }) {
  if (!total) return null;
  return <div className="analysis-pagination audit-pagination">
    <span>{number.format((page - 1) * size + 1)}–{number.format(Math.min(total, page * size))} of {number.format(total)}</span>
    <button type="button" className="button button-outline" disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</button>
    <button type="button" className="button button-outline" disabled={page >= pages} onClick={() => onPage(page + 1)}>Next</button>
  </div>;
}

export function CasesTable({ cases, loading, fetching, banks, sort, onSort, onInvestigate, onHistory, empty }: {
  cases?: ReviewCase[]; loading: boolean; fetching: boolean; banks: Map<string, string>; sort: string; onSort: (sort: string) => void;
  onInvestigate: (item: ReviewCase) => void; onHistory: (item: ReviewCase) => void; empty: ReactNode;
}) {
  const riskActive = sort === 'risk_desc' || sort === 'risk_asc';
  return <div className={`analysis-table-scroll audit-table-scroll${fetching ? ' audit-refreshing' : ''}`} tabIndex={0} role="region" aria-label="Investigation cases">
    <table className="analysis-table audit-table">
      <thead><tr>
        <th scope="col"><SortHeader active={sort === 'case_id'} direction="asc" onClick={() => onSort('case_id')}>Case ID</SortHeader></th>
        <th scope="col">Account ID</th><th scope="col">Bank</th>
        <th scope="col"><SortHeader active={riskActive} direction={sort === 'risk_asc' ? 'asc' : 'desc'} onClick={() => onSort(sort === 'risk_desc' ? 'risk_asc' : 'risk_desc')}>Risk score</SortHeader></th>
        <th scope="col">Review status</th><th scope="col">Priority</th><th scope="col">Assigned analyst</th>
        <th scope="col"><SortHeader active={sort === 'updated_desc'} direction="desc" onClick={() => onSort('updated_desc')}>Last updated</SortHeader></th>
        <th scope="col"><span className="sr-only">Actions</span></th>
      </tr></thead>
      <tbody>
        {loading ? <SkeletonRows columns={9} /> : !cases?.length ? <tr><td colSpan={9}>{empty}</td></tr> : cases.map((item) => <tr key={item.case_id}
          tabIndex={0} onKeyDown={(event) => rowKeys(event, () => onInvestigate(item))} aria-label={`${item.case_id}, account ${item.account_id}, ${label(item.status.toLowerCase())}`}>
          <td className="mono">{item.case_id}{!item.is_current_run && <small className="audit-row-note">Earlier run</small>}</td>
          <td className="mono">{item.account_id}{item.visibility_mode === 'single_bank' && <small className="audit-row-note">Single-bank view</small>}</td>
          <td>{banks.get(item.bank_id) ?? item.bank_id}</td>
          <td><strong>{scoreText(item.initial_risk_score)}</strong><span className="review-muted">/100</span></td>
          <td><StatusBadge status={item.status} size="small" /></td>
          <td><PriorityBadge priority={item.priority} /></td>
          <td>{item.assigned_analyst?.display_name ?? <span className="review-muted">—</span>}</td>
          <td>{formatReviewTime(item.updated_at, true)}</td>
          <td><span className="audit-row-actions">
            <button type="button" className="icon-button" aria-label={`Investigate ${item.account_id}`} title={item.simulation_active ? 'Open investigation' : 'Inactive simulation: open the case history instead'}
              disabled={!item.simulation_active} onClick={() => onInvestigate(item)}><ArrowUpRight size={15} /></button>
            <button type="button" className="icon-button" aria-label={`Activity history for ${item.case_id}`} title="Case history" onClick={() => onHistory(item)}><History size={15} /></button>
          </span></td>
        </tr>)}
      </tbody>
    </table>
  </div>;
}

export function EventsTable({ events, loading, fetching, banks, order, onOrder, onOpen, selected, labels, empty, showSimulation }: {
  events?: AuditEvent[]; loading: boolean; fetching: boolean; banks: Map<string, string>; order: 'newest' | 'oldest'; onOrder: () => void;
  onOpen: (event: AuditEvent) => void; selected?: string; labels: Map<string, string>; empty: ReactNode; showSimulation: boolean;
}) {
  const columns = showSimulation ? 10 : 9;
  return <div className={`analysis-table-scroll audit-table-scroll${fetching ? ' audit-refreshing' : ''}`} tabIndex={-1} role="region" aria-label="Audit events">
    <table className="analysis-table audit-table">
      <thead><tr>
        <th scope="col"><SortHeader active direction={order === 'oldest' ? 'asc' : 'desc'} onClick={onOrder}>Timestamp</SortHeader></th>
        <th scope="col">Event ID</th>{showSimulation && <th scope="col">Simulation</th>}<th scope="col">Account ID</th><th scope="col">Bank</th><th scope="col">Analyst</th>
        <th scope="col">Action</th><th scope="col">Previous status</th><th scope="col">Updated status</th><th scope="col">Details</th>
      </tr></thead>
      <tbody>
        {loading ? <SkeletonRows columns={columns} /> : !events?.length ? <tr><td colSpan={columns}>{empty}</td></tr> : events.map((event) => {
          const Icon = eventIcon(event.action_type);
          const detail = event.action_type === 'REPORT_EXPORTED' ? String(event.metadata.filename ?? 'CSV export')
            : [event.reason_code ? reasonText(event.reason_code, labels) : null, event.notes].filter(Boolean).join(' · ');
          return <tr key={event.event_id} tabIndex={0} className={`audit-event-row${selected === event.event_id ? ' audit-row-selected' : ''}`} onClick={() => onOpen(event)}
            onKeyDown={(keyboard) => rowKeys(keyboard, () => onOpen(event))} aria-label={`${eventLabel(event.action_type)}, ${formatReviewTime(event.created_at)}. Open details`}>
            <td>{formatReviewTime(event.created_at, true)}</td>
            <td className="mono audit-id">{event.event_id}</td>
            {showSimulation && <td className="mono">{event.simulation_id?.slice(0, 8) ?? '—'}</td>}
            <td className="mono">{event.account_id ?? '—'}</td>
            <td>{event.bank_id ? banks.get(event.bank_id) ?? event.bank_id : '—'}</td>
            <td>{event.analyst_name}</td>
            <td><span className="audit-action"><Icon size={13} aria-hidden="true" />{eventLabel(event.action_type)}</span></td>
            <td>{event.previous_status ? <StatusBadge status={event.previous_status} size="small" /> : <span className="review-muted">—</span>}</td>
            <td>{event.updated_status ? <StatusBadge status={event.updated_status} size="small" /> : <span className="review-muted">—</span>}</td>
            <td className="audit-details" title={detail}>{detail || <span className="review-muted">—</span>}</td>
          </tr>;
        })}
      </tbody>
    </table>
  </div>;
}

export function NoResults({ filtered, kind }: { filtered: boolean; kind: 'cases' | 'events' }) {
  return <EmptyState icon={Inbox} title={filtered ? 'No matching records' : kind === 'cases' ? 'No investigation cases' : 'No audit history'}>
    {filtered ? 'Adjust or clear the filters.' : kind === 'cases' ? 'Cases open automatically for flagged accounts once detection completes.' : 'Review actions will appear here as they happen.'}
  </EmptyState>;
}
