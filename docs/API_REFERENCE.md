# SENTRY API reference

All data is synthetic. Base URL in development: `http://127.0.0.1:8000`. Interactive docs: `/docs` (Swagger UI)
and `/openapi.json`. Amounts are integer **paise** (1 rupee = 100 paise). Every endpoint is listed below; the sections
after the index give parameters and example responses.

## Endpoint index

| Group | Method | Path | Purpose |
|---|---|---|---|
| Health | GET | `/api/health` | App and database status, active simulation ID |
| Simulation | POST | `/api/simulation/generate` | Generate, store and activate a synthetic dataset |
| Simulation | GET | `/api/simulation/current` | Active simulation configuration |
| Overview | GET | `/api/overview` | Dashboard KPIs, risk distribution, evaluation and review summary |
| Overview | GET | `/api/overview/activity` | Daily transaction count, volume and cross-bank count |
| Overview | GET | `/api/banks` | Per-bank accounts, volumes and cross-bank counts |
| Accounts | GET | `/api/accounts` | Accounts with `bank_id`, `account_type`, `search`, paging |
| Accounts | GET | `/api/accounts/{account_id}` | One account with observable statistics |
| Transactions | GET | `/api/transactions` | Transactions by `visibility_mode` (`all`, `single_bank`, `shared`), bank, account, dates, amounts |
| Detection | POST | `/api/detection/run` | Queue a detection batch for the active simulation |
| Detection | GET | `/api/detection/status` | Latest run status and per-scope progress |
| Detection | GET | `/api/detection/summary` | Scored and flagged counts, risk distribution, clusters |
| Detection | GET | `/api/detection/accounts` | Scored accounts with filters, sort and paging |
| Detection | GET | `/api/detection/accounts/{account_id}` | Scores, reasons, features, cluster and review state |
| Detection | GET | `/api/detection/heatmap` | Bank × risk-level matrix and per-account items |
| Detection | GET | `/api/detection/alerts` | Accounts at or above the threshold |
| Network | GET | `/api/detection/accounts/{account_id}/network` | Bounded 1-2 hop transaction network |
| Network | GET | `/api/detection/accounts/{account_id}/fingerprint` | Historical versus recent behaviour |
| Network | GET | `/api/detection/clusters` | Detected suspicious clusters |
| Network | GET | `/api/detection/clusters/{cluster_id}` | Cluster members and internal transfers |
| Comparison | GET | `/api/comparison/status` | Readiness and compatible runs |
| Comparison | GET | `/api/comparison/summary` | Global or per-bank comparison statistics |
| Comparison | GET | `/api/comparison/accounts` | Per-account comparison with filters and paging |
| Comparison | GET | `/api/comparison/accounts/{account_id}` | Both views of one account with explanations |
| Comparison | GET | `/api/comparison/accounts/{account_id}/network` | Single-bank and shared graphs with differences |
| Comparison | GET | `/api/comparison/newly-flagged` | Accounts flagged only in the shared view |
| Comparison | GET | `/api/comparison/clusters` | Shared versus single-bank suspicious clusters |
| Comparison | GET | `/api/comparison/clusters/{cluster_id}` | One shared cluster with members and transfers |
| Comparison | GET | `/api/comparison/banks` | Per-bank comparison statistics |
| Comparison | GET | `/api/comparison/highlights` | Demo examples chosen by score change |
| Evaluation | GET | `/api/evaluation/status` | Readiness, label summary, validation availability |
| Evaluation | GET | `/api/evaluation/summary` | Confusion matrix, metrics, ROC-AUC and rings for one view |
| Evaluation | GET | `/api/evaluation/confusion-matrix` | TP, TN, FP, FN |
| Evaluation | GET | `/api/evaluation/threshold` | Metrics at one threshold |
| Evaluation | GET | `/api/evaluation/threshold-sweep` | Metrics for every threshold 0-100 |
| Evaluation | GET | `/api/evaluation/optimal-threshold` | Candidate thresholds (never applied automatically) |
| Evaluation | GET | `/api/evaluation/comparison` | Single-bank versus shared on the same accounts |
| Evaluation | GET | `/api/evaluation/false-positives` | Legitimate accounts flagged, by account type |
| Evaluation | GET | `/api/evaluation/patterns` | Recall per planted pattern |
| Evaluation | GET | `/api/evaluation/rings` | Planted-ring coverage and structural matching |
| Evaluation | GET | `/api/evaluation/curves` | ROC and precision-recall curves |
| Evaluation | GET | `/api/evaluation/banks` | Per-bank metrics in both views |
| Human review | GET | `/api/reviews/reasons` | Reason codes, priorities, transitions, current analyst |
| Human review | GET | `/api/reviews/summary` | Case counts by status and priority |
| Human review | GET | `/api/reviews/cases` | Review queue with filters and paging |
| Human review | GET | `/api/reviews/cases/{case_id}` | Case, evidence snapshot, decisions, notes, history |
| Human review | GET | `/api/reviews/accounts/{account_id}` | An account's case in one detection view |
| Human review | POST | `/api/reviews/cases/{case_id}/start` | Move a case to UNDER_REVIEW |
| Human review | POST | `/api/reviews/cases/{case_id}/dismiss` | Dismiss with a reason |
| Human review | POST | `/api/reviews/cases/{case_id}/escalate` | Escalate with a reason, priority and notes |
| Human review | POST | `/api/reviews/cases/{case_id}/reopen` | Reopen a dismissed or escalated case |
| Human review | POST | `/api/reviews/cases/{case_id}/priority` | Change an escalated case's priority |
| Human review | POST | `/api/reviews/cases/{case_id}/notes` | Add a note |
| Human review | GET | `/api/reviews/cases/{case_id}/notes` | List notes, oldest first |
| Audit | GET | `/api/audit` | Audit events with filters and paging |
| Audit | GET | `/api/audit/summary` | Event totals and distinct-case counts |
| Audit | GET | `/api/audit/cases/{case_id}` | One case's history |
| Audit | GET | `/api/audit/accounts/{account_id}` | One account's review history |
| Audit | GET | `/api/audit/{event_id}` | One audit event |
| Export | GET | `/api/audit/export` | CSV download of audit events or review decisions |

## Health, simulation, overview, accounts and transactions

Example responses below are real responses from the default dataset, shortened with `…`.

`GET /api/health`

```json
{"status": "ok", "app": "SENTRY Cross-Bank Mule Network Detection (SIMULATION)", "version": "0.1.0",
 "simulation_mode": true, "database": "ok", "active_simulation_id": "05d67451f3ff42a79e33b34c9d9d74e9",
 "demo_mode": false,
 "generation_limits": {"seed": {"min": 0, "max": 4294967295}, "bank_count": {"min": 2, "max": 20},
   "account_count": {"min": 20, "max": 50000}, "transaction_count": {"min": 100, "max": 500000},
   "mule_percentage": {"min": 0, "max": 50}, "simulation_days": {"min": 30, "max": 730}}}
```

`generation_limits` are the ranges `POST /api/simulation/generate` accepts. With `demo_mode: true`, `account_count` and
`transaction_count` have lower maxima: 5,000 and 60,000 by default, 2,000 and 30,000 on the public Render demo.

`POST /api/simulation/generate` (every field optional; defaults shown)

```bash
curl -X POST http://127.0.0.1:8000/api/simulation/generate -H "Content-Type: application/json" \
  -d '{"seed": 42, "bank_count": 5, "account_count": 2000, "transaction_count": 30000, "mule_percentage": 5, "simulation_days": 90, "enabled_patterns": ["GAT","DMR","RBF","CAL","AEV","CBL"]}'
```

Allowed ranges: `bank_count` 2-20, `account_count` 20-50,000, `transaction_count` 100-500,000,
`mule_percentage` 0-50, `simulation_days` 30-730. Impossible combinations (for example too few mules for the
selected patterns) return `422 invalid_configuration` with the reason. Only one dataset is generated at a time
(`409 generation_in_progress`). In demo mode, larger datasets return `422 demo_limit_exceeded`, and a second
generation within 30 seconds returns `429 generation_cooldown` with `details.retry_after_seconds`.

`GET /api/simulation/current`

```json
{"simulation_id": "05d67451f3ff42a79e33b34c9d9d74e9", "simulation_mode": true, "seed": 42, "bank_count": 5,
 "account_count": 2000, "transaction_count": 30000, "mule_percentage": 5.0, "simulation_days": 90,
 "enabled_patterns": ["GAT", "DMR", "RBF", "CAL", "AEV", "CBL"], "period_start": "2026-01-01T00:00:00",
 "period_end": "2026-04-01T00:00:00", "currency": "INR", "amount_unit": "paise", "is_active": true}
```

`GET /api/overview`

```json
{"simulation_label": "SIMULATION - synthetic data only", "total_accounts": 2000, "total_transactions": 30000,
 "total_banks": 5, "cross_bank_percentage": 76.41, "detection_status": "completed", "detection_threshold": 70.0,
 "flagged_accounts": 19, "suspicious_clusters": 10,
 "risk_distribution": {"low": 1833, "medium": 109, "elevated": 39, "high": 15, "critical": 4},
 "precision": 1.0, "recall": 0.19, "f1_score": 0.319328, "false_positive_count": 0, "false_negative_count": 81,
 "review": {"total_cases": 26, "pending": 22, "under_review": 1, "dismissed": 1, "escalated": 2, "…": "…"}, "…": "…"}
```

`GET /api/accounts?page_size=1`

```json
{"items": [{"account_id": "AC1005113163", "pseudonymous_id": "PSN-d676309d29055b4c7de9d93c", "bank_id": "BANK_A",
  "bank_name": "Bank A", "account_type": "individual", "account_created_at": "2022-08-16T00:31:10",
  "opening_balance": 223500, "current_balance": 0}], "total": 2000, "page": 1, "page_size": 1, "pages": 2000}
```

`GET /api/transactions?visibility_mode=shared&page_size=1`

```json
{"items": [{"transaction_id": "TX00000001", "timestamp": "2026-01-01T00:15:28",
  "sender_id": "PSN-fe2ba8ce5329eb6122ff6dc0", "receiver_id": "PSN-2093295690f9d56142937c5a",
  "sender_bank_id": "BANK_C", "receiver_bank_id": "BANK_B", "is_cross_bank": true, "amount": 759246,
  "transaction_channel": "NEFT", "synthetic_device_id": "DEV-44a2320add79", "synthetic_location": "Ujjain"}],
 "total": 30000, "visibility_mode": "shared", "identifier_type": "pseudonymous_id", "currency": "INR", "amount_unit": "paise"}
```

`GET /api/detection/accounts/{account_id}?visibility_mode=shared` (shortened)

```json
{"account_id": "AC2753539178", "behaviour_score": 76.88, "graph_score": 100.0, "combined_score": 88.44,
 "risk_level": "critical", "flagged": true, "primary_reason": "PASS_THROUGH",
 "reasons": [{"code": "PASS_THROUGH", "title": "Rapid pass-through of funds", "severity": "high", "source": "behaviour",
   "description": "85% of outgoing value (₹1,844,751 in total) was sent on shortly after similar amounts arrived; median time since the previous inflow was 4.6 hours.",
   "strength": 1, "contribution": 20, "is_primary": true},
  {"code": "GAT", "title": "Gather and transfer pattern", "severity": "medium", "source": "graph",
   "description": "Received from 6 distinct senders within 48 hours, then sent on ₹659,783 of the ₹957,640 that arrived.",
   "strength": 0.662, "contribution": 14.79, "is_primary": false}, "…"], "…": "…"}
```

# Detection, comparison, evaluation, review and audit

For the frontend team. Base URL in development: `http://127.0.0.1:8000`. Interactive docs:
`/docs` (Swagger) and `/openapi.json`. All data is synthetic.

## Conventions

- JSON everywhere. Timestamps are ISO 8601 without a time zone (treat as IST).
- Amounts are **integer paise** (`amount_unit: "paise"`). ₹1 = 100 paise.
- Scores are 0-100 with 2 decimals. Risk levels: `low`, `medium`, `elevated`, `high`, `critical`.
- Lists use one page shape: `{items, total, page, page_size, pages}`.
- Errors use one shape:

```json
{"error": {"code": "detection_not_available", "message": "...", "details": {"status": "running"}}}
```

| Status | Codes |
|---|---|
| 404 | `account_not_found`, `bank_not_found`, `account_not_scored`, `cluster_not_found`, `simulation_not_found` |
| 409 | `generation_in_progress`, `detection_not_available`, `comparison_not_available`, `evaluation_not_available`, `simulation_mismatch`, `validation_simulation_incompatible` |
| 422 | `validation_error`, `invalid_configuration`, `bank_id_required` |
| 503 | `no_active_simulation` |

Phase 1 endpoints (`/api/health`, `/api/simulation/*`, `/api/overview*`, `/api/banks`,
`/api/accounts*`, `/api/transactions`) are unchanged, except for the new Overview fields
below. See README.md for them.

## Common detection query parameters

| Parameter | Values | Default | Notes |
|---|---|---|---|
| `visibility_mode` | `shared`, `single_bank` | `shared` | which stored scope to read |
| `bank_id` | e.g. `BANK_A` | none | required with `single_bank`; with `shared` it filters by account bank |
| `threshold` | 0-100 | 70 (`FIN06_DETECTION_THRESHOLD`) | flag cut-off; changes `flagged` only, never scores |

Every detection response includes `scope`:

```json
"scope": {
  "visibility_mode": "shared",
  "bank_id": null,
  "run_id": "9397e82c849240608f5d54994e44b1a1",
  "batch_id": "78d5a1a45d7a4fb28170f5d9b556d83c",
  "analysis_timestamp": "2026-04-01T00:00:00",
  "configuration_version": "phase2-v1-0851c7d8",
  "completed_at": "2026-12-19T08:23:55.262213"
}
```

Before the first run of the active simulation completes, every read endpoint except
`/status` returns `409 detection_not_available`. Show a "detection running" state and
poll `/status`.

## POST /api/detection/run

Queue detection for the active simulation (all scopes). No body. Returns immediately.

- `202`: a new run was queued (`created: true`)
- `200`: a run is already queued or running; that run is returned (`created: false`)

```json
{"batch_id": "cc71…", "simulation_id": "2962…", "status": "queued", "created": true,
 "message": "Detection queued"}
```

A run also starts on its own after each new simulation and at startup when no results exist.

## GET /api/detection/status

Poll every 1-2 s while `status` is `queued` or `running`.

```json
{
  "simulation_id": "35b0…",
  "status": "completed",
  "batch_id": "78d5…",
  "results_available": true,
  "results_batch_id": "78d5…",
  "analysis_timestamp": "2026-04-01T00:00:00",
  "configuration_version": "phase2-v1-0851c7d8",
  "threshold": 70.0,
  "requested_at": "…", "started_at": "…", "completed_at": "…",
  "execution_duration": 12.16,
  "error_message": null,
  "available_modes": [
    {"visibility_mode": "single_bank", "bank_id": "BANK_A", "run_id": "…",
     "scored_accounts": 206, "flagged_accounts": 0, "suspicious_clusters": 0}
  ],
  "completed_scopes": ["bank:BANK_A", "…", "shared"],
  "scopes": [
    {"run_id": "…", "visibility_mode": "shared", "bank_id": null, "status": "completed",
     "execution_duration": 4.83, "scored_accounts": 2000, "visible_transactions": 30000,
     "started_at": "…", "completed_at": "…", "error_message": null}
  ]
}
```

- `status` is the **latest** run: `not_run`, `queued`, `running`, `completed` or `failed`.
- `results_available` and `results_batch_id` refer to the results being served. After a
  failed run, `status` is `failed` but the previous results stay available.
- `scopes` shows progress of the latest run, one row per scope.
- `available_modes` drives the shared vs single-bank comparison view.

## GET /api/detection/summary

Params: common.

```json
{
  "scope": {…},
  "detection_status": "completed",
  "threshold": 70.0,
  "total_scored_accounts": 2000,
  "flagged_accounts": 19,
  "risk_distribution": {"low": 1833, "medium": 109, "elevated": 39, "high": 15, "critical": 4},
  "suspicious_clusters": 10,
  "average_risk_score": 8.07,
  "evidence_incomplete_accounts": 0,
  "primary_reasons_of_flagged": {"GAT": 11, "CBL": 6, "CAL": 1, "PASS_THROUGH": 1}
}
```

## GET /api/detection/accounts

Params: common, plus

| Parameter | Notes |
|---|---|
| `risk_level` | one level |
| `min_score`, `max_score` | 0-100, inclusive |
| `reason_code` | accounts having this reason, e.g. `GAT` |
| `cluster_id` | e.g. `CL-008` |
| `search` | part of an account ID or pseudonymous ID |
| `flagged_only` | `true` = score ≥ threshold |
| `sort` | `combined_desc` (default), `combined_asc`, `behaviour_desc`, `graph_desc`, `account_id` |
| `page`, `page_size` | page_size ≤ 200, default 50 |

```json
{
  "items": [{
    "account_id": "AC2753539178",
    "pseudonymous_id": "PSN-6b4cdca105eec93df8e8dc33",
    "bank_id": "BANK_B",
    "account_type": "individual",
    "behaviour_score": 76.88,
    "graph_score": 100.0,
    "anomaly_score": 67.51,
    "combined_score": 88.44,
    "risk_level": "critical",
    "flagged": true,
    "primary_reason": "PASS_THROUGH",
    "cluster_id": "CL-008",
    "reasons": [{"code": "PASS_THROUGH", "title": "Rapid pass-through of funds", "severity": "high"}]
  }],
  "total": 2000, "page": 1, "page_size": 50, "pages": 40,
  "scope": {…},
  "threshold": 70.0
}
```

`cluster_id` is the account's Louvain community. Look it up in `/clusters` only when it is
stored there (communities with at least one member scoring ≥ 50).

## GET /api/detection/accounts/{account_id}

Params: common. `404 account_not_scored` if the account is not scored in this scope (for
example another bank's account in a single-bank view).

```json
{
  "scope": {…}, "threshold": 70.0,
  "account_id": "AC2753539178", "pseudonymous_id": "PSN-…", "bank_id": "BANK_B",
  "account_type": "individual",
  "behaviour_score": 76.88, "graph_score": 100.0, "anomaly_score": 67.51,
  "combined_score": 88.44, "risk_level": "critical", "flagged": true,
  "evidence_complete": true,
  "primary_reason": "PASS_THROUGH",
  "reasons": [{
    "code": "PASS_THROUGH",
    "title": "Rapid pass-through of funds",
    "severity": "high",
    "description": "85% of outgoing value (₹1,844,751 in total) was sent on shortly after similar amounts arrived; median time since the previous inflow was 4.6 hours.",
    "source": "behaviour",
    "strength": 1.0,
    "contribution": 20.0,
    "is_primary": true,
    "evidence": {"forward_share": 0.852, "forwarding_transfers": 4, "outgoing_value": 184475129, "…": "…"}
  }],
  "cluster_id": "CL-008",
  "community_size": 127,
  "cluster": {"cluster_id": "CL-008", "label": "Detected cluster (not a verified fraud ring)", "…": "same shape as /clusters items"},
  "component_scores": {"behaviour_score": 76.88, "ind_pass_through": 1.0, "contrib_pass_through": 20.0, "graph_score": 100.0, "ind_gat": 0.74, "…": "…"},
  "feature_values": {"in_count": 17, "out_count": 10, "in_value": 187943816, "forward_share": 0.85, "pagerank": 0.0012, "…": "…"}
}
```

- Reasons are sorted by contribution. Contributions are combined-score points; their sum
  is at most `combined_score`.
- `SUSPICIOUS_CLUSTER` is context only and always has contribution 0.
- `component_scores` holds each indicator (`ind_*`, 0-1) and its points (`contrib_*`).
  `feature_values` holds the raw features. Both are for a "details" panel; keys may grow.

## GET /api/detection/accounts/{account_id}/fingerprint

Params: `visibility_mode`, `bank_id`.

```json
{
  "scope": {…}, "account_id": "AC2753539178", "amount_unit": "paise",
  "historical": {"window_days": 60.0, "transactions": 9, "daily_transactions": 0.15,
                 "average_amount": 20488347.0, "unique_counterparties": 7,
                 "daily_unique_counterparties": 0.12, "connected_banks": 4,
                 "incoming_value": 0, "outgoing_value": 0, "retention_ratio": 0.0,
                 "forwarded_share": 0.85, "median_holding_hours": 4.6, "activity_variability": 2.1},
  "recent": {"window_days": 7.0, "transactions": 0, "daily_transactions": 0.0, "…": "same keys"},
  "changes": [{"metric": "daily_transactions", "label": "Daily transactions",
               "historical": 0.15, "recent": 0.0, "ratio": 0.0, "direction": "decrease"}],
  "history_sufficient": true,
  "peak_activity_window": {"window_start": "…", "window_end": "…", "recent_daily_transactions": 4.0,
                           "baseline_daily_transactions": 0.4, "ratio": 6.4},
  "windows": {"baseline_start": "2026-01-24T00:00:00", "recent_start": "2026-03-25T00:00:00",
              "as_of": "2026-04-01T00:00:00", "baseline_days": 60, "recent_days": 7}
}
```

- Values may be `null` when a window has no activity.
- `direction` is `increase`, `decrease` or `new_activity`.
- With `history_sufficient: false`, `changes` is empty: show "not enough history".
- `peak_activity_window` may be `null`.

## GET /api/detection/accounts/{account_id}/network

Params: `visibility_mode`, `bank_id`, `threshold`, plus `hops` (1 or 2, default 1),
`max_nodes` (2-500, default 60), `max_edges` (1-2000, default 150).

```json
{
  "scope": {…}, "center": "AC2753539178", "hops": 1, "max_nodes": 60, "max_edges": 150,
  "truncated": false,
  "nodes": [{"id": "AC2753539178", "account_id": "AC2753539178", "pseudonymous_id": "PSN-…",
             "bank_id": "BANK_B", "account_type": "individual", "external": false,
             "scored": true, "risk_score": 88.44, "risk_level": "critical", "flagged": true,
             "cluster_id": "CL-008", "hop": 0, "is_center": true}],
  "edges": [{"id": "E-AC2753539178-AC5403386717", "source": "AC2753539178",
             "target": "AC5403386717", "total_amount": 93816886, "transaction_count": 2,
             "first_timestamp": "2026-01-06T17:56:12", "last_timestamp": "2026-01-07T09:42:59",
             "cross_bank": true}]
}
```

- One edge per sender→receiver pair (aggregated). Every edge's `source` and `target` is a
  node `id` in the same response.
- In `single_bank` mode, accounts at other banks are `external: true`: their `id` is the
  pseudonym, `account_id` is `null`, `account_type` is `"external"` and they have no score.
- `truncated: true` means limits cut nodes or edges. Edges touching the centre come first.

## GET /api/detection/heatmap

Params: common.

```json
{
  "scope": {…}, "threshold": 70.0,
  "risk_levels": ["low", "medium", "elevated", "high", "critical"],
  "matrix": [{"bank_id": "BANK_A", "counts": {"low": 180, "medium": 14, "elevated": 10, "high": 0, "critical": 2}}],
  "items": [{"account_id": "…", "bank_id": "BANK_A", "account_type": "individual",
             "combined_score": 91.2, "risk_level": "critical", "flagged": true,
             "cluster_id": "CL-003", "primary_reason": "GAT"}]
}
```

`items` has every scored account in the scope (2,000 in the default shared view), sorted
by bank then score.

## GET /api/detection/clusters

Params: `visibility_mode`, `bank_id`, `include_all` (default `false`: suspicious only).

```json
{
  "scope": {…},
  "items": [{
    "cluster_id": "CL-008",
    "label": "Detected cluster (not a verified fraud ring)",
    "community_size": 127,
    "member_count": 17,
    "bank_count": 5,
    "bank_ids": ["BANK_A", "BANK_B", "BANK_C", "BANK_D", "BANK_E"],
    "transaction_count": 580,
    "transaction_volume": 1928580553,
    "cluster_risk": 83.02,
    "is_suspicious": true,
    "supporting_evidence": {
      "suspicious_member_count": 17,
      "links_between_suspicious_members": 43,
      "value_between_suspicious_members": 550327207,
      "top_member_scores": [88.44, 85.49, 75.14],
      "banks_among_suspicious_members": ["BANK_A", "…"],
      "rule": ">= 2 members scoring >= 50 with direct transfers between them",
      "scored_members": 127
    }
  }]
}
```

- `community_size` is the whole Louvain community.
- `member_count` counts members scoring ≥ 50.
- `transaction_count` and `transaction_volume` cover transfers inside the community.

Do not call these "fraud rings": verification comes in the evaluation phase.

## GET /api/detection/clusters/{cluster_id}

Params: `visibility_mode`, `bank_id`, `threshold`. Response: one cluster (fields as above)
plus `scope`, `members` (scored-account rows as in `/accounts`) and `edges` (network edges
between members, same shape as the network endpoint, `id`s are account IDs or pseudonyms).

## GET /api/detection/alerts

Params: common, plus `risk_level`, `reason_code`, `page`, `page_size` (≤ 200).
Accounts at or above the threshold, highest score first.

```json
{
  "items": [{
    "alert_id": "ALT-2c8e57db-AC2753539178",
    "account_id": "AC2753539178", "bank_id": "BANK_B", "account_type": "individual",
    "risk_score": 88.44, "risk_level": "critical",
    "reason_code": "PASS_THROUGH", "reason_title": "Rapid pass-through of funds",
    "cluster_id": "CL-008",
    "detected_at": "2026-12-19T07:53:21",
    "analysis_timestamp": "2026-04-01T00:00:00",
    "source": "batch_detection_run"
  }],
  "total": 19, "page": 1, "page_size": 50, "pages": 1, "scope": {…}, "threshold": 70.0
}
```

Alerts come from a batch run, not live monitoring. For the planned "Replay simulation" feed,
the frontend can replay transactions in time order and surface these alerts as replay time
passes the account's activity. `alert_id` is stable within one run only.

## GET /api/overview: new and changed fields

```json
{
  "…": "Phase 1 fields unchanged",
  "detection_status": "completed",
  "detection_results_available": true,
  "detection_threshold": 70.0,
  "flagged_accounts": 19,
  "suspicious_clusters": 10,
  "risk_distribution": {"low": 1833, "medium": 109, "elevated": 39, "high": 15, "critical": 4},
  "average_risk_score": 8.07,
  "evaluation_available": true,
  "rings_detected": 10,
  "rings_missed": 13,
  "verified_rings_detected": 6,
  "verified_rings_missed": 17,
  "planted_rings": 23,
  "precision": 1.0,
  "recall": 0.19,
  "f1_score": 0.319328,
  "false_positive_count": 0,
  "false_negative_count": 81
}
```

Detection fields come from the shared view and are `null` until a run has completed.

Evaluation fields (Phase 4) come from the evaluation module: shared view, operational
threshold, aggregate figures only. They are `null`, with `evaluation_available: false`,
until detection results and labels exist. `evaluation_available`, `rings_missed`,
`verified_rings_missed`, `planted_rings` and `false_negative_count` are new fields; no
existing field changed type.
- `rings_detected`: planted rings with at least one member flagged.
- `verified_rings_detected`: planted rings matched one-to-one by a detected suspicious
  cluster (Jaccard ≥ 0.5).
- `suspicious_clusters` is still the count of detected clusters, which are not verified rings.

---

# Phase 3: cross-bank comparison

All comparison endpoints read stored detection results; none re-runs detection. How the
comparison works: [CROSS_BANK_COMPARISON.md](CROSS_BANK_COMPARISON.md).

## Common comparison parameters

| Parameter | Values | Default | Notes |
|---|---|---|---|
| `simulation_id` | simulation ID | none | optional guard; if it is not the active simulation: `409 simulation_mismatch` |
| `threshold` | 0-100 | 70 | applied to **both** views; changes flags and statuses, never scores |

Every response except `/status` includes `scope`:

```json
"scope": {
  "simulation_id": "35b0…",
  "batch_id": "78d5…",
  "shared_run_id": "9397…",
  "single_bank_run_ids": {"BANK_A": "04d9…", "BANK_B": "…"},
  "analysis_timestamp": "2026-04-01T00:00:00",
  "configuration_version": "phase2-v1-0851c7d8",
  "readiness": "ready"
}
```

When results are not usable, every endpoint except `/status` returns:

```json
{"error": {"code": "comparison_not_available",
           "message": "Cross-bank comparison is not available yet (readiness: detection_running).",
           "details": {"readiness": "detection_running", "missing_runs": ["shared", "bank:BANK_A", "…"],
                       "incompatible_runs": []}}}
```

Comparison status values: `NEWLY_FLAGGED`, `FLAGGED_IN_BOTH`, `NO_LONGER_FLAGGED`,
`UNFLAGGED_IN_BOTH`, `INSUFFICIENT_DATA`. `risk_delta` = shared combined score − single-bank
combined score; it is `null` for `INSUFFICIENT_DATA`, never 0.

## GET /api/comparison/status

```json
{
  "comparison_available": true,
  "readiness": "ready",
  "simulation_id": "35b0…",
  "detection_status": "completed",
  "results_batch_id": "78d5…",
  "newer_detection_in_progress": false,
  "threshold": 70.0,
  "shared_run": {"scope": "shared", "visibility_mode": "shared", "bank_id": null, "run_id": "9397…",
                 "status": "completed", "analysis_timestamp": "2026-04-01T00:00:00",
                 "configuration_version": "phase2-v1-0851c7d8", "scored_accounts": 2000,
                 "visible_transactions": 30000, "compatible": true, "issues": []},
  "bank_runs": [{"scope": "bank:BANK_A", "visibility_mode": "single_bank", "bank_id": "BANK_A", "…": "same fields"}],
  "missing_runs": [],
  "incompatible_runs": [],
  "compatibility_checks": {"same_simulation": true, "same_analysis_timestamp": true,
                           "same_configuration_version": true, "same_threshold": true, "all_runs_completed": true},
  "eligibility": [{"bank_id": "BANK_A", "accounts": 206, "scored_in_bank_view": 206, "scored_in_shared_view": 206}],
  "message": "All single-bank runs and the shared run are compatible."
}
```

`readiness`: `ready`, `partial` (some bank runs unusable; their accounts are
`INSUFFICIENT_DATA`), `detection_running`, `detection_failed`, `not_run`, `unavailable`.

## GET /api/comparison/summary

Params: common, plus `bank_id` for the selected-bank comparison (that bank's own accounts).
Real values from the default dataset:

```json
{
  "scope": {…},
  "comparison_scope": "global",
  "bank_id": null,
  "threshold": 70.0,
  "eligible_accounts": 2000,
  "compared_accounts": 2000,
  "insufficient_data_accounts": 0,
  "single_bank_flagged": 7,
  "shared_flagged": 19,
  "newly_flagged": 12,
  "flagged_in_both": 7,
  "no_longer_flagged": 0,
  "unflagged_in_both": 1981,
  "net_flagged_change": 12,
  "average_single_bank_risk": 5.15,
  "average_shared_risk": 8.07,
  "average_risk_delta": 2.92,
  "average_behaviour_delta": 0.17,
  "average_graph_delta": 5.67,
  "accounts_with_higher_risk": 1744,
  "accounts_with_lower_risk": 26,
  "accounts_with_unchanged_risk": 230,
  "risk_level_transitions": {"low": {"low": 1833, "medium": 18, "elevated": 0, "high": 0, "critical": 0}, "…": "…"},
  "connections": {"average_single_bank_reach_2hop": 507.1, "average_shared_reach_2hop": 1175.47,
                  "accounts_with_additional_reach": 1990},
  "clusters": {"single_bank_suspicious_clusters": 2, "shared_suspicious_clusters": 10,
               "cross_bank_suspicious_clusters": 10},
  "transactions": {"simulation_total": 30000, "cross_bank_total": 22924},
  "verified_additional_detections": 12,
  "evaluation": {
    "single_bank": {"precision": 1.0, "recall": 0.07, "f1_score": 0.130841, "false_positive_count": 0,
                    "false_negative_count": 93, "verified_rings_detected": 1, "verified_rings_missed": 22,
                    "rings_with_flagged_member": 6},
    "shared": {"precision": 1.0, "recall": 0.19, "f1_score": 0.319328, "false_positive_count": 0,
               "false_negative_count": 81, "verified_rings_detected": 6, "verified_rings_missed": 17,
               "rings_with_flagged_member": 10},
    "previously_detected_mules_missed": 0,
    "evaluated_accounts": 2000,
    "label_version": "c1dd15b6bd3a2ce0"
  },
  "evaluation_note": "Comparison statuses and scores never use ground truth. The evaluation block …"
}
```

Phase 4:
- `verified_additional_detections` counts actual mules flagged only in the shared view.
- `evaluation` holds aggregate figures from the evaluation module for the compared accounts.
- Both are `null` when evaluation is unavailable.
- Comparison statuses and scores are unchanged and never use labels.

- `risk_level_transitions[single_level][shared_level]` counts compared accounts.
- With `bank_id`, `transactions` becomes
  `{visible_to_bank, cross_bank_touching_bank, simulation_total}`.
- Flag counts are over compared accounts only, so both views use the same population.

## GET /api/comparison/accounts

Params: common, plus

| Parameter | Notes |
|---|---|
| `bank_id` | account's bank |
| `account_id` | part of an account or pseudonymous ID |
| `status` | one comparison status |
| `min_delta`, `max_delta` | risk_delta range (−100 to 100) |
| `risk_level` | shared-view risk level |
| `single_bank_risk_level` | single-bank risk level |
| `shared_flagged`, `single_bank_flagged` | `true` / `false` |
| `sort` | `risk_delta_desc` (default), `risk_delta_asc`, `shared_score_desc`, `single_bank_score_desc`, `graph_delta_desc`, `account_id` |
| `page`, `page_size` | page_size ≤ 200, default 50 |

```json
{
  "items": [{
    "account_id": "AC1182350153",
    "pseudonymous_id": "PSN-5b02aa7ccc510a7963eb3def",
    "bank_id": "BANK_A",
    "account_type": "individual",
    "single_bank": {"available": true, "behaviour_score": 45.67, "graph_score": 84.64, "anomaly_score": 22.67,
                    "combined_score": 65.16, "risk_level": "elevated", "flagged": false, "cluster_id": "CL-003",
                    "primary_reason": "GAT", "reason_codes": ["GAT", "PASS_THROUGH"], "in_suspicious_cluster": false},
    "shared": {"available": true, "behaviour_score": 73.0, "graph_score": 98.06, "anomaly_score": 52.02,
               "combined_score": 85.53, "risk_level": "critical", "flagged": true, "cluster_id": "CL-001",
               "primary_reason": "GAT",
               "reason_codes": ["BEHAVIOUR_ANOMALY", "GAT", "NETWORK_CONTEXT", "PASS_THROUGH", "SHARED_DEVICE", "SUSPICIOUS_CLUSTER"],
               "in_suspicious_cluster": true},
    "risk_delta": 20.37,
    "behaviour_delta": 27.33,
    "graph_delta": 13.42,
    "comparison_status": "NEWLY_FLAGGED",
    "new_reason_codes": ["BEHAVIOUR_ANOMALY", "NETWORK_CONTEXT", "SHARED_DEVICE", "SUSPICIOUS_CLUSTER"],
    "removed_reason_codes": [],
    "connections": {"direct_counterparties": 20, "single_bank_reach_2hop": 194, "shared_reach_2hop": 1436,
                    "additional_reach_2hop": 1242}
  }],
  "total": 2000, "page": 1, "page_size": 50, "pages": 40, "scope": {…}, "threshold": 70.0
}
```

- `cluster_id` values are community IDs local to each run. Never compare a single-bank
  `cluster_id` with a shared one.
- For an `INSUFFICIENT_DATA` account, the missing view has `available: false` and `null`
  scores.

## GET /api/comparison/newly-flagged

Same item shape and paging as `/accounts`, fixed to `status=NEWLY_FLAGGED`. Params:
`bank_id`, `sort` (default `shared_score_desc`), `page`, `page_size`, `threshold`.

## GET /api/comparison/accounts/{account_id}

`account_id` may be an account ID or a pseudonymous ID. Response: the `/accounts` item plus:

- `single_bank.reasons`, `shared.reasons`: full reason objects (as in
  `/api/detection/accounts/{id}`).
- `single_bank.cluster`, `shared.cluster`:
  `{cluster_id, community_size, suspicious_members, is_suspicious, cluster_risk, is_member, banks_among_suspicious_members}`
  or `null`.
- `single_bank.components`, `shared.components`: indicators and contributions.
- `explanation`:

```json
"explanation": {
  "summary": "Crossed the threshold only in the shared view: combined score +20.4 points; additional connected accounts became visible.",
  "codes": [
    {"code": "ADDITIONAL_CONNECTIONS_VISIBLE", "title": "Additional connected accounts became visible",
     "detail": "Within 2 hops the account reaches 1436 accounts in the shared view versus 194 in its own bank's view (1242 more). …",
     "evidence": {"single_bank_reach_2hop": 194, "shared_reach_2hop": 1436, "additional": 1242}},
    {"code": "NETWORK_CONTEXT_CHANGED", "title": "More value involves high-evidence accounts",
     "detail": "Share of transaction value with accounts showing strong pattern evidence: 0% in the bank's view, 45% in the shared view.",
     "evidence": {"single_bank": 0.0, "shared": 0.4474}}
  ],
  "metrics": {"single_bank_connections_2hop": 194, "shared_connections_2hop": 1436, "additional_connections_2hop": 1242,
              "direct_counterparties": 20, "single_bank_graph_score": 84.64, "shared_graph_score": 98.06,
              "graph_score_delta": 13.42, "single_bank_behaviour_score": 45.67, "shared_behaviour_score": 73.0,
              "behaviour_score_delta": 27.33, "anomaly_score_delta": 29.35, "risk_delta": 20.37,
              "new_reason_codes": ["BEHAVIOUR_ANOMALY", "NETWORK_CONTEXT", "SHARED_DEVICE", "SUSPICIOUS_CLUSTER"],
              "removed_reason_codes": []},
  "feature_changes": [{"feature": "shared_device_accounts", "group": "behaviour", "single_bank": 0.0, "shared": 5.0, "delta": 5.0}],
  "component_changes": [{"component": "contrib_shared_device", "single_bank": 0.0, "shared": 20.0, "delta": 20.0}]
}
```

Explanation codes are listed in CROSS_BANK_COMPARISON.md §5. `404 account_not_found` for
unknown IDs.

## GET /api/comparison/accounts/{account_id}/network

Params: `depth` (1-3, default 2), `max_nodes` (2-400, default 80), `max_edges` (1-2000,
default 200), `threshold`, `simulation_id`. Returns 409 if the account's bank has no
compatible single-bank run.

```json
{
  "scope": {…}, "threshold": 70.0,
  "account_id": "AC1182350153", "center_id": "PSN-5b02aa7ccc510a7963eb3def", "bank_id": "BANK_A",
  "depth": 2, "max_nodes": 80, "max_edges": 200,
  "comparison_status": "NEWLY_FLAGGED", "risk_delta": 20.37,
  "single_bank_graph": {
    "nodes": [{"id": "PSN-08d65cd4f4392b0eff7b306a", "account_id": null, "bank_id": "BANK_B", "account_type": null,
               "risk_score": null, "risk_level": null, "flagged": null, "cluster_id": null,
               "visibility_status": "external_counterparty", "hop": 1, "is_center": false}],
    "edges": [{"id": "E-PSN-…-PSN-…", "source": "PSN-…", "target": "PSN-…", "transaction_count": 2,
               "total_amount": 22208825, "cross_bank": true, "first_timestamp": "2026-01-04T19:28:50",
               "last_timestamp": "2026-01-09T04:50:13", "newly_visible": false, "visibility": null}],
    "truncated": true,
    "full_neighbourhood": {"nodes": 195, "edges": 566}
  },
  "shared_graph": {
    "nodes": [{"id": "PSN-67f1f70ec36288d1f31255b8", "account_id": "AC7154602159", "bank_id": "BANK_B",
               "account_type": "payroll", "risk_score": 30.66, "risk_level": "medium", "flagged": false,
               "cluster_id": "CL-009", "single_bank_risk_score": 21.06, "risk_delta": 9.6,
               "comparison_status": "UNFLAGGED_IN_BOTH", "visibility_status": "other_bank", "node_status": "new",
               "hop": 2, "single_bank_hop": null, "is_center": false}],
    "edges": [{"id": "E-PSN-bdd2e627ea841b20acf1e032-PSN-6798e9c5a87b4fefb3c997c1",
               "source": "PSN-bdd2e627ea841b20acf1e032", "target": "PSN-6798e9c5a87b4fefb3c997c1",
               "transaction_count": 3, "total_amount": 11266594, "cross_bank": true,
               "first_timestamp": "2026-01-04T11:36:13", "last_timestamp": "2026-03-04T11:33:31",
               "newly_visible": true, "visibility": "shared_only"}],
    "truncated": true,
    "full_neighbourhood": {"nodes": 1437, "edges": 8293}
  },
  "differences": {
    "common_node_ids": ["…31 ids"], "new_node_ids": ["…49 ids"], "limit_affected_node_ids": [],
    "common_edge_ids": ["…42 ids"], "new_edge_ids": ["…143 ids"], "limit_affected_edge_ids": [],
    "newly_visible_banks": [],
    "additional_connections": 1242, "additional_connections_shown": 49, "additional_edges": 7727,
    "new_nodes_by_hop": {"2": 1242}, "closer_in_shared_view": 0, "neighbourhood_size_change": 1242,
    "note": "'new' compares full, untruncated neighbourhoods; …"
  }
}
```

Frontend rules:
- **IDs.** Node `id` is the pseudonymous ID in both graphs; edge `id` is
  `E-{source}-{target}` for a directed pair. Same pair, same ID in both graphs.
- **Subset.** The single-bank graph is always a subset of the shared graph. Lay out the
  shared graph and reuse those positions on the left.
- **Node status** (shared graph): `common`, `new`, or `limit_affected`. Highlight `new`; dim
  `limit_affected`, which is hidden only by the limits and is not a discovery.
- **Edge visibility:** `common`, `limit_affected`, `bank_visible_newly_linked` or
  `shared_only`. `newly_visible` is true for the last two.
- **Counts.** `differences.additional_*` and `new_nodes_by_hop` describe the full
  neighbourhoods. `*_shown` counts only what is drawn.

## GET /api/comparison/clusters

Params: common, plus `bank_id` (shared clusters with suspicious members at that bank, and
that bank's own clusters).

```json
{
  "scope": {…}, "threshold": 70.0,
  "summary": {"single_bank_suspicious_clusters": 2, "shared_suspicious_clusters": 10,
              "cross_bank_suspicious_clusters": 10, "merged_shared_clusters": 1, "new_in_shared_view": 10,
              "fragmented_single_bank_clusters": 0,
              "matching_method": "account-membership Jaccard per bank, significant at >= 0.3"},
  "shared_clusters": [{
    "cluster_id": "CL-008", "label": "Detected cluster (not a verified fraud ring)",
    "member_count": 127, "suspicious_member_count": 17, "bank_count": 5,
    "bank_ids": ["BANK_A", "BANK_B", "BANK_C", "BANK_D", "BANK_E"],
    "suspicious_member_banks": ["BANK_A", "BANK_B", "BANK_C", "BANK_D", "BANK_E"],
    "internal_transaction_count": 580, "total_transaction_volume": 1928580553, "cluster_risk": 83.02,
    "flagged_account_count": 7, "single_bank_flagged_count": 3, "newly_flagged_count": 4,
    "single_bank_groups": 47, "significant_single_bank_groups": [], "merged": false,
    "related_single_bank_clusters": [{"group": "BANK_E/CL-010", "bank_id": "BANK_E", "cluster_id": "CL-010",
                                      "overlap": 5, "jaccard": 0.2, "share_of_shared_bank_members": 0.2778,
                                      "share_of_single_group": 0.4167, "significant": false,
                                      "is_suspicious_in_bank_view": false}],
    "membership_overlap": {"members_in_suspicious_single_bank_clusters": 3,
                           "share_in_suspicious_single_bank_clusters": 0.0236, "matched_members": 127},
    "newly_visible_connections": 174, "newly_visible_connection_value": 1723922722,
    "internal_pairs": 204, "cross_bank_internal_pairs": 144,
    "comparison_tags": ["cross_bank", "new_in_shared_view"],
    "supporting_evidence": {"suspicious_member_count": 17, "links_between_suspicious_members": 43, "…": "Phase 2 evidence"}
  }],
  "single_bank_clusters": [{
    "group": "BANK_B/CL-007", "bank_id": "BANK_B", "cluster_id": "CL-007", "label": "…",
    "own_member_count": 27, "community_size_in_bank_view": 87, "suspicious_member_count": 3, "cluster_risk": 74.96,
    "related_shared_clusters": [{"cluster_id": "CL-012", "overlap": 7, "jaccard": 0.2059, "share_of_single_group": 0.2593,
                                 "significant": false, "is_suspicious_in_shared_view": false}],
    "fragmented": false, "comparison_status": "not_suspicious_in_shared_view", "supporting_evidence": {…}
  }]
}
```

- `member_count` is the whole shared community. `suspicious_member_count` counts members
  scoring ≥ 50.
- `newly_visible_connections` counts transfers inside the shared community between members
  that sat in different single-bank groups.
- Single-bank `comparison_status`: `matched`, `fragmented` or
  `not_suspicious_in_shared_view`.

## GET /api/comparison/clusters/{cluster_id}

`cluster_id` is a shared-run community ID. Params: `max_edges` (default 300), `threshold`.
Response: the shared cluster item above, plus:

- `nodes`:
  `[{id, account_id, bank_id, account_type, shared_risk_score, shared_risk_level, single_bank_risk_score, single_bank_risk_level, risk_delta, comparison_status, shared_flagged, single_bank_flagged, single_bank_group, suspicious_member}]`
  (every member).
- `edges`: internal transfers, `connects_separate_groups` first, same ID format as the
  network endpoint.
- `edges_truncated`, `max_edges`.
- `bank_breakdown`:
  `[{bank_id, members, suspicious_members, shared_flagged, single_bank_flagged, single_bank_groups}]`.

`404 cluster_not_found` for unknown IDs.

## GET /api/comparison/banks

```json
{
  "scope": {…}, "threshold": 70.0,
  "items": [{"bank_id": "BANK_A", "bank_name": "Bank A", "single_bank_run_id": "04d9…",
             "eligible_accounts": 206, "compared_accounts": 206, "insufficient_data_accounts": 0,
             "single_bank_flagged": 0, "shared_flagged": 2, "newly_flagged": 2, "flagged_in_both": 0,
             "no_longer_flagged": 0, "net_flagged_change": 2, "average_single_bank_risk": 6.88,
             "average_shared_risk": 10.8, "average_risk_delta": 3.92,
             "transactions_visible_to_bank": 5131, "transactions_not_visible_to_bank": 24869,
             "cross_bank_transactions": 4806, "connected_bank_count": 4,
             "connected_banks": ["BANK_B", "BANK_C", "BANK_D", "BANK_E"],
             "single_bank_suspicious_clusters": 0, "shared_suspicious_clusters": 8, "cross_bank_suspicious_clusters": 8}],
  "totals": {"transactions": 30000, "cross_bank_transactions": 22924, "note": "Totals count each transaction once; …"}
}
```

## GET /api/comparison/highlights

```json
{
  "scope": {…}, "threshold": 70.0,
  "items": [
    {"type": "newly_flagged", "title": "Flagged only in the shared view", "account_id": "AC1182350153",
     "pseudonymous_id": "PSN-…", "bank_id": "BANK_A", "cluster_id": null, "comparison_status": "NEWLY_FLAGGED",
     "single_bank_score": 65.16, "shared_score": 85.53, "risk_delta": 20.37, "metric": "shared_score",
     "value": 85.53, "summary": "Below the threshold in its own bank's view, 85.53 in the shared view (threshold 70)."},
    {"type": "multi_bank_suspicious_community", "title": "Suspicious community spanning several banks",
     "account_id": null, "cluster_id": "CL-008", "metric": "banks_among_suspicious_members", "value": 5,
     "summary": "CL-008: 17 high-scoring members across 5 banks (…). Detected cluster (not a verified fraud ring).", "…": "…"}
  ],
  "selection_note": "Chosen from detection scores only; no ground-truth labels are used."
}
```

`type` is one of:
- `largest_graph_score_increase`
- `largest_risk_increase`
- `largest_risk_reduction`
- `most_new_connections`
- `newly_flagged`
- `multi_bank_suspicious_community`

Each appears only when a real example exists. Score-change examples need a change of at
least 1 point. `items` may be empty.

---

# Phase 4: performance evaluation

Evaluation compares stored predictions with the synthetic ground truth. It never re-runs
detection, never changes stored scores, and returns aggregate figures only (no list of which
accounts are mules). How it works: [EVALUATION.md](EVALUATION.md). All figures are
synthetic.

## Conventions

- **Ratios** (precision, recall, rates) are 0-1 with up to 6 decimals. The frontend formats
  percentages. Differences between ratios end in `_change_pp` and are percentage points
  (shared minus single-bank).
- **Undefined metrics** are `null`, with the reason in `undefined_metrics`, for example
  `{"precision": "no accounts flagged (TP + FP = 0)"}`.
- **Common parameters:**

| Parameter | Values | Default | Notes |
|---|---|---|---|
| `simulation_id` | simulation ID | none | guard; if not the active simulation: `409 simulation_mismatch` |
| `threshold` | 0-100, decimals allowed | 70 | evaluation only; never changes alerts or the operational threshold |
| `visibility_mode` | `shared`, `single_bank` | `shared` | single-view endpoints; `single_bank` = each account scored by its own bank's run |
| `bank_id` | bank ID | none | that bank's accounts (for `/rings`: rings with a member at that bank) |

- **`scope`:** every response except `/status` carries it:

```json
"scope": {"simulation_id": "35b0…", "batch_id": "78d5…", "shared_run_id": "9397…",
          "single_bank_run_ids": {"BANK_A": "04d9…", "…": "…"}, "analysis_timestamp": "2026-04-01T00:00:00",
          "configuration_version": "phase2-v1-0851c7d8", "readiness": "ready", "label_version": "c1dd15b6bd3a2ce0"}
```

- **`label_version`:** a hash of the label table. It changes if the labels change.
- **`population`:**

```json
"population": {"accounts_in_scope": 2000, "evaluated_accounts": 2000, "actual_mules": 100,
               "legitimate_accounts": 1900,
               "excluded": {"missing_prediction": 0, "incomplete_evidence": 0, "missing_ground_truth": 0,
                            "inconsistent_ground_truth": 0},
               "excluded_total": 0, "duplicate_predictions_dropped": 0}
```

- **Excluded accounts** are never counted as "not flagged".
- **Unavailable:** without detection results or labels, every endpoint except `/status`
  returns `409 evaluation_not_available` with `details.missing_prerequisites`
  (`detection_results`, `ground_truth_labels`).

Real values below come from the default dataset (seed 42).

## GET /api/evaluation/status

```json
{
  "evaluation_available": true, "readiness": "ready", "simulation_id": "35b0…", "detection_status": "completed",
  "results_batch_id": "78d5…", "shared_run_id": "9397…", "single_bank_run_ids": {"BANK_A": "04d9…", "…": "…"},
  "configuration_version": "phase2-v1-0851c7d8", "analysis_timestamp": "2026-04-01T00:00:00",
  "missing_prerequisites": [], "missing_runs": [], "incompatible_runs": [],
  "ground_truth": {"available": true, "label_rows": 2004, "labelled_accounts": 2000, "inconsistent_accounts": 0,
                   "actual_mules": 100, "planted_rings": 23,
                   "patterns_present": ["AEV", "CAL", "CBL", "DMR", "GAT", "RBF"], "version": "c1dd15b6bd3a2ce0"},
  "default_threshold": 70.0,
  "independent_validation": {"available": false, "simulation_id": null, "rejected": []},
  "message": "Evaluation compares stored predictions with synthetic ground-truth labels.",
  "data_note": "All figures come from a synthetic simulation …"
}
```

`readiness` values:
- `ready`
- `partial`: some single-bank runs are unusable; their accounts are excluded from
  single-bank figures.
- `detection_running`, `detection_failed`, `not_run`, `unavailable`
- `ground_truth_missing`

## GET /api/evaluation/summary

Params: `visibility_mode`, `bank_id`, `threshold`, `simulation_id`.

```json
{
  "scope": {…}, "evaluation_scope": "global", "bank_id": null, "threshold": 70.0, "operational_threshold": 70.0,
  "population": {…},
  "visibility_mode": "shared",
  "flagged_accounts": 19,
  "confusion_matrix": {"true_positives": 19, "true_negatives": 1900, "false_positives": 0, "false_negatives": 81},
  "metrics": {"precision": 1.0, "recall": 0.19, "f1_score": 0.319328, "accuracy": 0.9595,
              "false_positive_rate": 0.0, "false_negative_rate": 0.81, "specificity": 1.0, "balanced_accuracy": 0.595},
  "undefined_metrics": {},
  "ranking": {"roc_auc": 0.931024, "average_precision": 0.706512, "positive_prevalence": 0.05},
  "rings": {"planted_rings": 23, "fully_flagged": 0, "partially_flagged": 10, "missed": 13, "no_eligible_members": 0,
            "rings_with_flagged_member": 10, "ring_memberships": 104, "ring_memberships_flagged": 22,
            "member_coverage": 0.211538, "identified_together": 14, "structurally_matched": 6,
            "detected_suspicious_clusters": 10, "suspicious_clusters_matching_a_ring": 6,
            "suspicious_clusters_not_matching_a_ring": 4, "distinct_ring_members": 100,
            "distinct_ring_members_flagged": 19},
  "data_note": "…", "threshold_note": "The evaluation threshold is independent of the operational alert threshold …"
}
```

`ring_memberships` counts a member once per ring; `distinct_ring_members` counts accounts once.

## GET /api/evaluation/confusion-matrix

Params as `/summary`. Returns `population`, `flagged_accounts`, `confusion_matrix` and:

```json
"matrix": {"labels": ["legitimate", "mule"], "rows": "actual", "columns": "predicted",
           "values": [[1900, 0], [81, 19]]},
"total_matches_population": true
```

## GET /api/evaluation/threshold

The slider endpoint. Params as `/summary`; `threshold` may be a decimal. Same view fields as
`/summary` (without `ranking`), plus `rings`, `evaluated_accounts`, `actual_mules` and
`operational_threshold`. Example at `threshold=48`:

```json
{"threshold": 48.0, "operational_threshold": 70.0, "flagged_accounts": 64,
 "confusion_matrix": {"true_positives": 56, "true_negatives": 1892, "false_positives": 8, "false_negatives": 44},
 "metrics": {"precision": 0.875, "recall": 0.56, "f1_score": 0.682927, "accuracy": 0.974,
             "false_positive_rate": 0.004211, "false_negative_rate": 0.44, "specificity": 0.995789,
             "balanced_accuracy": 0.777895},
 "rings": {"fully_flagged": 8, "partially_flagged": 10, "missed": 5, "rings_with_flagged_member": 18, "…": "…"}, "…": "…"}
```

## GET /api/evaluation/threshold-sweep

Params: `visibility_mode`, `bank_id`, `step` (0.1-50, default 1). Returns every threshold
from 0 to 100 in one response. Load it once and drive the slider locally.

```json
{
  "scope": {…}, "visibility_mode": "shared", "bank_id": null, "step": 1.0, "default_threshold": 70.0,
  "population": {…}, "rings_evaluated": 23,
  "thresholds": [
    {"threshold": 48.0, "flagged_accounts": 64, "true_positives": 56, "false_positives": 8, "false_negatives": 44,
     "true_negatives": 1892, "precision": 0.875, "recall": 0.56, "f1_score": 0.682927, "accuracy": 0.974,
     "false_positive_rate": 0.004211, "false_negative_rate": 0.44, "rings_with_flagged_member": 18,
     "rings_fully_flagged": 8, "rings_missed": 5, "rings_partially_flagged": 10}
  ]
}
```

`thresholds` has 101 entries with the default step. `flagged_accounts` never increases as the
threshold rises.

## GET /api/evaluation/optimal-threshold

Params:

| Parameter | Range | Default | Purpose |
|---|---|---|---|
| `visibility_mode` | `shared`, `single_bank` | `shared` | which view to choose thresholds for |
| `min_precision` | 0-1 | 0.5 | precision floor for the max-recall criterion |
| `min_recall` | 0-1 | 0.5 | recall floor for the max-precision criterion |
| `fp_cost` | 0-1000 | 1 | cost of one false positive |
| `fn_cost` | 0-1000 | 5 | cost of one false negative |
| `step` | 0.1-50 | 1 | threshold grid step |
| `validation_simulation_id` | simulation ID | newest usable | independent simulation to choose on |

```json
{
  "scope": {…}, "visibility_mode": "shared",
  "methodology": "exploratory_in_sample",
  "methodology_note": "No independent validation simulation is available, so thresholds were chosen on the same labelled data they are reported on. These figures are optimistic in-sample results, not unbiased performance estimates.",
  "validation": null, "validation_candidates_rejected": [],
  "test_population": {…},
  "parameters": {"min_precision": 0.5, "min_recall": 0.5, "fp_cost": 1.0, "fn_cost": 5.0, "step": 1.0},
  "default_threshold": 70.0, "default_threshold_metrics": {"threshold": 70.0, "…": "sweep row"},
  "candidates": [{
    "criterion": "highest_f1", "title": "Highest F1 score", "threshold": 48.0,
    "explanation": "Balances precision and recall equally.", "cost": 228.0,
    "selection_metrics": {"threshold": 48.0, "precision": 0.875, "recall": 0.56, "f1_score": 0.682927, "…": "sweep row"},
    "test_metrics": {"threshold": 48.0, "…": "sweep row on the evaluated simulation"},
    "comparison_with_default": {"precision_change_pp": -12.5, "recall_change_pp": 37.0, "f1_score_change_pp": 36.3599,
                                "flagged_change": 45, "false_positive_change": 8, "false_negative_change": -37}
  }],
  "applied": false,
  "limitations": ["Candidates are suggestions; the operational threshold is not changed.", "…"]
}
```

- **Criteria:** `highest_f1`, `max_recall_at_min_precision`, `max_precision_at_min_recall`,
  `lowest_cost`. A criterion no threshold meets has `threshold: null`.
- **`methodology`:**
  - `independent_validation`: thresholds chosen on another simulation (different seed, same
    detection configuration, completed results). `validation` describes it.
  - `exploratory_in_sample`: no such simulation; chosen and reported on the same data.
- **Errors:**
  - `validation_simulation_id` unknown: `404 simulation_not_found`.
  - Unusable (same simulation, same seed, other configuration, no results):
    `409 validation_simulation_incompatible` with reasons.

## GET /api/evaluation/comparison

Params: `bank_id`, `threshold`. Both views on exactly the same accounts.

```json
{
  "scope": {…}, "evaluation_scope": "global", "bank_id": null, "threshold": 70.0, "population": {…},
  "single_bank": {"visibility_mode": "single_bank", "flagged_accounts": 7, "confusion_matrix": {…}, "metrics": {…},
                  "undefined_metrics": {}, "ranking": {"roc_auc": 0.892403, "average_precision": 0.624372, "…": "…"}},
  "shared": {"visibility_mode": "shared", "flagged_accounts": 19, "…": "…"},
  "rings": {"single_bank": {…ring summary…}, "shared": {…}},
  "differences": {
    "additional_mules_detected": 12, "previously_detected_mules_missed": 0, "mules_detected_in_both": 7,
    "mules_missed_in_both": 81, "new_false_positives": 0, "false_positives_removed": 0, "false_positives_in_both": 0,
    "net_true_positive_change": 12, "false_positive_change": 0, "false_negative_change": -12, "flagged_change": 12,
    "precision_change_pp": 0.0, "recall_change_pp": 12.0, "f1_score_change_pp": 18.8487, "accuracy_change_pp": 0.6,
    "false_positive_rate_change_pp": 0.0, "false_negative_rate_change_pp": -12.0, "specificity_change_pp": 0.0,
    "balanced_accuracy_change_pp": 6.0, "rings_with_flagged_member_change": 4, "fully_flagged_rings_change": 0,
    "structurally_matched_rings_change": 5, "additional_rings_detected": 4, "previously_detected_rings_missed": 0,
    "additional_rings_structurally_matched": 6, "previously_matched_rings_lost": 1,
    "roc_auc_change": 0.038621, "average_precision_change": 0.08214
  },
  "interpretation_note": "Differences are shared view minus single-bank baseline on the same accounts; …"
}
```

## GET /api/evaluation/false-positives

Params: `bank_id`, `threshold`, `top_reasons` (1-13, default 5). Legitimate accounts only.
`items` has one row each for `individual` (ordinary users), `merchant`, `payroll`,
`remittance` and `all_legitimate`. Example row at `threshold=30`:

```json
{"account_type": "merchant", "label": "Merchants", "legitimate_accounts": 180,
 "single_bank": {"correctly_unflagged": 153, "incorrectly_flagged": 27, "false_positive_rate": 0.15,
                 "average_risk_score": 14.57, "median_risk_score": 12.77,
                 "top_reason_codes": [{"code": "GAT", "false_positives": 17, "share": 0.62963}, "…"]},
 "shared": {"correctly_unflagged": 146, "incorrectly_flagged": 34, "false_positive_rate": 0.188889,
            "average_risk_score": 16.26, "median_risk_score": 13.95,
            "top_reason_codes": [{"code": "GAT", "false_positives": 19, "share": 0.558824}, "…"]},
 "false_positive_change": 7, "false_positive_rate_change_pp": 3.8889}
```

`share` = false positives with that code / false positives in the group. One account can
have several codes.

## GET /api/evaluation/patterns

Params: `bank_id`, `threshold`. One item per pattern (GAT, DMR, RBF, CAL, AEV, CBL):

```json
{"pattern": "GAT", "pattern_name": "Gather and Transfer", "participating_accounts": 22,
 "accounts_also_in_other_patterns": 3, "available": true,
 "single_bank": {"flagged": 5, "missed": 17, "recall": 0.227273, "average_risk_score": 58.21, "median_risk_score": 62.93,
                 "flagged_with_pattern_reason": 5, "pattern_reason_rate": 1.0,
                 "flagged_with_pattern_as_primary_reason": 5, "pattern_reason_present_any_score": 18},
 "shared": {"flagged": 12, "missed": 10, "recall": 0.545455, "…": "…", "pattern_reason_rate": 0.916667},
 "recall_change_pp": 31.8182, "additional_flagged_in_shared_view": 7}
```

- `recall`: participants flagged, whatever their reason codes.
- `pattern_reason_rate`: share of flagged participants whose reason codes name this pattern.
- A pattern without participants has `available: false` and `null` view blocks.

## GET /api/evaluation/rings

Params: `bank_id` (rings with a member at that bank), `threshold`. Returns `summary` (ring
summary per view), `differences`, `matching_method` (plain-language rules) and one item per
planted ring:

```json
{"planted_ring": "CBL-02", "pattern": "CBL", "member_count": 5, "bank_count": 5,
 "bank_ids": ["BANK_A", "BANK_B", "BANK_C", "BANK_D", "BANK_E"],
 "single_bank": {"eligible_members": 5, "flagged_members": 0, "missed_members": 5, "coverage": 0.0, "status": "MISSED",
                 "max_member_score": 49.12, "min_member_score": 26.66, "largest_group_in_one_cluster": 0,
                 "largest_group_cluster": null, "largest_group_share": 0.0, "identified_together": false,
                 "structurally_matched": false, "matched_cluster": null, "match_jaccard": null},
 "shared": {"eligible_members": 5, "flagged_members": 1, "missed_members": 4, "coverage": 0.2,
            "status": "PARTIALLY_FLAGGED", "max_member_score": 72.41, "min_member_score": 48.04,
            "largest_group_in_one_cluster": 4, "largest_group_cluster": "CL-003", "largest_group_share": 0.8,
            "identified_together": true, "structurally_matched": true, "matched_cluster": "CL-003", "match_jaccard": 0.8}}
```

- `status`: `FULLY_FLAGGED`, `PARTIALLY_FLAGGED`, `MISSED` or `NO_ELIGIBLE_MEMBERS`.
- Single-bank cluster keys look like `BANK_D/CL-009`.
- Member lists are never returned.

## GET /api/evaluation/curves

Params: `bank_id`. Both views on the same accounts:

```json
{
  "scope": {…}, "bank_id": null, "population": {…},
  "positive_prevalence": 0.05, "precision_recall_baseline": 0.05,
  "roc_baseline": "the diagonal (true positive rate = false positive rate)",
  "shared": {"roc_auc": 0.931024, "average_precision": 0.706512, "undefined_metrics": {},
             "roc_curve": [{"threshold": null, "false_positive_rate": 0.0, "true_positive_rate": 0.0},
                           {"threshold": 88.44, "false_positive_rate": 0.0, "true_positive_rate": 0.01}, "…"],
             "precision_recall_curve": ["…", {"threshold": 88.44, "precision": 1.0, "recall": 0.01},
                                        {"threshold": null, "precision": 1.0, "recall": 0.0}]},
  "single_bank": {"roc_auc": 0.892403, "average_precision": 0.624372, "…": "…"}
}
```

- Points are ready for a line chart.
- `threshold: null` marks scikit-learn's +∞ start and the final PR point.
- With one class only, the curves are `[]` and AUC is `null`.

## GET /api/evaluation/banks

Params: `bank_id`, `threshold`. One item per bank, both views on that bank's own accounts:

```json
{"bank_id": "BANK_C", "bank_name": "Bank C", "single_bank_run_id": "0e69…", "eligible_accounts": 514,
 "actual_mules": 17, "legitimate_accounts": 497, "excluded_accounts": 0,
 "single_bank": {"visibility_mode": "single_bank", "flagged_accounts": 1,
                 "confusion_matrix": {"true_positives": 1, "true_negatives": 497, "false_positives": 0, "false_negatives": 16},
                 "metrics": {"precision": 1.0, "recall": 0.058824, "f1_score": 0.111111, "…": "…"}, "undefined_metrics": {}},
 "shared": {"visibility_mode": "shared", "flagged_accounts": 4, "…": "…"},
 "precision_change_pp": 0.0, "recall_change_pp": 17.647, "f1_score_change_pp": 26.9841}
```

## Frontend integration (Evaluation page)

1. Poll `/api/evaluation/status`. Show `message` until `evaluation_available` is true.
   Always show `data_note`.
2. Headline cards and confusion matrix: `/summary` and `/confusion-matrix`.
3. Threshold slider: load `/threshold-sweep` once per view and read the row for the slider
   value. Use `/threshold` only for decimal values off the grid. Never send the slider value
   to detection or comparison endpoints.
4. Single-bank vs shared panel: `/comparison`. Show `_change_pp` values as percentage points,
   with their sign.
5. Charts:
   - `/false-positives`: grouped bars by type and view.
   - `/patterns`: recall per pattern.
   - `/banks`: per-bank table.
   - `/curves`: ROC and PR lines, with the PR baseline drawn at `precision_recall_baseline`.
6. Rings: `/rings`. Label structural matches "verified ring" and plain detected clusters
   "suspicious cluster".
7. Threshold suggestions: `/optimal-threshold`. Show `methodology_note` next to the numbers,
   and never apply a candidate automatically.

---

# Phase 5: human review and audit log

Read [HUMAN_REVIEW.md](HUMAN_REVIEW.md) and [AUDIT_LOG.md](AUDIT_LOG.md) for the rules.
Everything here is simulation only: no endpoint restricts an account, contacts anyone or
changes a score, a detection result or a synthetic label.

## Conventions

- Review and audit timestamps (`created_at`, `updated_at`, `reviewed_at`) are **UTC** with a
  `Z` suffix, for example `2026-12-19T16:24:21.302420Z`. Simulation data keeps its own
  naive timestamps.
- The analyst is set by the server (`ANALYST-001`, "Analyst 01", "Fraud Investigator").
  `simulated_identity: true` marks it as a simulated identity, not a login. Request bodies
  reject unknown fields, so `analyst_id`, `risk_score` or `status` in a body get 422.
- State-changing requests carry `expected_version` (the case `version` you loaded) and may
  carry an `Idempotency-Key` header (8-80 characters). Generate one key per user action and
  reuse it only for retries of that action.
- Lists and summaries default to the active simulation and its current detection batch.
  `simulation_id` reads another simulation; `run_scope=all` includes every batch.
- Case responses list `available_actions` (`start`, `dismiss`, `escalate`, `reopen`,
  `change_priority`, `add_note`). Show only those buttons.

New error codes:

| Status | Codes |
|---|---|
| 404 | `case_not_found`, `note_not_found`, `audit_event_not_found`, `account_not_found`, `simulation_not_found` |
| 409 | `invalid_transition`, `stale_version`, `idempotency_key_reused`, `simulation_inactive`, `priority_unchanged`, `concurrent_update`, `conflict` |
| 422 | `validation_error`, `invalid_date_range`, `bank_id_required` |
| 503 | `no_active_simulation` |

Examples (real responses):

```json
{"error": {"code": "stale_version",
  "message": "Case CASE-000008 changed since it was loaded (version 3, expected 2). Reload the case and try again.",
  "details": {"current_version": 3, "expected_version": 2, "current_status": "ESCALATED"}}}
```

```json
{"error": {"code": "invalid_transition",
  "message": "Cannot move case CASE-000008 from ESCALATED to UNDER_REVIEW.",
  "details": {"current_status": "ESCALATED", "requested_status": "UNDER_REVIEW", "allowed_statuses": ["REOPENED"]}}}
```

```json
{"error": {"code": "validation_error", "message": "Request validation failed",
  "details": [{"loc": ["body"], "msg": "Value error, notes are required when the dismissal reason is OTHER", "type": "value_error"}]}}
```

## GET /api/reviews/reasons

Dismissal, escalation and reopening reasons with labels and `notes_required`, priorities,
statuses, the transition table, `note_max_length` (2000),
`meaningful_notes_min_length` (10) and the current `analyst`.

## GET /api/reviews/summary

Query: `simulation_id`, `run_scope` (`current` default, `all`), `bank_id`, `visibility_mode`.

```json
{"simulation_id": "089d65b4126c40bfa00e21fd1ae35970", "run_scope": "current",
 "batch_id": "f93069a29394480997fdd3ec14079bac", "bank_id": null, "visibility_mode": null,
 "total_cases": 26, "unique_accounts": 19, "pending": 25, "under_review": 0, "dismissed": 0,
 "escalated": 1, "reopened": 0, "critical_escalations": 0, "high_priority_escalations": 1,
 "reviewed_cases": 1, "completion_percentage": 3.85,
 "by_visibility_mode": {"shared": 19, "single_bank": 7},
 "by_priority": {"LOW": 0, "MEDIUM": 0, "HIGH": 1, "CRITICAL": 0}, "note": "..."}
```

`reviewed_cases` = dismissed + escalated. `completion_percentage` is null with no cases.

## GET /api/reviews/cases

Query: the summary filters plus `detection_run_id`, `account_id`, `status`, `risk_level`,
`priority`, `analyst_id` (assigned analyst), `created_from`, `created_to`, `sort`
(`risk_desc` default, `risk_asc`, `created_desc`, `created_asc`, `updated_desc`,
`case_id`), `page`, `page_size` (≤200).

Returns `{items, total, page, page_size, pages, simulation_id, run_scope, batch_id}`. An item:

```json
{"case_id": "CASE-000008", "simulation_id": "089d65b4...", "batch_id": "f93069a2...",
 "detection_run_id": "8f63b242...", "configuration_version": "phase2-v1-0851c7d8",
 "account_id": "AC2753539178", "bank_id": "BANK_B", "account_type": "individual",
 "visibility_mode": "shared", "scope_bank_id": null, "status": "ESCALATED", "priority": "HIGH",
 "initial_risk_score": 88.44, "risk_level": "critical", "behaviour_score": 76.88, "graph_score": 100.0,
 "primary_reason": "PASS_THROUGH", "reason_codes": ["PASS_THROUGH", "GAT", "CAL", "CBL", "..."],
 "cluster_id": "CL-008",
 "assigned_analyst": {"analyst_id": "ANALYST-001", "display_name": "Analyst 01", "role": "Fraud Investigator", "simulated_identity": true},
 "latest_decision": {"decision_id": "DEC-612EB4E31252439E8EEA", "decision_type": "ESCALATE",
   "reason_code": "SUSPICIOUS_NETWORK", "reason_label": "Suspicious network connections",
   "updated_status": "ESCALATED", "created_at": "2026-12-19T16:24:21.302420Z"},
 "previous_case_id": null, "created_at": "2026-12-19T16:19:08.649051Z",
 "updated_at": "2026-12-19T16:24:21.302420Z", "reviewed_at": "2026-12-19T16:24:21.302420Z",
 "version": 3, "is_current_run": true, "simulation_active": true,
 "available_actions": ["reopen", "change_priority", "add_note"]}
```

`initial_risk_score` and the other scores are the detection snapshot taken when the case
was opened. They never change.

## GET /api/reviews/cases/{case_id}

The case item above plus:

- `account`: `account_id`, `bank_id`, `bank_name`, `account_type`, `pseudonymous_id`,
  `available` (false once the simulation was pruned)
- `evidence`: scores, `flag_threshold`, `cluster_id`, `primary_reason`, `reason_codes`,
  `reasons` (code, title, severity, source, contribution, is_primary, description),
  `evidence_complete`
- `decisions`: every decision, oldest first
- `notes`: every note, oldest first
- `history`: the case's audit events, oldest first
- `simulation_note`: plain-language reminder, including read-only state

Never changes the case.

## GET /api/reviews/accounts/{account_id}

Query: `simulation_id`, `visibility_mode` (`shared` default), `bank_id` (required for
`single_bank`), `detection_run_id`. Returns `{account_id, simulation_id, visibility_mode,
scope_bank_id, detection_run_id, flagged, case, message, history}`. `case` is null when the
account is below the threshold in that run (`flagged: false`). `history` lists every case of
the account in the simulation, newest first. Never opens a case.

## POST /api/reviews/cases/{case_id}/start | dismiss | escalate | reopen | priority

| Action | Body |
|---|---|
| `start` | `{"expected_version": 1}` |
| `dismiss` | `{"expected_version": 1, "reason": "LEGITIMATE_MERCHANT", "notes": "optional unless OTHER"}` |
| `escalate` | `{"expected_version": 2, "reason": "SUSPICIOUS_NETWORK", "priority": "HIGH", "notes": "at least 10 characters"}` |
| `reopen` | `{"expected_version": 3, "reason": "NEW_EVIDENCE", "notes": "at least 10 characters"}` |
| `priority` | `{"expected_version": 3, "priority": "CRITICAL", "notes": "at least 10 characters"}` |

Response 200:

```json
{"case": {"case_id": "CASE-000008", "status": "ESCALATED", "priority": "HIGH", "version": 3, "...": "..."},
 "decision": {"decision_id": "DEC-612EB4E31252439E8EEA", "case_id": "CASE-000008",
   "decision_type": "ESCALATE", "reason_code": "SUSPICIOUS_NETWORK",
   "reason_label": "Suspicious network connections", "priority": "HIGH",
   "notes": "Additional network relationships were identified through the shared view.",
   "previous_status": "UNDER_REVIEW", "updated_status": "ESCALATED", "case_version": 3,
   "analyst": {"analyst_id": "ANALYST-001", "...": "..."},
   "risk_score_snapshot": 88.44, "behavioural_score_snapshot": 76.88, "graph_score_snapshot": 100.0,
   "created_at": "2026-12-19T16:24:21.302420Z"},
 "audit_event_id": "EVT-96AE502B4B0F4C57836D", "replayed": false}
```

A retry with the same `Idempotency-Key` and body returns the same body with
`replayed: true`.

## POST /api/reviews/cases/{case_id}/notes

Body: `{"content": "plain text, 1-2000 characters", "referenced_note_id": "optional NOTE-..."}`.
Response 201:

```json
{"note": {"note_id": "NOTE-1ED8EDDDEBBD404C9C52", "case_id": "CASE-000008",
  "analyst": {"analyst_id": "ANALYST-001", "display_name": "Analyst 01", "role": "Fraud Investigator", "simulated_identity": true},
  "content": "Counterparties overlap with a second cluster.", "referenced_note_id": null,
  "created_at": "2026-12-19T16:24:21.322202Z"},
 "audit_event_id": "EVT-B97EDE07D35F42AF9C05", "replayed": false}
```

Notes are allowed in any status while the simulation is active. They do not change the
case version. `GET /api/reviews/cases/{case_id}/notes` lists them oldest first.

## GET /api/audit

Query: `simulation_id`, `all_simulations`, `detection_run_id`, `account_id`, `case_id`,
`bank_id`, `analyst_id`, `event_type`, `previous_status`, `updated_status`, `priority`,
`visibility_mode`, `start`, `end`, `order` (`newest` default, `oldest`), `page`,
`page_size` (≤500). Returns `{items, total, page, page_size, pages, simulation_id}`. An event:

```json
{"event_id": "EVT-96AE502B4B0F4C57836D", "sequence": 29, "action_type": "CASE_ESCALATED",
 "case_id": "CASE-000008", "simulation_id": "089d65b4...", "batch_id": "f93069a2...",
 "detection_run_id": "8f63b242...", "account_id": "AC2753539178", "bank_id": "BANK_B",
 "visibility_mode": "shared", "analyst_id": "ANALYST-001", "analyst_name": "Analyst 01",
 "analyst_role": "Fraud Investigator", "previous_status": "UNDER_REVIEW", "updated_status": "ESCALATED",
 "priority": "HIGH", "reason_code": "SUSPICIOUS_NETWORK", "notes": "Additional network relationships ...",
 "note_id": null, "decision_id": "DEC-612EB4E31252439E8EEA", "risk_score": 88.44,
 "behaviour_score": 76.88, "graph_score": 100.0, "risk_level": "critical",
 "reason_codes": ["PASS_THROUGH", "GAT", "..."], "cluster_id": "CL-008",
 "metadata": {"reason_label": "Suspicious network connections", "previous_priority": null, "case_version": 3, "...": "..."},
 "created_at": "2026-12-19T16:24:21.302420Z"}
```

## GET /api/audit/summary

Same filters. Returns `total_events`, `events_by_type`, `total_review_decisions`,
`total_dismissals`, `total_escalations`, `total_reopenings`, `total_notes`,
`total_exports` (event counts), `cases_with_events`, `cases_ever_dismissed`,
`cases_ever_escalated`, `cases_ever_reopened` (distinct cases), `analysts_involved`,
`first_event_at`, `last_event_at`, `recent_activity` (10 newest events) and `note`.

## GET /api/audit/export

Same filters plus `dataset` (`events` default, `decisions`). Returns `text/csv` (UTF-8 with
BOM) as an attachment:

```
content-disposition: attachment; filename="FIN06_Case_CASE-000008_History_2026-12-19.csv"
x-export-rows: 4
```

```
Event ID,Timestamp (UTC),Action,Case ID,Simulation ID,Detection Run ID,Account ID,Bank,Visibility Mode,Analyst ID,Analyst,Previous Status,Updated Status,Priority,Risk Score,Behaviour Score,Graph Score,Risk Level,Decision Reason,Reason Codes,Cluster ID,Notes,Note ID,Decision ID
EVT-82C7851F1BAE419E8B4D,2026-12-19T16:19:08.649051Z,CASE_CREATED,CASE-000008,089d65b4...,8f63b242...,AC2753539178,BANK_B,shared,SYSTEM,FIN06 detection pipeline,,PENDING,,88.44,76.88,100.0,critical,,PASS_THROUGH;GAT;CAL;...,CL-008,,,
```

Without `case_id` the file is `FIN06_Audit_Log_<date>.csv`; with `dataset=decisions` it is
`FIN06_Review_Decisions_<date>.csv`. Each export writes a `REPORT_EXPORTED` event. Read the
file name from `Content-Disposition` (exposed through CORS).

## GET /api/audit/cases/{case_id}, /api/audit/accounts/{account_id}, /api/audit/{event_id}

One case's events (oldest first; 404 `case_not_found`), one account's events in a
simulation (`simulation_id` optional), and one event (404 `audit_event_not_found`).

There are no PUT, PATCH or DELETE routes under `/api/reviews` or `/api/audit`.

## Changes to existing endpoints

All additive; no existing field changed.

| Endpoint | New field |
|---|---|
| `GET /api/detection/accounts/{id}` | `review`: `{case_id, status, priority, assigned_analyst_id, latest_decision, reviewed_at, version, available_actions}` or null |
| `GET /api/detection/heatmap` | each item: `review_status`, `case_id` (null when the account has no case in that view) |
| `GET /api/overview` | `review`: `{batch_id, total_cases, pending, under_review, dismissed, escalated, reopened, critical_escalations, completion_percentage}` or null before detection |

`review` in the account detail is for the run being viewed: pass the same
`visibility_mode` and `bank_id` as the detection request.

## Frontend integration (review and audit pages)

1. Review queue: `GET /api/reviews/cases?status=PENDING` (default sort is highest risk
   first). Show `simulation_note` style text that decisions are simulation only.
2. Case page: `GET /api/reviews/cases/{id}`. Render buttons from `available_actions`;
   load reason lists from `/api/reviews/reasons`.
3. On submit, send `expected_version` from the loaded case and a fresh `Idempotency-Key`
   per click (reuse it for automatic retries). On 409 `stale_version` or
   `invalid_transition`, reload the case and tell the analyst it changed.
4. Disable the submit button while a request is in flight.
5. Render notes and audit notes as text, never as HTML.
6. Investigation page: show `review.status` next to the risk badge without changing its
   colour. Heatmap: optional status marker from `review_status`.
7. Audit page: `GET /api/audit` with filters, `GET /api/audit/summary` for counts. Label
   event counts and case counts separately.
8. Export: fetch `/api/audit/export` with the current filters, save the blob with the name
   from `Content-Disposition`.
9. After a regeneration, refetch: default queries switch to the new simulation; old cases
   come back as read-only with `available_actions: []`.
