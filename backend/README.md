# SENTRY Cross-Bank Mule Network Detection: backend (Phase 5)

> **SIMULATION.** Every bank, account, transaction, device and location here is synthetic.
> No real banking data, credentials, personal information, OTPs or PINs are generated or used.

HACKDAY 2.0 prototype. This folder holds Phases 1 to 5.

Phase 1, backend foundation:
- synthetic data generator
- SQLite database
- Overview dashboard APIs

Phase 2, dual-engine detection:
- behaviour engine: account features, behavioural fingerprint, Isolation Forest
- graph engine: transaction graph, Louvain communities, pattern detection
- combined 0-100 risk score with explainable reason codes
- detection per visibility scope: shared view plus each bank on its own
- background runs, stored results and detection APIs

Phase 3, cross-bank comparison (read-only, from stored detection results):
- each account's own-bank result vs its shared-view result, with explanations
- side-by-side single-bank and shared network graphs for one account
- cluster comparison by account membership (Jaccard)
- bank-by-bank statistics and demo highlights

Phase 4, performance evaluation (the only reader of the synthetic ground truth):
- confusion matrix, precision, recall, F1 and more, from stored scores
- threshold slider support: any threshold, or a full 0-100 sweep in one response
- single-bank baseline vs shared view on the same accounts
- false positives by account type, recall per pattern, planted-ring detection
- ROC and precision-recall curves; candidate thresholds with independent validation

Phase 5, human review and audit log (simulation only):
- a review case opens automatically for each flagged account in each detection view
- analysts start, dismiss, escalate and reopen cases with structured reasons and notes
- every step is written to an append-only audit log in the same transaction
- version checks and idempotency keys make retries and concurrent edits safe
- audit history and review decisions export to Excel-safe CSV
- review state is added to the investigation, heatmap and Overview responses
- review decisions never change scores, detection results, labels or evaluation

The analyst identity is simulated (no login). No action restricts an account, contacts a
bank or reports anything outside the app. The frontend is a separate project; the AI
assistant is not part of this backend.

More detail:
- [docs/DETECTION_ENGINE.md](../docs/DETECTION_ENGINE.md): how detection works, for presenting it
- [docs/CROSS_BANK_COMPARISON.md](../docs/CROSS_BANK_COMPARISON.md): how the comparison works and what it found
- [docs/EVALUATION.md](../docs/EVALUATION.md): how performance is measured and the results on synthetic data
- [docs/HUMAN_REVIEW.md](../docs/HUMAN_REVIEW.md): review cases, statuses, decisions and safe retries
- [docs/AUDIT_LOG.md](../docs/AUDIT_LOG.md): audit events, append-only protection and its limits, CSV export
- [docs/API_REFERENCE.md](../docs/API_REFERENCE.md): endpoints and response shapes for the frontend

## Quick start (Windows PowerShell)

Run these from the `backend` folder.

```powershell
python -m venv .venv
```

```powershell
.\.venv\Scripts\Activate.ps1
```

```powershell
pip install -r requirements.txt
```

```powershell
Copy-Item .env.example .env
```

Edit `.env` and set `FIN06_PSEUDONYM_SECRET` to a long random string.

Start the backend:

```powershell
uvicorn app.main:app --reload
```

The first start creates `data/fin06.db` and generates the default dataset. On the test
machine this took about 4 seconds. Later starts reuse the existing data.

Detection then starts in the background. On the test machine a full run (6 scopes) took
about 12 to 15 seconds. Until it finishes, detection endpoints return `409
detection_not_available`; poll `GET /api/detection/status`. Every new simulation starts a
new run automatically. Start one by hand:

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/detection/run
```

Open Swagger documentation:

```powershell
Start-Process http://127.0.0.1:8000/docs
```

Generate a custom dataset (while the server runs):

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/simulation/generate -ContentType "application/json" -Body '{"seed": 7, "bank_count": 4, "account_count": 1000, "transaction_count": 15000, "mule_percentage": 5, "simulation_days": 60, "enabled_patterns": ["GAT","DMR","RBF","CAL","AEV","CBL"]}'
```

Allowed values (the API returns `422` outside them):

| Field | Range |
| --- | --- |
| `bank_count` | 2 to 20 |
| `account_count` | 20 to 50,000 |
| `transaction_count` | 100 to 500,000, and at least one per legitimate account |
| `mule_percentage` | 0 to 50 |
| `simulation_days` | 30 to 730 (mule patterns need about 16 days, and detection compares the last 7 days with the 60 before) |

The selected patterns also need enough mule accounts: GAT 4, DMR 3, RBF 5, CAL 3, AEV 2 and
CBL 3, so 20 for all six. For example, 100 accounts need a mule percentage of at least 20.
Large datasets take longer to generate and detect.

Run the automated tests (they use their own temporary database):

```powershell
python -m pytest
```

Benchmark default generation, then detection:

```powershell
python -m scripts.benchmark_generation
```

```powershell
python -m scripts.benchmark_detection
```

```powershell
python -m scripts.benchmark_comparison
```

```powershell
python -m scripts.benchmark_evaluation
```

If `Activate.ps1` is blocked by the execution policy, call the venv Python directly instead,
for example `.\.venv\Scripts\python -m uvicorn app.main:app --reload`.

## Architecture

```
backend/
├── app/
│   ├── main.py                  FastAPI app, CORS, startup initialisation, /api/health
│   ├── core/
│   │   ├── config.py            settings from env vars (prefix FIN06_) or .env
│   │   ├── errors.py            AppError and the {"error": {...}} response format
│   │   ├── identity.py          simulated analyst identity (Phase 5; not authentication)
│   │   └── security.py          HMAC-SHA256 pseudonymisation
│   ├── database/
│   │   ├── connection.py        engine, sessions, SQLite pragmas
│   │   └── models.py            SQLAlchemy models
│   ├── schemas/                 Pydantic v2 request/response models
│   ├── generator/               pure in-memory dataset generator (no DB access)
│   │   ├── account_generator.py      banks and accounts
│   │   ├── transaction_generator.py  planned transactions, balance ledger, exact count
│   │   ├── legitimate_patterns.py    normal behaviour and hard negatives
│   │   ├── mule_patterns.py          the six planted scenarios
│   │   └── simulation.py             orchestrates one full dataset
│   ├── services/                business logic, used by routes
│   │   ├── simulation_service.py     generate, persist, activate atomically, prune
│   │   ├── data_access.py            visibility modes (all / single_bank / shared)
│   │   ├── overview_service.py       Overview, activity and bank statistics
│   │   ├── detection_service.py      background runs, scopes, storage, recovery
│   │   ├── detection_result_service.py  read stored results for the detection APIs
│   │   ├── comparison_context.py     compatible runs, own-bank baseline, comparison table
│   │   ├── comparison_service.py     account, summary, bank and highlight comparison
│   │   ├── network_comparison.py     side-by-side neighbourhoods, 2-hop reach
│   │   ├── cluster_comparison.py     community matching by membership (Jaccard)
│   │   ├── comparison_explanations.py  evidence-based explanation templates
│   │   ├── comparison_cache.py       in-process LRU cache (comparison and evaluation)
│   │   ├── evaluation_service.py     predictions vs labels: every evaluation endpoint
│   │   ├── review_service.py         review cases: opening, transitions, notes, queries
│   │   ├── audit_service.py          append-only audit events, filters, summary
│   │   ├── export_service.py         CSV export with formula-injection protection
│   │   ├── account_service.py
│   │   └── transaction_service.py
│   ├── evaluation/              evaluation maths; ground_truth.py is the only label reader
│   │   ├── ground_truth.py           load and aggregate labels, planted rings
│   │   ├── confusion_matrix.py       counts at one threshold or many (sorted scores)
│   │   ├── metrics.py                formulas with explicit undefined values
│   │   ├── threshold_analysis.py     sweep, candidate thresholds, ROC / PR curves
│   │   ├── pattern_evaluation.py     recall and reason codes per planted pattern
│   │   ├── ring_evaluation.py        ring coverage, one-to-one cluster matching
│   │   └── comparison_evaluation.py  single-bank vs shared differences
│   ├── routes/                  thin HTTP layer
│   └── engines/                 detection engines (no DB access, no labels)
│       ├── detection_config.py       weights, windows, thresholds, pattern parameters
│       ├── feature_extractor.py      features and behavioural fingerprints
│       ├── behaviour_engine.py       Isolation Forest + behaviour indicators
│       ├── graph_engine.py           graph, Louvain, GAT/RBF/CAL/CBL
│       ├── risk_scorer.py            combined score, risk bands, clusters
│       └── reason_codes.py           explainable reasons
├── scripts/benchmark_generation.py, benchmark_detection.py, benchmark_comparison.py,
│   benchmark_evaluation.py
├── tests/
└── data/                        SQLite database (git-ignored)
```

Routes stay thin. Services hold the logic. The generator is a pure function of
`(config, reference date, secret)`, so it is deterministic and easy to test.

Phases 3 and 4 add no tables: comparisons and evaluations are computed from the Phase 2
detection tables (and, for evaluation, the ground truth table) and cached in memory.
Phase 5 adds the review and audit tables below. It never reads the ground truth table.

**Ready for later phases**
- `services/data_access.build_detection_scope(...)` builds the engine input for one scope.
  The same engines run on a single bank's view and on the shared view, which is the whole
  cross-bank comparison.
- The `ground_truth` table is written only by the simulation service and read only by
  `app/evaluation/ground_truth.py`.

## Database schema

Every table carries `simulation_id`, so several datasets can coexist. Exactly one is active,
enforced by a partial unique index. All amounts are integer **paise** (INR).

| Table | Key | Columns |
|---|---|---|
| `simulations` | `simulation_id` | seed, bank_count, account_count, transaction_count, mule_percentage, simulation_days, configuration (JSON), created_at, is_active |
| `banks` | (`simulation_id`, `bank_id`) | bank_name |
| `accounts` | (`simulation_id`, `account_id`) | bank_id (FK banks), account_type, account_created_at, opening_balance, current_balance, pseudonymous_id (unique per simulation) |
| `transactions` | (`simulation_id`, `transaction_id`) | sender_account_id, receiver_account_id (FKs accounts), sender_bank_id, receiver_bank_id, is_cross_bank, amount, timestamp, transaction_channel, synthetic_device_id, synthetic_location |
| `ground_truth` | `id` | simulation_id, account_id (FK accounts), is_mule, pattern_type, ring_id; unique (simulation_id, account_id, pattern_type, ring_id) |

Constraints:
- `amount > 0`
- no self-transfers
- non-negative balances
- `account_type` limited to individual / merchant / payroll / remittance

Indexes cover time, sender, receiver and bank lookups. `sender_bank_id`, `receiver_bank_id`
and `is_cross_bank` are denormalised onto transactions, so bank and cross-bank filters need no joins.

`ground_truth` has one row per participation: an account in two rings, or two patterns,
has two rows. Every legitimate account has a single row with `is_mule = false`.

### Detection tables (Phase 2)

| Table | Key | Holds |
|---|---|---|
| `detection_batches` | `batch_id` | one detection request for a simulation: status, timings, configuration version, analysis time, `is_current` (one per simulation, partial unique index), error |
| `detection_runs` | `run_id` | one scope inside a batch (`shared` or `bank:BANK_X`): status, timings, counts, model info, data quality; unique (batch_id, scope_key) |
| `account_risk_scores` | (`run_id`, `account_id`) | behaviour, graph, anomaly and combined scores, risk level, cluster, primary reason, component scores and features (JSON) |
| `account_reasons` | `id` | reason code, title, source engine, severity, strength, contribution, description, evidence (JSON); unique per account and code |
| `behavioural_fingerprints` | (`run_id`, `account_id`) | historical and recent windows, changes, peak activity window |
| `detected_clusters` | (`run_id`, `cluster_id`) | community size, suspicious member count, banks, internal volume, cluster risk, evidence |
| `cluster_members` | (`run_id`, `cluster_id`, `account_id`) | suspicious members of each stored cluster |

A new batch becomes current only after all its scopes complete, in one transaction that
also retires the previous one. A failed batch never replaces good results. Older batches
beyond `FIN06_KEEP_DETECTION_BATCHES` are deleted, and so is all detection data of pruned
simulations.

### Review and audit tables (Phase 5)

| Table | Key | Holds |
|---|---|---|
| `analysts` | `analyst_id` | the configured analyst and the `SYSTEM` actor |
| `review_cases` | `case_id` (`CASE-000001`...) | one per (detection run, flagged account): status, priority, version, assigned analyst, and a snapshot of scores, risk level, cluster, reasons, threshold, run and configuration version |
| `review_decisions` | `decision_id` | every start, dismiss, escalate, reopen and priority change: reason, notes, statuses, score snapshot, idempotency key |
| `investigation_notes` | `note_id` | append-only notes, optional `referenced_note_id` for corrections |
| `audit_events` | `event_id` (plus `sequence`) | one row per action with full context and a UTC timestamp |

- The tables are created on startup if missing. Existing tables and data are untouched:
  no table is dropped or recreated, and no migration rewrites old rows.
- Review tables have no foreign keys to simulations, accounts or detection runs, so pruning
  old simulations and detection batches never deletes review history.
- On SQLite, triggers reject `UPDATE` and `DELETE` on `audit_events`, `review_decisions` and
  `investigation_notes`, and `DELETE` on `review_cases`. This guards against mistakes; it
  is not tamper-proof (see [docs/AUDIT_LOG.md](../docs/AUDIT_LOG.md)).
- Column types are portable (strings, floats, JSON, timestamps). On PostgreSQL the same
  models work, but the SQLite triggers are not installed; use database roles or equivalent
  triggers there.

## Synthetic data generation

Defaults:

| Setting | Default |
|---|---|
| seed | 42 |
| banks | 5 (Bank A to E) |
| accounts | 2,000 |
| transactions | 30,000 |
| period | 90 days from the fixed reference date 2026-01-01 |
| mule share | 5% |
| currency | INR |

Default account mix:
- 1,600 individual
- 180 merchant
- 40 payroll
- 80 remittance
- 100 planted mules

Other sizes keep the same proportions (largest-remainder rounding). Bank count can be 2 to 20.

**Determinism.** Generation uses a single `numpy.random.default_rng(seed)` plus a Faker
instance seeded with the same seed (used only for fictional location names). It never
reads the system clock. The same seed and configuration reproduce identical accounts,
transactions, timestamps and patterns; a different seed gives a different dataset.

**How it works.**
1. Planned transactions are built. An amount can be fixed or a share of the sender's
   balance at that moment (for "forward most of what arrived").
2. A chronological ledger executes them. Amounts are capped at the available balance, so
   balances never go negative.
3. About 25% extra legitimate transactions are planned. Pattern transactions come first,
   then structural legitimate ones (salaries, bills and so on), then everyday filler.
4. Legitimate transactions are trimmed or topped up until exactly `transaction_count`
   survive the ledger.
5. If the configuration cannot work, the API returns `422 invalid_configuration` with the
   reason. Examples: too few mule accounts for the enabled patterns, or fewer transactions
   than legitimate accounts.

**Legitimate behaviour**
- Individuals:
  - salaries (65%) or other monthly income
  - recurring bills
  - everyday card/UPI spending
  - person-to-person transfers
  - occasional large payments
- Merchants: many payers, weekly settlement of most of the balance, supplier payments.
- Payroll: bulk salary runs on a fixed payday.
- Remittance: periodic transfers with familiar people, mostly across banks.

**Hard negatives** (legitimate, but they look suspicious):
- payroll bulk fan-out
- merchant gather-and-settle
- cross-bank remittance relays
- friends passing money in a cycle
- one-day shopping bursts
- legitimately dormant accounts that reactivate

**Planted mule scenarios.** Each creates real transactions:

| Code | Scenario | What appears in the data |
|---|---|---|
| GAT | Gather and Transfer | many victims pay several mules within ~36 h; each forwards 85-95% to a collector within hours; collector cashes out; repeated in two cycles |
| DMR | Dormant Account Reactivation | account opened 1-5 years earlier, no activity until mid-period, then inflows from victims, rapid pass-through to ring accounts, new device and location |
| RBF | Rapid Burst Fan-out | 1-2 large inflows, then the balance is split to many accounts minutes apart (some bystanders included) |
| CAL | Circular Asset Layering | funds loop 2-3 times around a 3-5 account cycle at different banks, each hop skimming 2-8%; sometimes a GAT collector joins the cycle (two patterns, one account) |
| AEV | Abnormal Event Velocity | 20-40 transfers in 6 hours among ring accounts, victims and merchants, all from one device across 3 locations |
| CBL | Cross-Bank Layering | victims fund the first account; funds hop along a chain where each hop is a different bank; two waves |

Mules have the ordinary visible type `individual`. They also carry normal background
activity, so legitimate and suspicious behaviour overlap.

## Data leakage rules

- Public responses never include `is_mule`, pattern or ring labels for an account. A test
  scans every endpoint and the OpenAPI schema for them.
- Only the evaluation module (`app/evaluation/ground_truth.py`) reads `ground_truth`. It
  returns aggregate figures only, never a list of which accounts are mules, and there is no
  ground-truth API. A test parses the whole `app/` package to enforce this.
- Account IDs are random (`AC` + 10 digits), assigned after shuffling, so neither the ID
  nor the numbering reveals a mule.
- Transaction IDs are sequential in time (`TX00000001`), so they carry no label either.
- The detection engines (`app/engines/`) never read `ground_truth`, `is_mule`, patterns,
  ring IDs, the mule percentage or the generator seed. A test parses the engine code and
  fails if any of these names appear.
- Engines see pseudonymous IDs only, never raw account IDs. Tests check that renaming every
  account leaves scores unchanged and that flipping every label in the database leaves
  scores unchanged.
- Features use only transactions before the analysis time. A test adds later
  transactions and checks features do not change.
- Overview `flagged_accounts`, `suspicious_clusters`, `risk_distribution` and
  `average_risk_score` come from stored detection results (shared view). Precision,
  recall, F1, false positive and negative counts and ring figures come from the evaluation
  module (aggregates only) and are `null` while evaluation is unavailable.

## Visibility modes

`GET /api/transactions?visibility_mode=...`

| Mode | Sees | IDs |
|---|---|---|
| `all` (default) | every transaction (simulation operator view) | raw account IDs |
| `single_bank` + `bank_id` | only transactions where a sender or receiver account belongs to that bank, including cross-bank in and out; never transactions between two other banks | raw account IDs |
| `shared` | all banks' transactions pooled | `PSN-…` HMAC-SHA256 pseudonyms |

Pseudonyms come from `hmac` + `hashlib` with the secret `FIN06_PSEUDONYM_SECRET`. They are
consistent across banks, so the same account links up in the shared view.
**This is pseudonymisation, not anonymisation.** Anyone with the secret, or with enough
side information, can re-identify accounts.

## API endpoints

All amounts are integer paise. Errors use one shape:

```json
{"error": {"code": "validation_error", "message": "...", "details": [...]}}
```

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | app and database status, active simulation ID |
| POST | `/api/simulation/generate` | generate, persist, then activate a dataset (body optional; returns metadata + `generation_duration_seconds`) |
| GET | `/api/simulation/current` | active simulation configuration |
| GET | `/api/overview` | Overview KPIs |
| GET | `/api/overview/activity` | per-day count, volume, cross-bank count (zero-filled) |
| GET | `/api/banks` | per bank: accounts, in/out counts and volumes, cross-bank counts |
| GET | `/api/accounts` | `bank_id`, `account_type`, `search`, `page`, `page_size` (≤200) |
| GET | `/api/accounts/{account_id}` | account plus observable statistics |
| GET | `/api/transactions` | `visibility_mode`, `bank_id`, `account_id`, `date_from`, `date_to` (inclusive dates), `amount_min`, `amount_max`, `cross_bank_only`, `sort` (asc/desc), `page`, `page_size` (≤500) |
| POST | `/api/detection/run` | queue detection for the active simulation (202; 200 if one is already queued or running) |
| GET | `/api/detection/status` | latest run status, per-scope progress, available modes |
| GET | `/api/detection/summary` | scored, flagged, risk distribution, clusters, average score |
| GET | `/api/detection/accounts` | scored accounts with filters, sort and pagination |
| GET | `/api/detection/accounts/{id}` | scores, reasons, features, cluster |
| GET | `/api/detection/accounts/{id}/fingerprint` | historical vs recent behaviour |
| GET | `/api/detection/accounts/{id}/network` | bounded 1-2 hop network |
| GET | `/api/detection/heatmap` | bank x risk-level matrix plus per-account items |
| GET | `/api/detection/clusters` | detected suspicious clusters |
| GET | `/api/detection/clusters/{id}` | cluster members and internal edges |
| GET | `/api/detection/alerts` | accounts at or above the threshold |
| GET | `/api/comparison/status` | compatible runs, missing or incompatible runs, readiness |
| GET | `/api/comparison/summary` | global (or `?bank_id=` selected-bank) comparison statistics |
| GET | `/api/comparison/accounts` | per-account comparison with filters, sort and pagination |
| GET | `/api/comparison/accounts/{id}` | both views, reasons, components, explanation |
| GET | `/api/comparison/accounts/{id}/network` | single-bank and shared graphs with differences (depth 1-3) |
| GET | `/api/comparison/newly-flagged` | accounts flagged only in the shared view |
| GET | `/api/comparison/clusters` | shared vs single-bank suspicious clusters |
| GET | `/api/comparison/clusters/{id}` | one shared cluster with members, groups and transfers |
| GET | `/api/comparison/banks` | per-bank comparison statistics |
| GET | `/api/comparison/highlights` | real demo examples picked by score changes |
| GET | `/api/evaluation/status` | readiness, evaluated runs, label summary, validation availability |
| GET | `/api/evaluation/summary` | confusion matrix, metrics, ROC-AUC, rings for one view |
| GET | `/api/evaluation/confusion-matrix` | TP/TN/FP/FN and a 2x2 grid |
| GET | `/api/evaluation/threshold` | metrics recalculated at one threshold (slider) |
| GET | `/api/evaluation/threshold-sweep` | metrics for every threshold 0-100 in one response |
| GET | `/api/evaluation/optimal-threshold` | candidate thresholds (validated or exploratory), never applied |
| GET | `/api/evaluation/comparison` | single-bank vs shared on the same accounts, with differences |
| GET | `/api/evaluation/false-positives` | legitimate accounts flagged, by account type |
| GET | `/api/evaluation/patterns` | recall and pattern identification per planted pattern |
| GET | `/api/evaluation/rings` | planted-ring coverage and structural matching |
| GET | `/api/evaluation/curves` | ROC and precision-recall curves, both views |
| GET | `/api/evaluation/banks` | per-bank metrics in both views |
| GET | `/api/reviews/reasons` | reasons, priorities, transitions, current analyst |
| GET | `/api/reviews/summary` | case counts by status, priority and view |
| GET | `/api/reviews/cases` | review queue with filters, sort and pagination |
| GET | `/api/reviews/cases/{id}` | case, evidence snapshot, decisions, notes, audit history |
| GET | `/api/reviews/accounts/{id}` | an account's case in one detection view (read-only) |
| POST | `/api/reviews/cases/{id}/start` | PENDING or REOPENED to UNDER_REVIEW |
| POST | `/api/reviews/cases/{id}/dismiss` | dismiss with a reason |
| POST | `/api/reviews/cases/{id}/escalate` | escalate with a reason, priority and notes |
| POST | `/api/reviews/cases/{id}/reopen` | reopen a dismissed or escalated case |
| POST | `/api/reviews/cases/{id}/priority` | change an escalated case's priority |
| POST | `/api/reviews/cases/{id}/notes` | append a note (201) |
| GET | `/api/reviews/cases/{id}/notes` | notes, oldest first |
| GET | `/api/audit` | audit events with filters and pagination |
| GET | `/api/audit/summary` | event totals, distinct-case counts, recent activity |
| GET | `/api/audit/export` | CSV download (events or decisions) |
| GET | `/api/audit/cases/{case_id}` | one case's history |
| GET | `/api/audit/accounts/{account_id}` | one account's review history |
| GET | `/api/audit/{event_id}` | one audit event |

Comparison and evaluation endpoints take an optional `simulation_id` guard and
`threshold` (0-100). Evaluation endpoints that cover one view take `visibility_mode`.

Detection endpoints take `visibility_mode` (`shared` default, or `single_bank` with
`bank_id`) and most take `threshold` (0-100). See [docs/API_REFERENCE.md](../docs/API_REFERENCE.md).

Status codes:
- `200`: success; `201`: note created
- `404`: unknown account, bank, cluster, case, note or audit event; account not scored in this scope
- `409`: a generation is already running; detection, comparison or evaluation results not
  available yet; `simulation_id` is not the active simulation; validation simulation unusable;
  review transition not allowed, stale case version, reused idempotency key, or a case of an
  inactive simulation
- `422`: validation or impossible configuration
- `503`: no active simulation

Errors never include stack traces, SQL or configuration values.

CORS allows `http://localhost:5173`, `http://localhost:3000` and their `127.0.0.1` variants
by default (`FIN06_CORS_ORIGINS`), and exposes `Content-Disposition` and `X-Export-Rows`
so the browser can read CSV file names.

## Detection configuration

Settings in `.env` (prefix `FIN06_`):

| Setting | Default | Meaning |
|---|---|---|
| `FIN06_DETECTION_THRESHOLD` | `70` | combined score at or above which an account is flagged; changes flags only, never scores |
| `FIN06_DETECTION_AUTO_RUN` | `true` | run detection after each new simulation and on startup when no results exist |
| `FIN06_KEEP_DETECTION_BATCHES` | `2` | finished detection runs kept per simulation (the current one included) |

Review settings (Phase 5):

| Setting | Default | Meaning |
|---|---|---|
| `FIN06_REVIEW_ANALYST_ID` | `ANALYST-001` | the simulated analyst every review action is attributed to |
| `FIN06_REVIEW_ANALYST_NAME` | `Analyst 01` | display name stored with each audit event |
| `FIN06_REVIEW_ANALYST_ROLE` | `Fraud Investigator` | role stored with each audit event |

Review cases open for accounts at or above `FIN06_DETECTION_THRESHOLD`.

Engine weights, windows and pattern parameters live in `app/engines/detection_config.py`.
Each run stores a configuration version (`phase2-v1-` plus a hash of those values).

## Assumptions and limitations

- **SQLite persistence.** The database lives in `FIN06_DATABASE_URL` (default
  `sqlite:///./data/fin06.db`, relative to the working folder). Review and audit history
  survive restarts there. On hosts with an ephemeral disk (many free container platforms)
  the file, and all review history, is lost on redeploy; use a persistent volume or a
  PostgreSQL URL. SQLite allows one writer at a time.
- **Simulated analyst.** No login; anyone who can reach the API acts as the configured
  analyst. Do not expose the API publicly as it is.

- **Single process, SQLite.**
  - Generation is synchronous: a request waits a few seconds.
  - One generation runs at a time; others get 409.
  - After each new simulation, inactive ones beyond `FIN06_KEEP_INACTIVE_SIMULATIONS` (default 2) are deleted.
- **Amounts and balances.**
  - Amounts are capped at the sender's balance, so some planned amounts shrink.
  - A few legitimate accounts end the period at or near zero.
- **Trimming at small sizes.** If `transaction_count` is small relative to `account_count`,
  structural legitimate activity is trimmed too, for example some salary payments go missing.
- **Fictional parameters.** Pattern parameters (amounts, timings, ring sizes) are invented
  for the simulation, not calibrated to real fraud data.
- **Mule types.** Mules always look like `individual` accounts.
- **Locations.** `synthetic_location` uses Faker `en_IN` city names. The names are real
  cities, but every link to an account is fictional.
- **Time zone.** Timestamps are naive datetimes; treat them as IST.
- **Detection is a batch analysis, not real-time monitoring.** Alerts are accounts above
  the threshold in the latest completed run. The live feed planned for the frontend replays
  stored data.
- **Detection runs in one background thread inside the API process.** A server restart
  during a run marks it `failed` ("Interrupted"); the previous results stay current, and a
  new run starts automatically if none exist.
- **Detection scores are indicators, not proof.** Parameters are hand-set for this
  synthetic data and not tuned on labels. See [docs/DETECTION_ENGINE.md](../docs/DETECTION_ENGINE.md).
- **Comparison reads stored results only.** It never re-runs detection. More flagged
  accounts in the shared view does not by itself mean better detection; the evaluation
  module measures that. See [docs/CROSS_BANK_COMPARISON.md](../docs/CROSS_BANK_COMPARISON.md).
- **Evaluation figures are synthetic.** They measure the prototype against its own
  generator's planted labels and do not establish real-world performance. Threshold
  suggestions are in-sample unless a second simulation (another seed) with detection results
  exists. See [docs/EVALUATION.md](../docs/EVALUATION.md).
- **No authentication** (prototype). Do not expose the server beyond localhost.
- The test client prints a Starlette deprecation note about `httpx`, which `pytest.ini`
  silences. It does not affect the app.
