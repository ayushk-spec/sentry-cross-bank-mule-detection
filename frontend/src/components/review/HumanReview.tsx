import { ArrowUpRight, ChevronDown, CircleAlert, ClipboardList, CornerDownRight, LoaderCircle, Play, RotateCcw, ShieldAlert, ShieldCheck, X } from 'lucide-react';
import { useRef, useState, type ReactNode } from 'react';
import { Link } from 'react-router';
import { useAccountReview, useAddNote, useIdempotencyKey, useReasons, useReviewAction, useReviewCase } from '../../hooks/useReview';
import { ApiError } from '../../services/api';
import type { DetectionScope } from '../../types/detection';
import type { ActionResult, AuditEvent, InvestigationNote, ReviewCase, ReviewCaseDetail } from '../../types/review';
import { scoreText } from '../../utils/detection';
import { eventIcon, eventLabel, formatReviewTime, PRIORITY_LABELS, reasonText, statusLabel } from '../../utils/review';
import { DecisionDialog, type DialogKind } from './DecisionDialog';
import { PriorityBadge, StatusBadge, StatusTransition } from './ReviewBadges';

const NOTE_PREVIEW = 220;

/** Shared state for the review panel and the case activity section of one investigation. */
export function useReviewWorkspace(scope: DetectionScope | undefined, accountId: string | undefined) {
  const lookup = useAccountReview(scope, accountId);
  const caseId = lookup.data?.case?.case_id;
  const detail = useReviewCase(scope?.simulationId, caseId);
  const reasons = useReasons();
  // Drafts belong to one account in one run: opening another account starts with an empty note.
  const owner = `${scope?.runId}/${accountId}`;
  const [drafts, setDrafts] = useState<{ owner: string; text: string; reference?: InvestigationNote }>({ owner, text: '' });
  const current = drafts.owner === owner ? drafts : { owner, text: '', reference: undefined };
  const draft = current.text;
  const reference = current.reference;
  const setDraft = (text: string) => setDrafts((value) => ({ ...(value.owner === owner ? value : { owner }), text }));
  const setReference = (note?: InvestigationNote) => setDrafts((value) => ({ ...(value.owner === owner ? value : { owner, text: '' }), reference: note }));
  const reviewCase: ReviewCase | undefined = detail.data ?? lookup.data?.case ?? undefined;
  const labels = new Map([...(reasons.data?.dismissal ?? []), ...(reasons.data?.escalation ?? []), ...(reasons.data?.reopen ?? [])].map(({ code, label }) => [code, label]));
  return { scope, lookup, detail, reasons, reviewCase, labels, draft, setDraft, reference, setReference } as const;
}
export type ReviewWorkspace = ReturnType<typeof useReviewWorkspace>;

function Fact({ name, children }: { name: string; children: ReactNode }) {
  return <div><dt>{name}</dt><dd>{children}</dd></div>;
}

function Expandable({ text, limit = NOTE_PREVIEW }: { text: string; limit?: number }) {
  const [open, setOpen] = useState(false);
  if (text.length <= limit) return <p className="review-text">{text}</p>;
  return <div className="review-expandable">
    <p className="review-text">{open ? text : `${text.slice(0, limit).trimEnd()}…`}</p>
    <button type="button" className="analysis-link" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? 'Show less' : 'Show more'}<ChevronDown size={13} /></button>
  </div>;
}

/** The latest dismissal or escalation, shown in place of the decision buttons once a case is closed. */
function Outcome({ detail, labels }: { detail?: ReviewCaseDetail; labels: Map<string, string> }) {
  const decision = [...(detail?.decisions ?? [])].reverse().find((item) => item.decision_type === 'DISMISS' || item.decision_type === 'ESCALATE');
  if (!decision) return null;
  return <div className={`review-outcome review-outcome-${decision.decision_type === 'DISMISS' ? 'dismissed' : 'escalated'}`}>
    <strong>{decision.decision_type === 'DISMISS' ? 'Alert dismissed' : 'Case escalated'}</strong>
    <dl>
      <Fact name="Investigator">{decision.analyst.display_name}</Fact>
      <Fact name="Reason">{decision.reason_label ?? reasonText(decision.reason_code, labels)}</Fact>
      <Fact name="Decided">{formatReviewTime(decision.created_at)}</Fact>
      {decision.priority && decision.decision_type === 'ESCALATE' && <Fact name="Priority"><PriorityBadge priority={decision.priority} /></Fact>}
    </dl>
    {decision.notes && <Expandable text={decision.notes} limit={160} />}
  </div>;
}

export function HumanReviewPanel({ workspace, bankName, onNotify }: {
  workspace: ReviewWorkspace; bankName: string; onNotify: (message: string) => void;
}) {
  const { scope, lookup, detail, reasons, reviewCase, labels, draft, setDraft, reference, setReference } = workspace;
  const [dialog, setDialog] = useState<DialogKind>();
  const start = useReviewAction(scope?.simulationId);
  const note = useAddNote(scope?.simulationId);
  const startKey = useIdempotencyKey();
  const noteKey = useIdempotencyKey();
  // Blocks a second click in the same tick, before React re-renders with isPending.
  const inFlight = useRef(false);
  const catalogue = reasons.data;
  const max = catalogue?.note_max_length ?? 2000;
  const unavailable = lookup.error instanceof ApiError && lookup.error.status === 404 && lookup.error.code !== 'account_not_found' && lookup.error.code !== 'account_not_scored';
  const actions = reviewCase?.available_actions ?? [];

  function startReview() {
    if (!reviewCase || start.isPending || inFlight.current) return;
    inFlight.current = true;
    const request = { action: 'start' as const, body: { expected_version: reviewCase.version } };
    start.mutate({ caseId: reviewCase.case_id, request, key: startKey.keyFor(JSON.stringify([reviewCase.case_id, request])) }, {
      onSuccess: (result) => { startKey.reset(); onNotify(result.replayed ? 'Review was already started.' : `Review started on ${result.case.case_id}.`); },
      onSettled: () => { inFlight.current = false; },
    });
  }

  function addNote() {
    const content = draft.trim();
    if (!reviewCase || !content || content.length > max || note.isPending || inFlight.current) return;
    inFlight.current = true;
    const body = { content, ...(reference ? { referenced_note_id: reference.note_id } : {}) };
    note.mutate({ caseId: reviewCase.case_id, body, key: noteKey.keyFor(JSON.stringify([reviewCase.case_id, body])) }, {
      onSuccess: () => { noteKey.reset(); setDraft(''); setReference(undefined); onNotify('Investigation note added.'); },
      onSettled: () => { inFlight.current = false; },
    });
  }

  function decided(result: ActionResult) {
    setDialog(undefined);
    if (result.decision.decision_type !== 'REOPEN') setDraft('');
    const verb = { DISMISS: 'dismissed', ESCALATE: 'escalated', REOPEN: 'reopened' }[result.decision.decision_type as 'DISMISS' | 'ESCALATE' | 'REOPEN'];
    onNotify(`${result.case.case_id} ${verb}${result.case.priority && result.decision.decision_type === 'ESCALATE' ? ` · ${PRIORITY_LABELS[result.case.priority]} priority` : ''}.`);
  }

  const head = <div className="analysis-panel-head review-panel-head"><div><h2 id="human-review-title">Human Review</h2><p>Analyst decision on this alert</p></div>
    {reviewCase && <StatusBadge status={reviewCase.status} />}</div>;

  if (!scope) return null;
  if (lookup.isLoading) return <section className="panel review-panel" aria-labelledby="human-review-title">{head}
    <div className="review-skeleton" aria-busy="true"><i /><i /><i /><i /></div></section>;
  if (lookup.error || !lookup.data) return <section className="panel review-panel" aria-labelledby="human-review-title">{head}
    <p className="analysis-panel-message" role="alert">{unavailable ? 'Human review is unavailable: this backend does not expose the review API.' : lookup.error?.message}
      {!unavailable && <button type="button" className="button button-outline" onClick={() => void lookup.refetch()}>Retry</button>}</p></section>;
  if (!reviewCase) return <section className="panel review-panel" aria-labelledby="human-review-title">{head}
    <p className="review-none"><ClipboardList size={15} aria-hidden="true" /><span>No active review case for this account in this view. {lookup.data.message}</span></p></section>;

  const closed = reviewCase.status === 'DISMISSED' || reviewCase.status === 'ESCALATED';
  const investigator = reviewCase.assigned_analyst ?? catalogue?.analyst;
  const startError = start.error;

  return <section className="panel review-panel" aria-labelledby="human-review-title">
    {head}
    <dl className="review-facts">
      <Fact name="Case ID"><span className="mono">{reviewCase.case_id}</span></Fact>
      <Fact name="Investigator">{investigator ? <>{investigator.display_name}{!reviewCase.assigned_analyst && <small> · not yet assigned</small>}</> : '—'}</Fact>
      <Fact name="Risk score"><strong>{scoreText(reviewCase.initial_risk_score)}</strong>/100</Fact>
      {reviewCase.priority && <Fact name="Priority"><PriorityBadge priority={reviewCase.priority} /></Fact>}
      <Fact name="Opened">{formatReviewTime(reviewCase.created_at)}</Fact>
      <Fact name="Last updated">{formatReviewTime(reviewCase.updated_at)}</Fact>
    </dl>
    {closed && <Outcome detail={detail.data} labels={labels} />}
    {reviewCase.status === 'REOPENED' && reviewCase.latest_decision && <p className="review-previous">Reopened: {reasonText(reviewCase.latest_decision.reason_code, labels)} · {formatReviewTime(reviewCase.latest_decision.created_at, true)}</p>}

    {actions.includes('add_note') && <div className="review-compose">
      <label htmlFor="review-note-draft">Investigation Notes</label>
      {reference && <span className="review-reference"><CornerDownRight size={13} aria-hidden="true" />Correcting the note from {formatReviewTime(reference.created_at, true)}
        <button type="button" aria-label="Stop correcting this note" onClick={() => setReference(undefined)}><X size={12} /></button></span>}
      <textarea id="review-note-draft" rows={3} value={draft} maxLength={max + 200} placeholder="Add your observations…" disabled={note.isPending}
        aria-describedby="review-note-help" aria-invalid={draft.trim().length > max} onChange={(event) => setDraft(event.target.value)} />
      <div className="review-compose-foot">
        <small id="review-note-help" className={draft.trim().length > max ? 'review-count-over' : undefined}>{draft.length.toLocaleString('en-IN')} / {max.toLocaleString('en-IN')}
          {!closed && <span> · Carries into your decision</span>}</small>
        <button type="button" className="button button-outline" disabled={!draft.trim() || draft.trim().length > max || note.isPending} onClick={addNote} aria-busy={note.isPending}>
          {note.isPending && <LoaderCircle size={14} className="review-spin" aria-hidden="true" />}{note.isPending ? 'Adding…' : 'Add note'}</button>
      </div>
      {note.error && <p className="review-inline-error" role="alert"><CircleAlert size={13} aria-hidden="true" />{note.error.message} Your note is kept.</p>}
    </div>}

    <div className="review-actions">
      {actions.includes('start') && <button type="button" className="button button-outline review-start" onClick={startReview} disabled={start.isPending} aria-busy={start.isPending}>
        {start.isPending ? <LoaderCircle size={15} className="review-spin" aria-hidden="true" /> : <Play size={14} aria-hidden="true" />}{start.isPending ? 'Starting…' : 'Start Review'}</button>}
      {(actions.includes('dismiss') || actions.includes('escalate')) && <div className="review-decide">
        {actions.includes('dismiss') && <button type="button" className="button button-outline review-dismiss" disabled={!catalogue || start.isPending} onClick={() => setDialog('dismiss')}><ShieldCheck size={15} aria-hidden="true" />Dismiss Alert</button>}
        {actions.includes('escalate') && <button type="button" className="button button-primary review-escalate" disabled={!catalogue || start.isPending} onClick={() => setDialog('escalate')}><ShieldAlert size={15} aria-hidden="true" />Escalate Case</button>}
      </div>}
      {actions.includes('reopen') && <button type="button" className="button button-outline" disabled={!catalogue} onClick={() => setDialog('reopen')}><RotateCcw size={14} aria-hidden="true" />Reopen Case</button>}
      {!actions.length && <p className="review-previous">{reviewCase.simulation_active ? 'No review actions are available.' : 'This case belongs to an inactive simulation and is read-only.'}</p>}
    </div>
    {startError && <p className="review-inline-error" role="alert"><CircleAlert size={13} aria-hidden="true" />
      {startError instanceof ApiError && startError.status === 409 ? `The case changed (${statusLabel(reviewCase.status).toLowerCase()} now). The latest state is shown; check it before continuing.` : startError.message}</p>}
    {reasons.error && <p className="review-inline-error" role="alert"><CircleAlert size={13} aria-hidden="true" />Decision reasons could not be loaded. <button type="button" className="analysis-link" onClick={() => void reasons.refetch()}>Retry</button></p>}
    <p className="risk-review-note">Simulation only: decisions never change risk scores, labels or evaluation results.</p>

    {dialog && catalogue && <DecisionDialog kind={dialog} reviewCase={reviewCase} bankName={bankName} catalogue={catalogue} simulationId={scope.simulationId}
      initialNotes={dialog === 'reopen' ? '' : draft} onClose={() => setDialog(undefined)} onDone={decided} />}
  </section>;
}

function TimelineItem({ event, labels }: { event: AuditEvent; labels: Map<string, string> }) {
  const Icon = eventIcon(event.action_type);
  const changed = event.previous_status !== event.updated_status;
  const reason = event.reason_code ? reasonText(event.reason_code, labels) : null;
  return <li className={`review-timeline-item review-event-${event.action_type.toLowerCase()}`}>
    <span className="review-timeline-dot"><Icon size={13} aria-hidden="true" /></span>
    <div>
      <div className="review-timeline-title"><strong>{eventLabel(event.action_type)}</strong>{changed && <StatusTransition from={event.previous_status} to={event.updated_status} />}</div>
      <span className="review-timeline-meta">{event.analyst_name} · <time dateTime={event.created_at}>{formatReviewTime(event.created_at)}</time></span>
      {(reason || (event.priority && event.action_type !== 'NOTE_ADDED')) && <span className="review-timeline-meta">{reason}{reason && event.priority && event.action_type !== 'NOTE_ADDED' ? ' · ' : ''}{event.priority && event.action_type !== 'NOTE_ADDED' ? `${PRIORITY_LABELS[event.priority]} priority` : ''}</span>}
      {event.notes && <Expandable text={event.notes} limit={150} />}
    </div>
  </li>;
}

/** Notes and the case's audit history, beneath the detection evidence. */
export function CaseActivity({ workspace, auditPath }: { workspace: ReviewWorkspace; auditPath?: string }) {
  const { detail, reviewCase, labels, setReference } = workspace;
  if (!reviewCase) return null;
  const data = detail.data;
  const notes = data?.notes ?? [];
  const history = data?.history ?? [];
  const byId = new Map(notes.map((item) => [item.note_id, item]));
  const actionable = reviewCase.available_actions.includes('add_note');

  return <section className="panel case-activity" aria-labelledby="case-activity-title">
    <div className="analysis-panel-head"><div><h2 id="case-activity-title">Case activity</h2><p><span className="mono">{reviewCase.case_id}</span> · notes and investigation history</p></div>
      {auditPath && <Link to={auditPath} className="button button-outline">View Full Audit Log <ArrowUpRight size={14} /></Link>}</div>
    {detail.error ? <p className="analysis-panel-message" role="alert">{detail.error.message} <button type="button" className="button button-outline" onClick={() => void detail.refetch()}>Retry</button></p>
      : !data ? <div className="review-skeleton" aria-busy="true"><i /><i /><i /></div> : <div className="case-activity-grid">
        <div>
          <h3>Investigation notes <span>{notes.length}</span></h3>
          {!notes.length ? <p className="review-empty">No notes yet. Notes are kept in order and never edited; add a new note to correct an earlier one.</p>
            : <ol className="review-notes">{notes.map((item) => <li key={item.note_id}>
              <div className="review-note-meta"><strong>{item.analyst.display_name}</strong><time dateTime={item.created_at}>{formatReviewTime(item.created_at)}</time>
                {actionable && <button type="button" className="analysis-link" onClick={() => { setReference(item); document.getElementById('review-note-draft')?.focus(); }}>Correct</button>}</div>
              {item.referenced_note_id && <span className="review-reference"><CornerDownRight size={12} aria-hidden="true" />
                Corrects the note from {byId.has(item.referenced_note_id) ? formatReviewTime(byId.get(item.referenced_note_id)!.created_at, true) : item.referenced_note_id}</span>}
              <Expandable text={item.content} />
            </li>)}</ol>}
        </div>
        <div>
          <h3>Investigation history <span>{history.length}</span></h3>
          {!history.length ? <p className="review-empty">No recorded events.</p>
            : <ol className="review-timeline">{history.map((event) => <TimelineItem key={event.event_id} event={event} labels={labels} />)}</ol>}
        </div>
      </div>}
  </section>;
}
