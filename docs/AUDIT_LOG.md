# SENTRY audit log (Phase 5)

> **SIMULATION ONLY.** The audit log records what happened in this prototype. It is not a
> regulatory record and nothing in it is reported outside the app.

Every review step writes an audit event: who did what to which case, when, and what the
detection evidence was at that moment. The log is append-only and can be exported to CSV.

## Event types

| Event | Written when | Actor |
|---|---|---|
| `CASE_CREATED` | detection opens a review case | `SYSTEM` |
| `REVIEW_STARTED` | an analyst starts reviewing | analyst |
| `CASE_DISMISSED` | an analyst dismisses a case | analyst |
| `CASE_ESCALATED` | an analyst escalates a case | analyst |
| `CASE_REOPENED` | an analyst reopens a case | analyst |
| `NOTE_ADDED` | an analyst adds a note | analyst |
| `PRIORITY_CHANGED` | an analyst changes an escalated case's priority | analyst |
| `REPORT_EXPORTED` | someone downloads a CSV export | analyst |

Failed requests (validation errors, invalid transitions, stale versions) write nothing.

## What an event holds

| Field | Notes |
|---|---|
| `event_id` | `EVT-` plus 20 random hex characters |
| `sequence` | insertion order; ties in `created_at` are ordered by it |
| `action_type` | one of the types above |
| `case_id`, `simulation_id`, `batch_id`, `detection_run_id` | where the case came from |
| `account_id`, `bank_id`, `visibility_mode` | which account, in which view |
| `analyst_id`, `analyst_name`, `analyst_role` | copied at write time, so a later rename does not rewrite history |
| `previous_status`, `updated_status` | the transition (equal for notes and priority changes) |
| `priority`, `reason_code`, `notes` | the decision |
| `decision_id`, `note_id` | the review decision or note this event belongs to |
| `risk_score`, `behaviour_score`, `graph_score`, `risk_level`, `reason_codes`, `cluster_id` | detection snapshot, copied from the stored case |
| `metadata` | extra context, for example the reason label, the previous priority, the export's filters and row count |
| `created_at` | server time, UTC, ISO 8601 with `Z` |

Scores and identifiers come from the stored case on the server. The client never sends a
risk score, an analyst or a timestamp.

## Consistency

The case update, the decision row and the audit event are written in one database
transaction. Either all three are committed or none is. A test forces the audit write to
fail and checks that the case status, the decision table and the audit log are unchanged.

## Append-only protection

- The API has no route that edits, replaces or deletes an audit event, a decision or a
  note, and none that clears history. Every `/api/audit` route is `GET`.
- The service layer has no update or delete function for these tables.
- On SQLite, triggers abort any `UPDATE` or `DELETE` on `audit_events`, `review_decisions`
  and `investigation_notes`, and any `DELETE` on `review_cases`. These guard against bugs
  and accidental scripts.

**This is not tamper-proof.** Anyone with write access to the database file can drop the
triggers, edit rows or replace the file. There is no hash chain, signature or external
copy. A production system would need at least: database roles that grant only `INSERT`
and `SELECT` on these tables, a hash chain or signed events, and copies shipped to
write-once storage. On PostgreSQL the SQLite triggers are not installed; use roles or
equivalent triggers there.

## Reading the log

| Endpoint | Purpose |
|---|---|
| `GET /api/audit` | filtered, paginated events (newest first, or `order=oldest`) |
| `GET /api/audit/summary` | event totals, distinct-case counts, recent activity |
| `GET /api/audit/export` | CSV download |
| `GET /api/audit/cases/{case_id}` | one case's history, oldest first |
| `GET /api/audit/accounts/{account_id}` | one account's history in a simulation, oldest first |
| `GET /api/audit/{event_id}` | one event |

Filters on list, summary and export: `simulation_id` (default the active simulation),
`all_simulations`, `detection_run_id`, `account_id`, `case_id`, `bank_id`, `analyst_id`,
`event_type`, `previous_status`, `updated_status`, `priority`, `visibility_mode`, `start`
and `end` (ISO 8601, inclusive, naive values read as UTC). `start` after `end` gets 422
`invalid_date_range`.

### Events versus cases

The summary keeps two kinds of count apart:

- `total_dismissals`, `total_escalations`, `total_reopenings`, `total_notes`: events.
- `cases_ever_dismissed`, `cases_ever_escalated`, `cases_ever_reopened`: distinct cases.

One case can be dismissed, reopened and dismissed again: two dismissal events, one case.
Current case statuses are in `GET /api/reviews/summary`.

## CSV export

`GET /api/audit/export` returns the filtered log as a file download.

| Request | File name |
|---|---|
| default (`dataset=events`) | `FIN06_Audit_Log_2026-12-19.csv` |
| `case_id=CASE-000124` | `FIN06_Case_CASE-000124_History_2026-12-19.csv` |
| `dataset=decisions` | `FIN06_Review_Decisions_2026-12-19.csv` |

The date is the UTC export date. The `X-Export-Rows` header gives the row count, and CORS
exposes it and `Content-Disposition` to the browser.

Event columns: Event ID, Timestamp (UTC), Action, Case ID, Simulation ID, Detection Run ID,
Account ID, Bank, Visibility Mode, Analyst ID, Analyst, Previous Status, Updated Status,
Priority, Risk Score, Behaviour Score, Graph Score, Risk Level, Decision Reason, Reason
Codes, Cluster ID, Notes, Note ID, Decision ID.

Decision columns: Decision ID, Timestamp (UTC), Case ID, Simulation ID, Detection Run ID,
Account ID, Bank, Visibility Mode, Analyst ID, Analyst, Decision, Previous Status, Updated
Status, Priority, Decision Reason, Risk Score, Behaviour Score, Graph Score, Notes.

Format:
- UTF-8 with a byte-order mark, so Excel shows `₹`, accents and other scripts correctly.
- Standard CSV quoting: commas, double quotes and line breaks inside notes survive.
- CRLF line endings. Reason codes are joined with `;`.
- **Formula injection protection.** A text cell starting with `=`, `+`, `-`, `@`, a tab or a
  carriage return gets a leading apostrophe (`'=HYPERLINK(...)`), so a spreadsheet shows it
  as text and never runs it. Numbers are written as numbers.

Excluded, always: ground truth (mule labels, planted patterns, ring IDs), the pseudonym
secret, database URLs and paths, and configuration. Only the columns listed above are
written. Tests check this on every dataset.

Each export is itself recorded as a `REPORT_EXPORTED` event, with the filters, file name and
row count in `metadata`. The event is written after the rows are read, so an export never
contains its own event.

## Retention

- Audit events are never deleted, including when old simulations and detection batches are
  pruned. Use `all_simulations=true` or an older `simulation_id` to read them.
- The log grows without limit. In this prototype that is fine; production would need an
  archival policy.
