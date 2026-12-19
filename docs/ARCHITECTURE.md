# SENTRY architecture

> **SIMULATION.** All data is synthetic. This page describes how the prototype is built and how data moves through it.

SENTRY follows the team's original six-module project flow, designed on a
[FigJam board](https://www.figma.com/board/KDhgiPevnNckc7JssW0U0t/FIN06-Mule-Network-Detection---Project-Flow?node-id=0-1):

1. Synthetic data generation
2. Dual-engine detection
3. Cross-bank comparison
4. Investigation dashboard
5. Human review
6. Performance evaluation

## 1. Detailed project flow

```mermaid
flowchart TD
    START([Start simulation]) --> NORMAL[Ordinary customers]
    START --> LEGIT[Merchants, payroll and remittances]
    START --> MULES[Planted mule patterns<br/>GAT · DMR · RBF · CAL · AEV · CBL]

    NORMAL --> TX[(Synthetic transactions)]
    LEGIT --> TX
    MULES --> TX
    MULES -. testing only .-> GT[(Hidden ground truth)]

    TX --> VIS{{Data visibility layer}}

    subgraph SINGLE[Single-bank view · one scope per bank]
        direction TB
        VS[Own-bank transactions<br/>other banks appear as external pseudonyms]
        VS --> BE1[Behavioural engine]
        VS --> GE1[Graph engine]
        BE1 --> R1[Combined risk scores]
        GE1 --> R1
    end

    subgraph SHARED[Shared cross-bank view · pseudonymised]
        direction TB
        VA["All banks' transactions"]
        VA --> BE2[Behavioural engine]
        VA --> GE2[Graph engine]
        BE2 --> R2[Combined risk scores]
        GE2 --> R2
    end

    VIS --> VS
    VIS --> VA

    R1 --> CMP[Cross-bank comparison<br/>score changes · new relationships · clusters]
    R2 --> CMP

    R1 --> HEAT[Risk heatmap]
    R2 --> HEAT
    HEAT --> INV[Account investigation]
    INV --> NET[Interactive network graph]
    INV --> FP[Behavioural fingerprint]
    INV --> WHY[Risk explanations · reason codes]

    NET --> REVIEW{Human review}
    FP --> REVIEW
    WHY --> REVIEW
    REVIEW --> DISMISS[Dismiss]
    REVIEW --> ESCALATE[Escalate]
    DISMISS --> AUDIT[(Audit log)]
    ESCALATE --> AUDIT

    R1 --> EVAL[Performance evaluation]
    R2 --> EVAL
    GT -. evaluation only .-> EVAL
    EVAL --> M1[Precision · recall · F1]
    EVAL --> M2[Confusion matrix]
    EVAL --> M3[Threshold analysis]
    EVAL --> M4[False-positive analysis]

    classDef store fill:#EFF9F0,stroke:#070707,color:#070707;
    classDef step fill:#070707,stroke:#EFF9F0,color:#EFF9F0;
    class TX,GT,AUDIT store;
    class NORMAL,LEGIT,MULES,VS,BE1,GE1,R1,VA,BE2,GE2,R2,CMP,HEAT,INV,NET,FP,WHY,DISMISS,ESCALATE,EVAL,M1,M2,M3,M4 step;
```

Rules the flow enforces:

- The generator writes labels (which accounts are mules, their pattern and ring) to a separate ground-truth table.
  Only `app/evaluation/ground_truth.py` reads it. Tests parse the source code and fail otherwise.
- The engines receive pseudonymous account IDs and only the transactions visible in their scope.
- Every scope uses the same configuration, weights, threshold and analysis time.
- Review decisions never feed back into scores, detection or evaluation.

## 2. Technical components

```mermaid
flowchart LR
    subgraph Browser
        UI[React 19 SPA<br/>Vite · TypeScript]
        Q[React Query]
        CY[Cytoscape.js]
        RC[Recharts]
        UI --> Q
        UI --> CY
        UI --> RC
    end

    subgraph API[FastAPI process]
        R[Routes<br/>app/routes]
        S[Schemas<br/>app/schemas]
        subgraph Services[app/services]
            SIMS[simulation_service]
            DA[data_access<br/>visibility scopes]
            DS[detection_service<br/>background worker]
            DRS[detection_result_service]
            CS[comparison_service<br/>network · cluster comparison]
            ES[evaluation_service]
            RS[review_service]
            AS[audit_service · export_service]
        end
        subgraph Engines[app/engines]
            FX[feature_extractor]
            BH[behaviour_engine<br/>Isolation Forest]
            GR[graph_engine<br/>NetworkX · Louvain]
            RK[risk_scorer · reason_codes]
        end
        GEN[app/generator]
        EV[app/evaluation<br/>only reader of ground truth]
    end

    DB[(SQLite<br/>SQLAlchemy 2.1)]

    Q -- "REST / JSON" --> R
    R --> S
    R --> Services
    SIMS --> GEN
    DS --> DA
    DS --> FX
    FX --> BH
    FX --> GR
    BH --> RK
    GR --> RK
    ES --> EV
    Services --> DB
    EV --> DB
```

| Component | Code | Responsibility |
|---|---|---|
| Routes | `backend/app/routes/` | One router per area: simulation, overview, accounts, transactions, detection, comparison, evaluation, reviews, audit |
| Schemas | `backend/app/schemas/` | Pydantic request and response models; request bodies reject unknown fields |
| Generator | `backend/app/generator/` | Seeded banks, accounts, legitimate behaviour, mule patterns and a balance-checked ledger |
| Data visibility | `backend/app/services/data_access.py` | Builds single-bank and shared detection scopes with pseudonymous IDs |
| Detection service | `backend/app/services/detection_service.py` | Queues batches, runs every scope on a background thread, switches results atomically |
| Engines | `backend/app/engines/` | Features, behavioural score, graph score, combined score and reason codes |
| Comparison | `backend/app/services/comparison_*.py`, `network_comparison.py`, `cluster_comparison.py` | Reads stored results of both views and explains differences |
| Evaluation | `backend/app/services/evaluation_service.py`, `backend/app/evaluation/` | Confusion matrix, metrics, threshold sweep, rings, patterns, curves |
| Review and audit | `backend/app/services/review_service.py`, `audit_service.py`, `export_service.py` | Cases, decisions, notes, append-only audit events, CSV export |
| Database | `backend/app/database/` | SQLAlchemy models and connection; SQLite by default |
| Frontend | `frontend/src/` | Pages, components and the API client (`services/api.ts`) |

## 3. Request lifecycle

```mermaid
sequenceDiagram
    autonumber
    participant U as Browser
    participant A as FastAPI
    participant W as Detection worker
    participant D as SQLite

    U->>A: POST /api/simulation/generate {seed, banks, ...}
    A->>D: write simulation, accounts, transactions, ground truth
    A->>W: queue detection batch
    A-->>U: 200 simulation metadata
    loop until completed
        U->>A: GET /api/detection/status
        A-->>U: queued / running / completed
    end
    W->>D: per scope (each bank + shared): features, scores, reasons, clusters
    W->>D: mark batch current (only when every scope finished)
    U->>A: GET /api/detection/heatmap, /accounts/{id}, /comparison/..., /evaluation/...
    A->>D: read stored results
    A-->>U: JSON
    U->>A: POST /api/reviews/cases/{id}/escalate (expected_version, Idempotency-Key)
    A->>D: update case + insert decision + insert audit event (one transaction)
    A-->>U: case, decision, audit_event_id
```

## 4. Data model (main tables)

| Area | Tables |
|---|---|
| Simulation | `simulations`, `banks`, `accounts`, `transactions`, `ground_truth` (read only by evaluation) |
| Detection | `detection_batches`, `detection_runs`, `account_risk_scores`, `account_reasons`, `behavioural_fingerprints`, `detected_clusters`, `cluster_members` |
| Review | `analysts`, `review_cases`, `review_decisions`, `investigation_notes` |
| Audit | `audit_events` (append-only; on SQLite, triggers abort `UPDATE` and `DELETE`) |

Field-level detail is in the [backend README](../backend/README.md#database-schema).

## 5. What is deliberately not in the architecture

SENTRY does **not** use message queues, streaming platforms, graph databases, caches such as Redis, deep-learning
models, containers or a hosted deployment. Detection is a batch job inside the API process, and all state is in one
SQLite file. These are listed as [future work](../README.md#future-scope), not current features.
