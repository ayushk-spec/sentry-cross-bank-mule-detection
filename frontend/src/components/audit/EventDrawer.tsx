import { useQuery } from '@tanstack/react-query';
import { ArrowUpRight, CircleAlert, History, X } from 'lucide-react';
import { useEffect, useRef, type ReactNode } from 'react';
import { auditApi } from '../../services/api';
import type { AuditEvent } from '../../types/review';
import { label, scoreText } from '../../utils/detection';
import { eventIcon, eventLabel, formatReviewTime, PRIORITY_LABELS, reasonText } from '../../utils/review';
import { StatusTransition } from '../review/ReviewBadges';

function Row({ name, children, mono }: { name: string; children: ReactNode; mono?: boolean }) {
  return <div><dt>{name}</dt><dd className={mono ? 'mono' : undefined}>{children ?? '—'}</dd></div>;
}

const METADATA_LABELS: Record<string, string> = {
  reason_label: 'Reason label', previous_priority: 'Previous priority', case_version: 'Case version', trigger: 'Trigger',
  flag_threshold: 'Flag threshold', previous_case_id: 'Previous case', dataset: 'Export dataset', filename: 'File name', rows: 'Rows exported',
  referenced_note_id: 'Corrects note',
};

/** Read-only details of one audit event, including the evidence snapshot stored when it was written. */
export function EventDrawer({ eventId, initial, activeSimulationId, banks, labels, onClose, onInvestigate, onCaseHistory }: {
  eventId: string; initial?: AuditEvent; activeSimulationId?: string; banks: Map<string, string>; labels: Map<string, string>;
  onClose: () => void; onInvestigate: (event: AuditEvent) => void; onCaseHistory: (caseId: string) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const query = useQuery({ queryKey: ['audit-event', eventId], queryFn: ({ signal }) => auditApi.event(eventId, signal), enabled: !initial, staleTime: Infinity });
  const event = initial ?? query.data;

  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);

  const historical = Boolean(event?.simulation_id && activeSimulationId && event.simulation_id !== activeSimulationId);
  const Icon = event ? eventIcon(event.action_type) : History;
  const metadata = Object.entries(event?.metadata ?? {}).filter(([key, value]) => METADATA_LABELS[key] && value != null && value !== '');

  return <dialog ref={dialog} className="audit-drawer" aria-labelledby="audit-drawer-title" onCancel={(e) => { e.preventDefault(); onClose(); }}
    onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}>
    <div className="audit-drawer-inner">
      <div className="audit-drawer-head">
        <span className="review-dialog-icon"><Icon size={17} aria-hidden="true" /></span>
        <div><h2 id="audit-drawer-title">{event ? eventLabel(event.action_type) : 'Audit event'}</h2><p className="mono">{eventId}</p></div>
        <button type="button" className="icon-button" aria-label="Close event details" onClick={onClose} autoFocus><X size={17} /></button>
      </div>
      {!event ? <p className="analysis-panel-message" role={query.error ? 'alert' : 'status'}>{query.error ? <><CircleAlert size={14} /> {query.error.message}</> : 'Loading event…'}</p> : <div className="audit-drawer-body">
        {historical && <p className="audit-historical">Historical simulation <span className="mono">{event.simulation_id?.slice(0, 8)}</span>. The values below are the stored snapshot; the live investigation is no longer available.</p>}
        {event.updated_status && <div className="audit-drawer-transition"><span>Status</span><StatusTransition from={event.previous_status} to={event.updated_status} /></div>}
        <dl className="audit-drawer-facts">
          <Row name="Timestamp">{formatReviewTime(event.created_at)}</Row>
          <Row name="Action performed">{eventLabel(event.action_type)}</Row>
          <Row name="Case ID" mono>{event.case_id}</Row>
          <Row name="Account ID" mono>{event.account_id}</Row>
          <Row name="Bank">{event.bank_id ? banks.get(event.bank_id) ?? event.bank_id : null}</Row>
          <Row name="Visibility mode">{event.visibility_mode ? (event.visibility_mode === 'shared' ? 'Shared view' : 'Single-bank view') : null}</Row>
          <Row name="Analyst">{event.analyst_name} <small className="review-muted">· {event.analyst_role} · <span className="mono">{event.analyst_id}</span></small></Row>
          <Row name="Priority">{event.priority ? PRIORITY_LABELS[event.priority] : null}</Row>
          <Row name="Decision reason">{event.reason_code ? reasonText(event.reason_code, labels) : null}</Row>
          <Row name="Simulation" mono>{event.simulation_id}</Row>
          <Row name="Detection run" mono>{event.detection_run_id}</Row>
        </dl>
        {event.notes && <section className="audit-drawer-section"><h3>Investigator notes</h3><p className="review-text">{event.notes}</p></section>}
        {event.risk_score != null && <section className="audit-drawer-section">
          <h3>Evidence at the time of this event</h3>
          <div className="audit-snapshot">
            <div><span>Risk score</span><strong>{scoreText(event.risk_score)}</strong><small>/100{event.risk_level ? ` · ${label(event.risk_level)}` : ''}</small></div>
            <div><span>Behavioural</span><strong>{scoreText(event.behaviour_score)}</strong><small>/100</small></div>
            <div><span>Graph</span><strong>{scoreText(event.graph_score)}</strong><small>/100</small></div>
          </div>
          {!!event.reason_codes?.length && <div className="review-codes">{event.reason_codes.map((code) => <span key={code} className="mono">{code}</span>)}</div>}
          {event.cluster_id && <p className="review-muted">Cluster <span className="mono">{event.cluster_id}</span></p>}
        </section>}
        {!!metadata.length && <section className="audit-drawer-section"><h3>Context</h3><dl className="audit-drawer-facts">
          {metadata.map(([key, value]) => <Row key={key} name={METADATA_LABELS[key]} mono={key.endsWith('_id')}>{typeof value === 'object' ? JSON.stringify(value) : String(value)}</Row>)}
        </dl></section>}
        <p className="audit-drawer-note">Audit records are append-only. They cannot be edited or deleted.</p>
      </div>}
      {event && <div className="audit-drawer-foot">
        <button type="button" className="button button-outline" disabled={!event.case_id} onClick={() => event.case_id && onCaseHistory(event.case_id)}><History size={14} /> View case history</button>
        <button type="button" className="button button-primary" disabled={!event.account_id || !event.visibility_mode || historical} title={historical ? 'This simulation is no longer active' : undefined}
          onClick={() => onInvestigate(event)}>Open investigation <ArrowUpRight size={14} /></button>
      </div>}
    </div>
  </dialog>;
}
