# SENTRY cross-bank comparison (Phase 3)

> **SIMULATION.** All data is synthetic. A comparison shows how scores change when banks
> pool pseudonymised transaction data. It does not show whether any flag is correct: that
> needs ground truth, which only the evaluation phase may use.

## 1. The question

A mule ring spreads its accounts over several banks. Each bank sees only the transfers that
touch its own customers. Phase 2 already scores every account twice: once in its own
bank's view, and once in the shared view of all banks. Phase 3 compares the two results,
account by account, network by network and cluster by cluster. The comparison runs no
detection engine and changes no score. It only reads the stored results.

```
                synthetic transactions
                         │
              data visibility service
              ┌──────────┴──────────┐
     single-bank detection     shared detection        (Phase 2, stored)
              └──────────┬──────────┘
                cross-bank comparison                    (Phase 3, read-only)
       ┌─────────────────┼─────────────────┐
   accounts           networks          clusters
```

Code: `app/services/comparison_context.py` (compatibility and baseline),
`comparison_service.py` (accounts, summary, banks, highlights), `network_comparison.py`,
`cluster_comparison.py`, `comparison_explanations.py`, `comparison_cache.py`; routes in
`app/routes/comparison.py`.

## 2. Fair comparison

Only results from **one detection batch** are compared. Before comparing, the service checks
that the shared run and every single-bank run:

- belong to the active simulation;
- completed successfully;
- have the same analysis timestamp (the simulation's end);
- have the same configuration version (engine weights, windows, pattern parameters).

One threshold is applied to both views at read time (default 70,
`FIN06_DETECTION_THRESHOLD`, or `?threshold=`). The engines and eligibility rules are the
same by construction: Phase 2 runs the same code on each scope. The only difference is
which transactions each run could see.

`GET /api/comparison/status` shows each check. Possible `readiness` values:

| Readiness | Meaning | Comparison endpoints |
|---|---|---|
| `ready` | all 6 runs compatible | 200 |
| `partial` | some bank runs missing or incompatible | 200; those banks' accounts are `INSUFFICIENT_DATA` |
| `detection_running` | no results yet, a run is in progress | 409 `comparison_not_available` |
| `detection_failed` / `not_run` | no results | 409 |
| `unavailable` | the shared run is missing or incompatible | 409 |

While a newer detection run is in progress, the comparison keeps serving the current
results and `newer_detection_in_progress` is `true`. Passing `simulation_id` that is not the
active simulation returns `409 simulation_mismatch`, so a frontend never mixes simulations.

## 3. The single-bank baseline

Each account takes its single-bank result from **its own bank's** run:
- an account of BANK_A gets BANK_A's single-bank score;
- an account of BANK_B gets BANK_B's.

A single-bank run scores only its own bank's accounts. External counterparties appear in
its graph only as unscored pseudonyms. So every account appears in the baseline exactly
once, and an external account seen by three banks is never counted three times. Tests check
this on all 2,000 accounts.

Two comparison scopes use the same table:
- **global:** every account, baseline vs the shared run;
- **selected bank** (`?bank_id=`): one bank's own accounts under its own view vs the same
  accounts in the shared view. It is never one bank's accounts against the whole shared
  population.

## 4. Account comparison

For every account:

```
risk_delta      = shared combined score  − single-bank combined score
graph_delta     = shared graph score     − single-bank graph score
behaviour_delta = shared behaviour score − single-bank behaviour score
```

| Status | Single-bank | Shared |
|---|---|---|
| `NEWLY_FLAGGED` | below threshold | at or above |
| `FLAGGED_IN_BOTH` | at or above | at or above |
| `NO_LONGER_FLAGGED` | at or above | below |
| `UNFLAGGED_IN_BOTH` | below | below |
| `INSUFFICIENT_DATA` | a compatible result is missing in either view | |

- "At or above" includes the threshold itself.
- A missing score is never treated as 0. The deltas are then `null`.
- An account whose stored evidence is incomplete in either view also counts as
  `INSUFFICIENT_DATA`.

Also per account:
- **New and removed reason codes:** shared codes minus single-bank codes, and the reverse.
- **Connections:**
  - direct counterparties;
  - accounts within 2 hops in the bank's view vs in the shared view;
  - the difference, which is the "additional connections".

Direct counterparties are always the same in both views, because a bank sees every
transfer of its own customers. What sharing adds is the counterparties' **other**
transfers: 2-hop reach, cycles through other banks, relay chains and communities.

## 5. Explanations

`GET /api/comparison/accounts/{id}` returns structured, template-based explanations built
only from stored numbers. No language model is used. Each code appears only when its
evidence meets a documented limit (`comparison_explanations.py`):

| Code | When |
|---|---|
| `ADDITIONAL_CONNECTIONS_VISIBLE` | more accounts within 2 hops in the shared view |
| `NEW_PATTERN_EVIDENCE` / `PATTERN_EVIDENCE_WEAKER` | a GAT/RBF/CAL/CBL indicator crosses 0.4 between views |
| `NETWORK_CONTEXT_CHANGED` | share of value with high-evidence accounts changes by ≥ 0.2 |
| `GRAPH_RISK_INCREASED` / `GRAPH_RISK_DECREASED` | graph score changes by ≥ 5 points |
| `JOINED_SUSPICIOUS_COMMUNITY` / `LEFT_SUSPICIOUS_COMMUNITY` | high-scoring member of a suspicious community in one view only |
| `ANOMALY_BASELINE_CHANGED` | anomaly score changes by ≥ 10 (Isolation Forest compares with a different population) |
| `BEHAVIOUR_FEATURE_CHANGED` | a behaviour feature differs, e.g. device shared with other banks' accounts |
| `RISK_REDUCED_WITH_CONTEXT` | combined score falls by ≥ 5 points |
| `NO_MATERIAL_CHANGE` | combined scores within 1 point and no pattern change |

Also returned:
- `feature_changes`: every stored feature that differs, with both values. Community IDs
  are excluded, because they are local to each run.
- `component_changes`: indicator and contribution changes.

Example from the default dataset (account AC1182350153, BANK_A, threshold 70):

> Crossed the threshold only in the shared view: combined score +20.4 points; additional
> connected accounts became visible.

- Combined score 65.16 → 85.53.
- Within 2 hops: 194 → 1,436 accounts.
- A device it uses is also used by 5 other accounts that its own bank's view cannot see:
  `shared_device_accounts` 0 → 5.
- Share of value with high-evidence accounts: 0% → 45%.
- It joins suspicious community CL-001, whose high-scoring members are at BANK_A and BANK_C.

## 6. Network comparison

`GET /api/comparison/accounts/{id}/network` returns two graphs of the same account:

- **single_bank_graph:** only pairs the account's bank can see, meaning the sender or the
  receiver is its customer.
  - External counterparties appear as pseudonyms.
  - Their bank is shown, because it is on the transfer record.
  - Account ID, type, score and cluster are `null`.
  - Scores are the bank's own scores. No shared-view value appears in this graph.
- **shared_graph:** all pairs, shared-view scores. Each node also carries its single-bank
  score, `risk_delta` and comparison status.

Rules for both graphs:
- **Same IDs:** nodes use the pseudonymous ID in both graphs, and an edge is
  `E-{sender}-{receiver}`. One directed pair has the same ID in both graphs, and A→B and
  B→A are different edges.
- **One aggregated edge per pair:** with count, total value, first and last time, and a
  cross-bank flag. A pair the bank can see carries all its transfers, so common edges have
  identical totals in both graphs.
- **Bounded:** `depth` 1-3 (default 2), `max_nodes` (default 80) and `max_edges`
  (default 200). Direction is ignored when walking hops.

**How "new" is decided without truncation artefacts.**
1. Build both **full** neighbourhoods to the requested depth. The bank's neighbourhood is
   always a subset of the shared one.
2. Rank the shared neighbourhood's nodes once: by hop, then by the value of the link to the
   previous ring. Take the first `max_nodes`.
3. The single-bank graph is the bank-visible part of that same selection, connected to the
   centre through bank-visible pairs. Edges are chosen the same way, from one ranked list.
4. Label each shared-graph node and edge:
   - `common`: in both graphs;
   - `new`: not in the bank's **full** neighbourhood. Edges are `shared_only` (transfers the
     bank cannot see) or `bank_visible_newly_linked` (the bank holds the transfers, but they
     reach this account only through transfers it cannot see);
   - `limit_affected`: in the bank's full neighbourhood but cut by the limits. **Never
     counted as new.**

`differences` also reports untruncated totals:
- `additional_connections`
- `additional_edges`
- `new_nodes_by_hop`, which never has hop 1
- `closer_in_shared_view`: nodes reachable in fewer hops
- `newly_visible_banks`
- `neighbourhood_size_change`

Each graph has `truncated` and `full_neighbourhood` sizes.

Example (AC1182350153, depth 2): the bank's full neighbourhood has 195 accounts and 566
pairs; the shared one has 1,437 accounts and 8,293 pairs. With the default limits, 31
nodes are common and 49 shown nodes are new.

## 7. Cluster comparison

Louvain community IDs are local to each run: CL-003 at BANK_A and CL-003 in the shared run
are unrelated. Communities are matched by **membership**, never by ID:

- A bank's community holds only that bank's own accounts (scored accounts). It is
  identified as `BANK_A/CL-003`.
- For shared community S and bank b, take S's members at bank b (S_b) and compare them with
  each of bank b's communities C:
  - `overlap` = |S_b ∩ C|
  - `jaccard` = |S_b ∩ C| / |S_b ∪ C|
  - Shares of each side are also returned.
- A match is **significant** at Jaccard ≥ 0.3.
- **Merged:** a shared community significantly matching 2+ single-bank groups.
- **Fragmented:** a single-bank group significantly matching 2+ shared communities.
- **Previously separate groups** (`single_bank_groups`): how many single-bank communities
  the shared community's members came from.
- **Newly visible connections:** transfers inside the shared community between members
  that sat in different single-bank groups.

Only communities marked suspicious in Phase 2 are listed. A community is suspicious when
2+ members score ≥ 50 and transact directly with each other. Large busy communities built
around merchants or payroll are not listed unless they meet that rule; a test checks this.
Every cluster carries the label "Detected cluster (not a verified fraud ring)" and Phase 2's
supporting evidence.

Each shared cluster returns:
- members, suspicious members, banks, internal transactions and volume, cluster risk;
- flagged members in each view, and newly flagged members;
- related single-bank groups with overlap and Jaccard;
- the merged flag, newly visible connections and tags (`cross_bank`,
  `connects_separate_groups`, `extends_single_bank_cluster`, `new_in_shared_view`).

## 8. Results on the default dataset

Default dataset: seed 42, 5 banks, 2,000 accounts, 30,000 transactions, 90 days. Threshold
70. Run `GET /api/comparison/summary` to reproduce.

| | Count |
|---|---|
| Compared accounts | 2,000 (0 insufficient data) |
| Flagged by own bank | 7 |
| Flagged in shared view | 19 |
| Newly flagged | 12 |
| Flagged in both | 7 |
| No longer flagged | 0 |
| Average risk: own bank → shared | 5.15 → 8.07 (+2.92) |
| Suspicious clusters: single-bank (all banks) → shared | 2 → 10 (all 10 span 2+ banks) |

| Bank | Accounts | Own-bank flags | Shared flags | Newly flagged | Transfers it cannot see |
|---|---|---|---|---|---|
| BANK_A | 206 | 0 | 2 | 2 | 24,869 |
| BANK_B | 421 | 4 | 5 | 1 | 19,791 |
| BANK_C | 514 | 1 | 4 | 3 | 11,792 |
| BANK_D | 503 | 2 | 5 | 3 | 19,106 |
| BANK_E | 356 | 0 | 3 | 3 | 21,518 |

How to read this honestly:
- **Flags:** 12 more accounts pass the threshold with shared data. Whether they are mules is
  unknown until the evaluation phase. More flags is not the same as better detection.
- **Scores:** 1,744 accounts score higher in the shared view and 26 lower; most changes are
  small. No account moved to a lower risk level.
- **Hubs:** in this synthetic data, merchants and payroll accounts connect most people
  within 2 hops. That is why 2-hop reach grows for almost every account.

## 9. Leakage prevention

- The comparison reads stored detection results, the transaction table and the account
  table. It never reads `ground_truth`, labels, patterns, ring IDs, the mule percentage or
  evaluation results.
  - A test parses the comparison modules and fails if any of these names appear.
  - A second test flips every label in the database and checks that all comparison
    responses stay identical.
- Single-bank scores come from runs that only saw the bank's own transfers (Phase 2). The
  comparison never recomputes them with shared data.
- The single-bank graph is built from bank-visible pairs only. External nodes carry no
  type, score or cluster.
- Highlights are chosen from score changes only.

## 10. Caching and performance

- **Cache:** an in-process LRU cache (`comparison_cache.py`, 256 entries, no Redis).
  - Keys include the simulation ID, batch ID, run IDs and configuration version, plus the
    account, depth, limits and threshold where relevant.
  - A new simulation or a new detection run never hits an old entry. The cache is also
    cleared when a detection batch becomes current or a simulation is generated.
- **Threshold:** applied per request on a cached table, so changing it never re-runs
  detection.
- **No new tables, no migrations.** Comparisons are computed from the Phase 2 tables.
- **Measured runtime:** `python -m scripts.benchmark_comparison`, default dataset,
  Python 3.14.1, 8 logical CPUs, Windows 11:

| Request | Median |
|---|---|
| First request after a cache clear (loads graph, 2-hop reach, table) | 560 ms |
| summary / accounts page / newly-flagged (warm) | 13 / 18 / 16 ms |
| banks / clusters / highlights (warm) | 36 / 39 / 30 ms |
| account detail with explanation | 14 ms |
| network comparison, first call, depth 1 / 2 / 3 | 20 / 45 / 68 ms |
| network comparison, cached | 9-12 ms |
| memory | 290 MiB → 304 MiB |

These figures come from one machine and will vary.

## 11. Limitations

- **Batch results, not live.** The comparison shows the latest completed detection run.
- **Hub-heavy synthetic data.** Merchants and payroll inflate 2-hop reach. Reach is a
  visibility measure, not a risk measure.
- **Community matching depends on Louvain.** Small graph changes can move borderline
  members between communities. The Jaccard limit 0.3 is a documented choice, not a tuned
  value.
- **Single-bank communities hold only own accounts.** External members of a bank's
  community are not stored, so per-bank overlap ignores them.
- **"Bank_visible_newly_linked" edges** are transfers the bank holds but cannot connect to
  this account within the depth. They are new context, not new data.
- **Device data in single-bank runs.** Phase 2 gives a bank the device ID of incoming
  transfers from other banks. A real bank might not have that.
- **No accuracy claims.** Verified additional detections, precision, recall and F1 stay
  `null` until the evaluation phase.

## 12. Frontend integration

1. Poll `GET /api/comparison/status` until `comparison_available` is true. Show `message`
   otherwise.
2. Overview cards: `GET /api/comparison/summary` (global) or `?bank_id=` (selected bank).
3. Bank table and charts: `GET /api/comparison/banks`.
4. Demo starting points: `GET /api/comparison/highlights`.
5. Account table: `GET /api/comparison/accounts` with filters. Newly flagged list:
   `GET /api/comparison/newly-flagged`.
6. Account page: `GET /api/comparison/accounts/{id}`. Show `explanation.summary` and
   `explanation.codes`.
7. Side-by-side graphs: `GET /api/comparison/accounts/{id}/network`. Use two Cytoscape.js
   instances with the same node IDs.
   - Lay out the shared graph, then reuse its positions for the left graph, which is a
     subset.
   - Highlight `differences.new_node_ids` and `new_edge_ids`.
   - Dim `limit_affected` items and do not present them as discoveries.
8. Clusters: `GET /api/comparison/clusters` and `/clusters/{id}`.

See [API_REFERENCE.md](API_REFERENCE.md) for response shapes.
