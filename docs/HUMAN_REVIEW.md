# SENTRY human review (Phase 5)

> **SIMULATION ONLY.** A review decision records an analyst's judgement about a synthetic
> account. It never freezes or restricts an account, never contacts a bank, regulator or
> customer, never reports anything outside this app and never moves money. It never changes
> a risk score, a detection result or a synthetic label.

Detection flags accounts. A person then reviews each flagged account and records what they
decided and why. This module stores those cases and decisions, and the audit log
([AUDIT_LOG.md](AUDIT_LOG.md)) records every step.

## Analyst identity (simulated)

There is no login. Every action is attributed to one analyst set on the server:

| Setting | Default |
|---|---|
| `FIN06_REVIEW_ANALYST_ID` | `ANALYST-001` |
| `FIN06_REVIEW_ANALYST_NAME` | `Analyst 01` |
| `FIN06_REVIEW_ANALYST_ROLE` | `Fraud Investigator` |

- Requests cannot name an analyst. Request bodies reject unknown fields, so a body with
  `analyst_id` gets 422 and nobody can act as another investigator.
- **This is a simulated identity, not authentication.** Anyone who can reach the API acts as
  this analyst. A production system would replace `get_current_analyst()` in
  `app/core/identity.py` with a real login (for example OIDC) and keep everything else.
- Cases opened by detection are attributed to a separate `SYSTEM` actor.
- Both identities are stored in the `analysts` table, which every decision, note and audit
  event references.

## When cases are opened

After a detection batch completes, the backend opens one `PENDING` case for each account
whose combined score is at or above `FIN06_DETECTION_THRESHOLD` (default 70), in every run of
the batch:

- the shared view, and
- each bank's single-bank view.

An account flagged in both the shared view and its own bank's view therefore has two cases,
one per view. `unique_accounts` in the summary counts accounts.

Opening is idempotent: `(detection_run_id, account_id)` is unique and existing cases are
skipped. Startup runs the same step for the current batch, so a restart never duplicates
cases and fills any gap. Reading a case, an account or a detection result never opens one.

Each case keeps a snapshot of the evidence it was opened on: combined, behaviour and graph
scores, risk level, cluster, primary reason, reason codes and reason details, the threshold,
and the detection run and configuration version. Decisions use this stored snapshot, never
values sent by the client.

Case IDs are sequential: `CASE-000001`, `CASE-000002`, and so on. When the same account and
view were flagged in an earlier detection batch of the same simulation, `previous_case_id`
points to that case.

## Statuses

| Status | Meaning |
|---|---|
| `PENDING` | opened by detection, not reviewed |
| `UNDER_REVIEW` | an analyst has started reviewing |
| `DISMISSED` | the analyst decided no further investigation is needed |
| `ESCALATED` | the analyst marked the case for further (simulated) investigation |
| `REOPENED` | a closed case was reopened for another look |

Allowed transitions:

| From | To |
|---|---|
| `PENDING` | `UNDER_REVIEW`, `DISMISSED`, `ESCALATED` |
| `UNDER_REVIEW` | `DISMISSED`, `ESCALATED` |
| `DISMISSED` | `REOPENED` |
| `ESCALATED` | `REOPENED` |
| `REOPENED` | `UNDER_REVIEW`, `DISMISSED`, `ESCALATED` |

Anything else gets 409 `invalid_transition`, with the allowed statuses in `details`.
Each case response includes `available_actions`, so a client never has to hard-code this
table. A case also accepts a priority change while `ESCALATED`.

## Decisions

### Dismiss

Reasons (`GET /api/reviews/reasons` returns codes and labels):

| Code | Label |
|---|---|
| `LEGITIMATE_MERCHANT` | Legitimate merchant activity |
| `LEGITIMATE_PAYROLL` | Legitimate payroll activity |
| `NORMAL_REMITTANCE` | Normal remittance activity |
| `EXPECTED_ACTIVITY` | Expected customer activity |
| `INSUFFICIENT_EVIDENCE` | Insufficient evidence |
| `DUPLICATE_ALERT` | Duplicate alert |
| `OTHER` | Other (notes required) |

Notes are optional, except for `OTHER`.

### Escalate

Reasons: `SUSPICIOUS_RELATIONSHIPS`, `BEHAVIOURAL_DEVIATION`, `SUSPICIOUS_NETWORK`,
`COORDINATED_MULE_ACTIVITY`, `UNEXPLAINED_PATTERNS`, `FURTHER_INVESTIGATION`, `OTHER`.

Escalation needs a priority (`LOW`, `MEDIUM`, `HIGH`, `CRITICAL`) and notes of at least 10
characters. Escalation is a status in this app; nothing is sent anywhere.

### Reopen

Reasons: `NEW_EVIDENCE`, `DECISION_ERROR`, `QUALITY_REVIEW`, `SUPERVISOR_REQUEST`, `OTHER`.
Notes of at least 10 characters are required. Earlier decisions stay in the history.

### Change priority

Only on an `ESCALATED` case. Needs the new priority and notes of at least 10 characters.
The same priority again gets 409 `priority_unchanged`.

## Notes

- Plain text, up to 2,000 characters. Control characters are removed; HTML is stored as
  text and never rendered by the backend.
- Append-only. To correct a note, add a new one with `referenced_note_id` set to the note
  it corrects. Nothing edits or deletes a note.
- A note does not change the case status or version.

## Safe retries and concurrent changes

**Version check.** Every state-changing request carries `expected_version`, the case version
the analyst saw. The update runs as `UPDATE ... WHERE version = expected_version`, so two
analysts (or two tabs) can never overwrite each other: the second gets 409 `stale_version`
with the current version and status. Reload the case and try again.

**Idempotency.** Send an `Idempotency-Key` header (8-80 characters, any unique value per
user action) to make a retry safe:

- the same key and the same body return the original result with `replayed: true`, and
  nothing is written twice;
- the same key with a different body gets 409 `idempotency_key_reused`.

Without a key, a repeated submission is still stopped by the version check.

**One transaction.** The case update, the decision row and the audit event are committed
together. If any of them fails, all are rolled back, so there is never a decision without
an audit event or an audit event without a decision.

## History and new simulations

- Generating a new simulation never deletes review records. Review tables have no foreign
  keys to simulation, account or detection tables, so pruning old simulations and detection
  batches leaves cases, decisions, notes and audit events intact.
- Lists and summaries default to the active simulation and its current detection batch
  (`run_scope=current`). Pass `simulation_id` and `run_scope=all` to read older history.
- Cases of an inactive simulation are read-only: actions get 409 `simulation_inactive` and
  `available_actions` is empty.
- A newer detection batch of the same simulation opens new cases for the new results. Older
  cases keep their original evidence and stay actionable while the simulation is active.

## What review never changes

- Risk scores, risk levels, detection runs and colours in the investigation and heatmap
  views. Review state is added beside them as separate fields.
- Synthetic ground truth. Review code never reads or writes the `ground_truth` table.
- Evaluation. Precision, recall and the confusion matrix are computed from stored scores and
  ground truth only. They are not recalculated from analyst decisions, and nothing retrains
  a model. Tests check that scores, labels and evaluation results are identical before and
  after decisions.

## Where review state appears in other APIs

| Endpoint | Field |
|---|---|
| `GET /api/detection/accounts/{id}` | `review`: case ID, status, priority, latest decision, version, available actions (null when no case exists in that view) |
| `GET /api/detection/heatmap` | per item `review_status` and `case_id` (null when not flagged) |
| `GET /api/overview` | `review`: case counts for the current detection batch |

## Limitations

- Single simulated analyst, no login, no roles or permissions.
- No assignment workflow: the analyst who acts last is the assigned analyst.
- SQLite allows one writer at a time. Concurrent writes are safe (version check plus
  transactions) but are serialised; heavy multi-user use would need PostgreSQL.
- SQLite triggers stop ordinary updates and deletes of history, but they do not make it
  tamper-proof. See [AUDIT_LOG.md](AUDIT_LOG.md).
