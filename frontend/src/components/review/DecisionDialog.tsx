import { CircleAlert, Info, LoaderCircle, RotateCcw, ShieldAlert, ShieldCheck, X } from 'lucide-react';
import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { useIdempotencyKey, useReviewAction } from '../../hooks/useReview';
import { ApiError } from '../../services/api';
import type { ActionResult, ReasonCatalogue, ReviewCase, ReviewPriority, ReviewActionRequest } from '../../types/review';
import { REVIEW_PRIORITIES } from '../../types/review';
import { scoreText, titleForReason } from '../../utils/detection';
import { PRIORITY_LABELS, statusLabel } from '../../utils/review';
import { StatusBadge } from './ReviewBadges';

export type DialogKind = 'dismiss' | 'escalate' | 'reopen';

const COPY: Record<DialogKind, { title: string; confirm: string; icon: typeof ShieldAlert; description: string; disclosure: string }> = {
  dismiss: { title: 'Dismiss Alert', confirm: 'Confirm Dismissal', icon: ShieldCheck, description: 'Record that this alert needs no further investigation.',
    disclosure: 'Dismissing this alert records your review decision. The original detection score will remain unchanged.' },
  escalate: { title: 'Escalate Case', confirm: 'Confirm Escalation', icon: ShieldAlert, description: 'Mark this case for further investigation.',
    disclosure: 'This action records a simulated escalation. No real bank or external authority will be contacted.' },
  reopen: { title: 'Reopen Case', confirm: 'Confirm Reopening', icon: RotateCcw, description: 'Return a reviewed case to the queue for another look.',
    disclosure: 'Reopening keeps every earlier decision in the case history. Detection scores are unchanged.' },
};

const CONFLICTS = new Set(['stale_version', 'invalid_transition', 'concurrent_update', 'conflict', 'simulation_inactive', 'idempotency_key_reused']);

function validationText(error: ApiError) {
  const details = Array.isArray(error.details) ? error.details as { msg?: string }[] : [];
  const first = details.find((item) => typeof item.msg === 'string')?.msg?.replace(/^Value error, /, '');
  return first ? `${error.message}: ${first}.` : error.message;
}

export function DecisionDialog({ kind, reviewCase, bankName, catalogue, initialNotes, simulationId, onClose, onDone }: {
  kind: DialogKind; reviewCase: ReviewCase; bankName: string; catalogue: ReasonCatalogue; initialNotes: string; simulationId: string;
  onClose: () => void; onDone: (result: ActionResult) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const ids = useId();
  const copy = COPY[kind];
  const Icon = copy.icon;
  const reasons = kind === 'dismiss' ? catalogue.dismissal : kind === 'escalate' ? catalogue.escalation : catalogue.reopen;
  const [reason, setReason] = useState('');
  const [priority, setPriority] = useState<ReviewPriority | ''>('');
  const [notes, setNotes] = useState(initialNotes);
  const [touched, setTouched] = useState(false);
  const [conflictSeen, setConflictSeen] = useState<number>();
  const action = useReviewAction(simulationId);
  const idempotency = useIdempotencyKey();
  const pending = action.isPending;
  const inFlight = useRef(false);

  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    element?.querySelector<HTMLSelectElement>('select')?.focus();
    return () => element?.close();
  }, []);

  const option = reasons.find((item) => item.code === reason);
  const max = catalogue.note_max_length;
  const min = catalogue.meaningful_notes_min_length;
  const trimmed = notes.trim();
  const notesRequired = kind !== 'dismiss' || Boolean(option?.notes_required);
  const errors = {
    reason: !reason ? 'Choose a reason.' : undefined,
    priority: kind === 'escalate' && !priority ? 'Choose a priority.' : undefined,
    notes: trimmed.length > max ? `Keep notes within ${max.toLocaleString('en-IN')} characters.`
      : notesRequired && !trimmed ? (kind === 'dismiss' ? 'Explain the decision when the reason is Other.' : 'Investigator notes are required.')
        : kind !== 'dismiss' && trimmed.length < min ? `Write at least ${min} characters so the decision can be understood later.` : undefined,
  };
  const valid = !errors.reason && !errors.priority && !errors.notes;
  const allowed = reviewCase.available_actions.includes(kind);
  const error = action.error;
  const conflict = error instanceof ApiError && error.status === 409 && error.code && CONFLICTS.has(error.code);
  // After a conflict the case reloads; the analyst confirms again against the new version.
  const awaitingReview = Boolean(conflict && conflictSeen === reviewCase.version && allowed);

  function submit(event: FormEvent) {
    event.preventDefault();
    setTouched(true);
    if (!valid || pending || !allowed || inFlight.current) return;
    inFlight.current = true;
    const base = { expected_version: reviewCase.version, reason };
    const request: ReviewActionRequest = kind === 'dismiss' ? { action: 'dismiss', body: { ...base, ...(trimmed ? { notes: trimmed } : {}) } }
      : kind === 'escalate' ? { action: 'escalate', body: { ...base, priority: priority as ReviewPriority, notes: trimmed } }
        : { action: 'reopen', body: { ...base, notes: trimmed } };
    const key = idempotency.keyFor(JSON.stringify([reviewCase.case_id, request]));
    setConflictSeen(reviewCase.version);
    action.mutate({ caseId: reviewCase.case_id, request, key }, {
      onSuccess: (result) => { idempotency.reset(); onDone(result); },
      onSettled: () => { inFlight.current = false; },
    });
  }

  const close = () => { if (!pending) onClose(); };
  const show = (field: keyof typeof errors) => touched && errors[field];

  return <dialog ref={dialog} className="review-dialog" aria-labelledby={`${ids}-title`} aria-describedby={`${ids}-description`}
    onCancel={(event) => { event.preventDefault(); close(); }} onClick={(event) => { if (event.target === event.currentTarget) close(); }}>
    <form onSubmit={submit} noValidate>
      <div className="review-dialog-head">
        <span className={`review-dialog-icon review-dialog-${kind}`}><Icon size={18} aria-hidden="true" /></span>
        <div><h2 id={`${ids}-title`}>{copy.title}</h2><p id={`${ids}-description`}>{copy.description}</p></div>
        <button type="button" className="icon-button" aria-label={`Close ${copy.title.toLowerCase()}`} onClick={close} disabled={pending}><X size={17} /></button>
      </div>

      <div className="review-dialog-body">
        <dl className="review-dialog-facts">
          <div><dt>Account ID</dt><dd className="mono">{reviewCase.account_id}</dd></div>
          <div><dt>Bank</dt><dd>{bankName}</dd></div>
          <div><dt>Case ID</dt><dd className="mono">{reviewCase.case_id}</dd></div>
          <div><dt>Current status</dt><dd><StatusBadge status={reviewCase.status} size="small" /></dd></div>
          <div><dt>{kind === 'escalate' ? 'Current risk score' : 'Combined risk score'}</dt><dd>{scoreText(reviewCase.initial_risk_score)}/100</dd></div>
          {kind === 'escalate' && <>
            <div><dt>Behavioural score</dt><dd>{scoreText(reviewCase.behaviour_score)}/100</dd></div>
            <div><dt>Graph score</dt><dd>{scoreText(reviewCase.graph_score)}/100</dd></div>
          </>}
          <div className="review-dialog-wide"><dt>{kind === 'escalate' ? 'Primary detection reasons' : 'Primary detection reason'}</dt>
            <dd>{kind === 'escalate' && reviewCase.reason_codes.length
              ? <span className="review-codes">{reviewCase.reason_codes.slice(0, 6).map((code) => <span key={code} className="mono">{code}</span>)}</span>
              : titleForReason(reviewCase.primary_reason)}</dd></div>
        </dl>

        <label className="review-field">
          <span>{kind === 'dismiss' ? 'Dismissal reason' : kind === 'escalate' ? 'Escalation reason' : 'Reopening reason'} <b aria-hidden="true">*</b></span>
          <span className="select-field"><select value={reason} required aria-invalid={Boolean(show('reason'))} aria-describedby={show('reason') ? `${ids}-reason` : undefined}
            onChange={(event) => setReason(event.target.value)} disabled={pending}>
            <option value="">Select a reason</option>
            {reasons.map((item) => <option key={item.code} value={item.code}>{item.label}</option>)}
          </select></span>
          {show('reason') && <small id={`${ids}-reason`} className="review-field-error">{errors.reason}</small>}
        </label>

        {kind === 'escalate' && <fieldset className="review-field review-priority-field" aria-describedby={show('priority') ? `${ids}-priority` : undefined}>
          <legend>Priority <b aria-hidden="true">*</b></legend>
          <div className="review-priority-options">{REVIEW_PRIORITIES.map((value) => <label key={value} className={`review-priority-option review-priority-${value.toLowerCase()}`}>
            <input type="radio" name={`${ids}-priority`} value={value} checked={priority === value} onChange={() => setPriority(value)} disabled={pending} />
            <span><i aria-hidden="true" />{PRIORITY_LABELS[value]}</span>
          </label>)}</div>
          {show('priority') && <small id={`${ids}-priority`} className="review-field-error">{errors.priority}</small>}
        </fieldset>}

        <label className="review-field">
          <span>{kind === 'dismiss' ? 'Additional investigator notes' : 'Investigator notes'} {notesRequired ? <b aria-hidden="true">*</b> : <em>Optional</em>}</span>
          <textarea value={notes} rows={4} maxLength={max + 200} disabled={pending} aria-invalid={Boolean(show('notes'))}
            aria-describedby={`${ids}-count${show('notes') ? ` ${ids}-notes` : ''}`}
            placeholder={kind === 'escalate' ? 'Describe the evidence that needs further investigation…' : kind === 'reopen' ? 'Explain why the case needs another review…' : 'Add context for this decision…'}
            onChange={(event) => setNotes(event.target.value)} />
          <span className="review-field-meta">
            {show('notes') ? <small id={`${ids}-notes`} className="review-field-error">{errors.notes}</small> : <small>{kind === 'dismiss' ? 'Required when the reason is Other.' : `At least ${min} characters.`}</small>}
            <small id={`${ids}-count`} className={trimmed.length > max ? 'review-count-over' : undefined}>{notes.length.toLocaleString('en-IN')} / {max.toLocaleString('en-IN')}</small>
          </span>
        </label>

        <p className="review-dialog-note"><Info size={14} aria-hidden="true" />{copy.disclosure}</p>

        {!allowed && !conflict && <p className="review-dialog-error" role="alert"><CircleAlert size={14} aria-hidden="true" />
          This action is not available while the case is {statusLabel(reviewCase.status).toLowerCase()}.</p>}
        {error && <div className="review-dialog-error" role="alert"><CircleAlert size={14} aria-hidden="true" /><span>
          {conflict ? <>{error.code === 'simulation_inactive' ? error.message : 'The case changed since you opened it.'} {error.code === 'simulation_inactive' ? null
            : awaitingReview ? 'Loading the latest version…'
              : !allowed ? `It is now ${statusLabel(reviewCase.status).toLowerCase()}, so this action is no longer available.`
                : `It is now ${statusLabel(reviewCase.status).toLowerCase()} (version ${reviewCase.version}). Review it, then confirm again.`}</>
            : error instanceof ApiError && error.status === 422 ? validationText(error)
              : `${error.message} Your notes are kept; try again.`}
        </span></div>}
      </div>

      <div className="review-dialog-foot">
        <button type="button" className="button button-outline" onClick={close} disabled={pending}>Cancel</button>
        <button type="submit" className={`button button-primary review-confirm-${kind}`} disabled={pending || !allowed || awaitingReview} aria-busy={pending}>
          {pending && <LoaderCircle size={15} className="review-spin" aria-hidden="true" />}{pending ? 'Saving…' : copy.confirm}
        </button>
      </div>
    </form>
  </dialog>;
}
