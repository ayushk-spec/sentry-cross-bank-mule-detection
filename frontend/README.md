# SENTRY · Cross-Bank Mule Network Detection

HACKDAY 2.0 frontend for synthetic transaction simulations. `/dashboard` opens with an introduction, an interactive wireframe sphere, and the dataset generator. `/heatmap` shows a completed detection run. Select an account to open `/investigation/:accountId` for scoped engine scores, reason codes, a transaction network, and transfer history. `/comparison` compares each account's single-bank view with the shared cross-bank view. `/evaluation` measures detection against the synthetic labels. `/audit` lists review cases and analyst activity, and the investigation page carries the Human Review panel.

## Local development

Use Node.js 22.13 or newer. Start FastAPI from `../backend` using its environment and README. It serves detection, comparison, evaluation, human review, and audit results. The Phase 4 backend serves everything except review and audit, so the Human Review panel and Audit Log report them as unavailable. The Phase 2 backend serves detection only, so the comparison page reports it as unavailable. The Phase 1 backend can generate datasets but cannot serve detection results. Run these commands from `frontend` in PowerShell.

```powershell
npm ci
Copy-Item .env.example .env.local
npm run dev
```

Open [FIN06 locally](http://127.0.0.1:5173). `VITE_API_BASE_URL` is the backend origin, such as `http://127.0.0.1:8000`. The app adds `/api` to its requests. Keep credentials and secrets out of `VITE_` variables. If you use a different frontend origin, it must be allowed by the backend’s CORS configuration.

## Design preview

```powershell
$env:VITE_USE_MOCK_DATA = 'true'
npm run dev -- --port 5174
```

Open [the design preview](http://127.0.0.1:5174). The generator identifies this mode as Design Preview and updates an in-memory dataset for that session. The heatmap and investigation require actual Phase 2 detection results. Fixture mode is off by default and excluded from production builds. To clear the PowerShell override, run `Remove-Item Env:VITE_USE_MOCK_DATA`.

## Backend contract

| Method and path | Dashboard use |
| --- | --- |
| `GET /api/health` | Connection and database status |
| `GET /api/simulation/current` | Active dataset, period, seed, and bank count |
| `POST /api/simulation/generate` | Activate a new dataset using the backend’s validated configuration |
| `GET /api/banks` | Resolve bank names and Single-bank visibility choices |
| `GET /api/detection/status` | Poll queued or running detection and identify the completed batch and run |
| `POST /api/detection/run` | Start detection or retry a failed run |
| `GET /api/detection/summary` | Total accounts scored in the selected scope |
| `GET /api/detection/heatmap` | Heatmap, risk bands, filters, and accessible account table |
| `GET /api/detection/accounts` | Resolve a Shared-view transfer pseudonym to its scored account when requested |
| `GET /api/detection/accounts/{account_id}` | Account identity, engine scores, reason codes, and preview details |
| `GET /api/detection/accounts/{account_id}/network` | Bounded one- and two-hop networks with aggregated transfer edges |
| `GET /api/detection/accounts/{account_id}/fingerprint` | Historical and recent behavioural evidence |
| `GET /api/transactions` | Scope-specific account history, with monetary amounts converted from paise |

The generator follows the actual detection status and opens the heatmap when the new dataset’s run completes. Heatmap filter settings are in the URL. The browser session restores the heatmap’s last scroll position when returning from an account. The backend reads the active simulation only, so links to a replaced dataset offer to open the active one.

The UI displays server-calculated combined scores, engine scores, and reason contributions. The API does not expose the configured engine weighting coefficients. Transaction direction, text search, and non-date sorting are applied to the selected account’s scoped history because the transaction endpoint exposes server filters only for dates, values, and cross-bank transfers.

The sphere is an interactive illustration. Drag or use the arrow keys to rotate it, and use the pause control to stop the automatic spin. Reduced-motion preferences pause the spin by default.

## Cross-Bank Comparison

`/comparison` reads stored results only; it never reruns detection or reads ground-truth labels. Evaluation figures come from the Phase 4 evaluation endpoint, which is the only place labels are used.

- **Opening account:** without an `accountId` parameter, the page picks one from the backend highlights in this order: newly flagged, largest graph-score increase, most new connections, largest risk reduction, largest risk increase. With a bank selected, it uses that bank's newly flagged accounts, then its largest graph-score increase, then its largest risk change.
- **Graphs:** both graphs centre on one account and share one deterministic radial layout, so common accounts keep their positions. Each graph zooms and pans on its own by default. Turn on Synchronize graphs to mirror zoom, pan, node drag, selection, and the hovered counterpart. External counterparties in the single-bank graph show only their pseudonym and bank.
- **Reveal:** the reveal replays stored differences between the two views. It never recomputes scores. Reduced-motion preferences skip the animation and show the final state.
- **URL state:** `simulation`, `accountId`, `bankId`, `depth`, `q`, `tab`, `flag`, `sort`, `page`, and `cluster` are kept in the URL, so refresh and back navigation restore the view. Opening an investigation from the page adds a Back to Comparison link.

| Method and path | Comparison use |
| --- | --- |
| `GET /api/comparison/status` | Readiness, result batch, shared and single-bank run IDs |
| `GET /api/comparison/summary` | Flagged counts, net change, and reach for the KPI cards |
| `GET /api/comparison/accounts` | Paginated comparison table and account search |
| `GET /api/comparison/accounts/{id}` | Engine scores, reason changes, and explanation for one account |
| `GET /api/comparison/accounts/{id}/network` | Paired single-bank and shared networks with their differences |
| `GET /api/comparison/newly-flagged` | Opening account when a bank is selected |
| `GET /api/comparison/clusters` and `/clusters/{id}` | Suspicious Cluster Analysis cards and cluster graph |
| `GET /api/comparison/banks` | Bank-wise Performance chart |
| `GET /api/comparison/highlights` | Opening account for all banks |
| `GET /api/evaluation/comparison` | Precision, recall, F1, false positives, and verified rings per view |

Every comparison request sends the active `simulation_id` and threshold. Responses whose scope names a different simulation, batch, or shared run are rejected, so results from different runs are never mixed.

## Performance Evaluation

`/evaluation` reads the Phase 4 evaluation endpoints. Labels are used only on the server, and the page receives aggregates only.

- **Layout:** Single and Shared view toggle, a 5-cell metric strip (Precision, Recall, F1, Accuracy, FPR), the Risk Threshold slider, the confusion matrix next to a precision, recall and F1 chart, Cross-Bank Intelligence Impact, false positives, pattern recall, ring detection, and collapsible Advanced Analytics.
- **Threshold slider:** it reads the cached `/api/evaluation/threshold-sweep` for both views, so dragging makes no requests. The other sections use debounced requests.
- **Overview:** the generator panel shows an Evaluation Snapshot that links to this page.

## Human Review and Audit Log

The review and audit features need the Phase 5 backend. Every decision is a simulation: it never changes scores, detection results, labels or evaluation, and it never contacts a bank.

- **Human Review panel:** on `/investigation/:accountId`, under Risk breakdown. It shows the case status, Case ID, investigator, risk score, priority, an Investigation Notes composer, and Start Review, Dismiss Alert, Escalate Case and Reopen Case when the backend allows them. Opening an account never creates a case; the backend opens cases for flagged accounts.
- **Decisions:** Dismiss, Escalate and Reopen open a modal that checks the reason, priority and notes before sending. Each request carries `expected_version` and an `Idempotency-Key` that is reused on retry. A changed or no-longer-allowed case shows a message and keeps the notes. The status changes only after the backend confirms.
- **Case activity:** notes (plain text, with corrections that reference the earlier note) and a timeline built only from stored history, with a View Full Audit Log link.
- **Audit Log (`/audit`):** summary cards that also filter by status, Investigation Cases and Activity History tabs, server-side filters and pagination, debounced search, filter chips, a date range, earlier simulations, and an event drawer that shows the evidence stored at the time of each event. Filters are kept in the URL.
- **CSV export:** filtered events, all events, one case's history, or review decisions. The backend builds the file; the frontend only downloads it.
- **Elsewhere:** the heatmap has a review status filter, a Review column and review status in the tooltip. The Overview shows a Review Summary that links to the filtered Audit Log. A dismissed account keeps its original risk colour everywhere.

| Method and path | Review and audit use |
| --- | --- |
| `GET /api/reviews/reasons` | Decision reasons, priorities and note limits |
| `GET /api/reviews/summary` | Overview Review Summary and Audit Log cards |
| `GET /api/reviews/cases` and `/cases/{id}` | Investigation Cases tab and case detail with history |
| `GET /api/reviews/accounts/{id}` | Case for an account in the current scope (never creates one) |
| `POST /api/reviews/cases/{id}/start`, `/dismiss`, `/escalate`, `/reopen` | Analyst decisions |
| `GET` and `POST /api/reviews/cases/{id}/notes` | Investigation notes |
| `GET /api/audit`, `/summary`, `/{event_id}`, `/cases/{id}` | Activity History, event drawer and case history |
| `GET /api/audit/export` | CSV export |

## Production

```powershell
npm run typecheck
npm run lint
npm run build
npm run preview
```

For Vercel, set the project root to `frontend`, framework to Vite, and `VITE_API_BASE_URL` to the deployed API origin. The output is `dist` and `vercel.json` rewrites the supported SPA routes to `index.html`. The API must permit the deployed frontend origin. Build configuration and package lock are included.
