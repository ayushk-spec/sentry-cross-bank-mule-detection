# SENTRY detection engine (Phase 2)

> **SIMULATION.** All data is synthetic. Scores are risk indicators for investigation,
> not proof that an account is a mule. Measured performance on synthetic labels is in
> [EVALUATION.md](EVALUATION.md).

This page explains how the backend scores accounts, in the order it happens. It is written
so that someone new to the code can present it.

## 1. The idea in one paragraph

A money-mule account receives money and quickly passes it on, often through other banks.
One bank sees only its own customers' side of that flow. SENTRY runs the **same detection
code** twice over the same data: once as each bank alone ("single-bank view") and once on
the pooled, pseudonymised data of all banks ("shared view"). Comparing the two shows what
cross-bank sharing adds. Two engines look at each account: a **behaviour engine** (how
does this account act?) and a **graph engine** (who does it transact with, and how does
money move?). Their scores are combined into one 0-100 risk score with plain-language
reasons.

## 2. Pipeline

```
simulation committed ──► detection batch queued (background thread)
                          │
                          ├─ scope "shared"      (all banks, pseudonymous IDs)
                          ├─ scope "bank:BANK_A" (only transactions touching BANK_A)
                          ├─ ...                 (one scope per bank)
                          │
   per scope:  build scope ► features + fingerprints ► behaviour engine ┐
                                                     ► graph engine    ├► combined score
                                                                        ┘   ► reasons
                                                                            ► clusters
                                                                            ► store
                          │
                          └─ all scopes done ► batch becomes "current" (atomic switch)
```

Code: `app/services/detection_service.py` runs the batch, `app/engines/` holds the
engines, `app/services/detection_result_service.py` serves stored results.

## 3. What the engines may and may not see

The engines receive a `ScopeInput` built by `build_detection_scope()`:
- transactions visible in that scope, with **pseudonymous IDs only** (`PSN-…`)
- for accounts the scope owns: bank, account type, account creation date
- the list of accounts to score
- the analysis time (the simulation's end) and the period start

They never receive or read: `ground_truth`, `is_mule`, pattern types, ring IDs, the mule
percentage, the generator seed, raw account IDs or evaluation results. A test parses the
engine source code and fails if any of those names appear.

**Single-bank scope:**
- only transactions where the sender or the receiver belongs to that bank
- counterparties at other banks appear as pseudonyms with type `external`, no age and none
  of their other transactions
- only the bank's own accounts are scored

**Shared scope:** every transaction, every account scored.

Every scope uses the same configuration, weights, threshold and analysis time. Models
(Isolation Forest, Louvain) are fitted separately inside each scope, so nothing learnt in
the shared view leaks into a bank's view. A test recomputes one bank's scope alone and
checks it matches the stored result.

## 4. Features (`feature_extractor.py`)

Transactions at or after the analysis time, and invalid rows (missing time, amount ≤ 0,
self-transfer), are dropped first. Each transaction becomes an outgoing leg for the sender
and an incoming leg for the receiver.

Per account:

| Group | Features |
|---|---|
| Volume | in/out count, in/out value, average and median amount, amount variability (CV) |
| Counterparties | unique senders, unique receivers, connected banks, cross-bank share |
| Time | account age, observed days, transactions per day, days since last activity, longest gap (counting the gap before first activity), transactions after that gap |
| Flow | flow ratio (out/in), retention ratio, median holding time (hours from inflow to outflow) |
| Pass-through | forwarded transfers: an outflow 0.5-1.1× the money received in the previous 48 h; share of outgoing value forwarded; most distinct senders gathered in 48 h before an outflow |
| Velocity | max transactions in one day, max distinct locations in one day, distinct devices, other accounts sharing a device |
| Change | burst ratio: recent 7-day activity vs the account's own earlier rate (smoothed) |

### Behavioural fingerprint

Two non-overlapping windows per account:
- **recent:** the last 7 days before the analysis time
- **historical:** up to 60 days before that

Shorter simulations shrink them: recent = min(7, days/4), historical = min(60, days − recent).
If an account has less than 14 days of history in the historical window, it is marked
`history_sufficient = false`: no change is reported and the activity-surge indicator stays 0.

Each window holds transactions per day, average amount, unique counterparties per day,
connected banks, incoming and outgoing value, retention ratio, forwarded share, median
holding hours and activity variability. `changes` lists notable differences, for example
daily transactions ×2 or more. `peak_activity_window` is the 7-day stretch with the
highest rate relative to the account's earlier rate.

## 5. Behaviour engine (`behaviour_engine.py`)

**Isolation Forest** (scikit-learn): an unsupervised model that isolates unusual points.
- trained only on scored accounts with at least one transaction in the scope
- 200 trees, `random_state=42`, so results repeat exactly
- input: 22 features, log-scaled where skewed, missing values set to the median
- output: anomaly score 0-1 = clip((raw − 0.50) / 0.25, 0, 1), where raw is the model's
  isolation score (around 0.5 for ordinary points)
- **fallback** below 50 accounts: a robust z-score (median and MAD) per feature; the mean
  of the 3 largest gives clip((z − 2) / 4, 0, 1)
- accounts with no transactions get 0

**Indicators** (each 0-1):

| Indicator | Formula |
|---|---|
| pass_through | clip((forwarded share − 0.2) / 0.5) |
| activity_surge | clip((log2(burst ratio) − 1) / 3), only with sufficient history |
| dormant_reactivation | clip((longest gap − 21 days) / 30) × clip((transactions after gap − 2) / 6) |
| velocity | clip((max daily transactions − 10) / 20) |
| shared_device | clip(other accounts on the same device / 2) |
| location_spread | clip((max locations in a day − 2) / 2) |

**Behaviour score** = 100 × min(1, Σ weight × indicator), with weights:
anomaly 0.25, pass_through 0.40, dormant_reactivation 0.30, shared_device 0.20,
activity_surge 0.15, velocity 0.10, location_spread 0.10.

The weights add up to more than 1 on purpose: one strong signal alone cannot max the
score, but several together can. When the total is capped at 100, each contribution is
scaled down so contributions still add up to the score.

## 6. Graph engine (`graph_engine.py`)

**Graph.** A directed NetworkX graph: one node per account in the scope, one edge per
sender→receiver pair with total amount, count, first/last time, average amount and a
cross-bank flag.

**Graph features:** in/out degree, weighted degree, unique neighbours, cross-bank edges,
counterparty bank diversity (entropy), PageRank (by amount), clustering coefficient,
two-hop reach, share of outflow to the top 3 receivers, flow balance.

**Communities.** Louvain on the undirected graph, weight = log(1 + rupees), seed 42.
Cluster IDs `CL-001`, `CL-002`, … are given by size, then by first member, so they are
stable between runs.

**Patterns** (each 0-1, with evidence stored for the reason text):

| Code | Pattern | How it is found |
|---|---|---|
| GAT | gather and transfer | many distinct senders within 48 h, then onward transfer; strength = clip((senders − 2) / 6) × (0.5 + 0.5 × outflow concentration) |
| RBF | rapid burst fan-out | ≥ 4 distinct receivers within 2 h, funded by inflow in the 6 h before; recurring receivers (like payroll) reduce it |
| CAL | circular movement | cycles of 3-5 accounts on large transfers (≥ 3× the sender's median) where each hop happens in time order within 48 h |
| CBL | cross-bank relay | a cross-bank inflow passed on to a different bank within 12 h at 0.6-1.5× the amount; stronger when the next account relays too |

GAT and CBL are pattern codes from the graph view. DMR (dormant reactivation) and AEV
(abnormal event velocity) come from the behaviour engine.

**Scoring in two stages** (never circular):
1. stage 1 = noisy-OR of the four patterns = 1 − Π(1 − pattern). One strong pattern is
   enough; several add up.
2. context = share of the account's transaction value that involves accounts whose stage 1
   is ≥ 0.5. It uses stage-1 values only, not final scores, so there is no feedback loop.

**Graph score** = 100 × min(1, 0.85 × stage 1 + 0.30 × context).

## 7. Combined score (`risk_scorer.py`)

**Combined score = 0.5 × behaviour score + 0.5 × graph score** (0-100). If one engine
has no result, it counts as 0 and the account is marked `evidence_complete = false`.

| Score | Risk level |
|---|---|
| 0-24 | low |
| 25-49 | medium |
| 50-69 | elevated |
| 70-84 | high |
| 85-100 | critical |

**Flagged** means combined score ≥ threshold (default 70, `FIN06_DETECTION_THRESHOLD`; the
APIs also accept `?threshold=`). Scores and risk levels are stored once and do not depend
on the threshold: changing it changes only which accounts count as flagged. The number of
flagged accounts is never forced to match the configured mule percentage.

## 8. Reason codes (`reason_codes.py`)

Each account gets the reasons whose indicator is at least 0.4. A reason has a code,
title, description built from the account's own numbers, severity (high ≥ 0.75,
medium ≥ 0.5, else low), source engine, evidence and **contribution**: the points of the
combined score that come from it. The reason with the largest contribution is primary.

| Code | Source | Meaning |
|---|---|---|
| GAT | graph | gathered from many senders, then sent on |
| RBF | graph | funded burst to many receivers |
| CAL | graph | part of a time-ordered cycle |
| CBL | graph | relayed money across banks |
| NETWORK_CONTEXT | graph | much of its value involves high-evidence accounts |
| DMR | behaviour | reactivated after a long dormant gap |
| AEV | behaviour | high daily velocity together with device or location signals (one reason, not three) |
| PASS_THROUGH | behaviour | most outgoing money forwarded soon after arriving |
| ACTIVITY_SURGE | behaviour | recent activity far above its own history |
| SHARED_DEVICE | behaviour | device also used by other accounts |
| LOCATION_SPREAD | behaviour | many locations in one day |
| BEHAVIOUR_ANOMALY | behaviour | Isolation Forest finds the overall profile unusual |
| SUSPICIOUS_CLUSTER | graph | member of a suspicious cluster (context only, 0 points) |

Example description: "Received from 6 distinct senders within 48 hours, then sent on
₹659,783 of the ₹957,640 that arrived."

Graph pattern contributions are approximate: the noisy-OR is not additive, so pattern
points are split in proportion to each pattern's strength.

## 9. Suspicious clusters

A Louvain community is stored when at least one member scores ≥ 50. It is **suspicious**
when at least 2 members score ≥ 50 **and** those members transact directly with each
other. Cluster risk = mean of the top 3 member scores × min(1, suspicious members / 3).

A detected cluster is not a verified fraud ring. The APIs label it "Detected cluster (not
a verified fraud ring)".

## 10. Runs, storage and failures

- Statuses: `not_run`, `queued`, `running`, `completed`, `failed`.
- One background worker thread. Each run opens its own database session.
- A request while a run is queued or running returns that run instead of starting another.
- Results switch to the new batch only when every scope has completed. A failed run leaves
  the previous results current; ask again to retry.
- If the simulation changes during a run, the run stops as failed ("Superseded").
- On startup, runs left queued or running by a stopped server are marked failed
  ("Interrupted"), then a new run starts if the active simulation has no results.

## 11. Measured runtime

Default dataset (2,000 accounts, 30,000 transactions, 5 banks), Python 3.14.1, 8 logical
CPUs, Windows 11, `python -m scripts.benchmark_detection`, 3 runs:

| Step | Median |
|---|---|
| shared scope, engines only | 4.07 s |
| one bank scope, engines only | 0.80-2.05 s |
| whole batch, 6 scopes, with storage | 11.59 s |
| peak process memory during detection | 313 MiB (237 MiB before) |

These figures come from one machine and will vary.

## 12. Limitations

- **Hand-set parameters.** Weights, windows and pattern thresholds were chosen by
  reasoning about mule behaviour. They were not tuned on labels; measured results are in
  [EVALUATION.md](EVALUATION.md).
- **Synthetic data.** The patterns mirror how the generator plants them. Real fraud is
  messier, and results on real data would differ.
- **Partial ring visibility.** Some rings show strong evidence only on their hub or
  dormant account. Other members may score low.
- **Busy legitimate accounts** (merchants, people with many transfers) can reach elevated
  scores. That is why reasons and evidence are shown.
- **Batch, not streaming.** Scores reflect the whole simulation period up to its end.
- **Single process.** The background thread lives in the API process; one run at a time.
- **Pseudonymisation is not anonymisation.** The shared view hides raw IDs, but anyone
  with the secret or enough side information can re-identify accounts.
