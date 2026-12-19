# SENTRY performance evaluation (Phase 4)

> **SIMULATION.** Every figure here comes from synthetic data with planted labels. It shows
> how this prototype behaves on generated data. It does not establish real-world banking
> performance.

## 1. What this module does

Detection (Phase 2) gives every account a combined risk score from 0 to 100. The
cross-bank comparison (Phase 3) lines up each account's own-bank score with its shared-view
score. This module checks those stored scores against the generator's hidden labels. It
answers three questions:
- How many real mules does each view catch?
- How many legitimate accounts does each view flag by mistake?
- Does pooling data across banks change that?

```
stored risk scores (Phase 2) ──┐
                               ├── threshold ── predicted flag ──┐
                               │                                 ├── confusion matrix ── metrics
hidden ground truth ───────────┼─────────────────────────────────┘
(only read here)               └── ROC / precision-recall curves (continuous scores)
                                         │
                          single-bank vs shared, per bank, per type, per pattern, per ring
                                         │
                                  /api/evaluation/*
```

Code:
- `app/evaluation/`:
  - `ground_truth.py`: the only reader of the label table.
  - `confusion_matrix.py`, `metrics.py`
  - `threshold_analysis.py`: sweep, candidate thresholds and curves.
  - `pattern_evaluation.py`, `ring_evaluation.py`, `comparison_evaluation.py`
- `app/services/evaluation_service.py`
- `app/routes/evaluation.py`, `app/schemas/evaluation.py`

## 2. Ground truth isolation

This is the first module allowed to read the labels: mule status, planted pattern and
planted ring. The rules:

- Only `app/evaluation/ground_truth.py` queries the label table. A test parses every module
  in `app/` and fails if any other file outside the generator, the simulation service and
  the models touches it.
- Evaluation is read-only. It never writes scores, flags, clusters or transactions. It never
  calls a detection engine, builds a graph or trains Isolation Forest. A test replaces those
  functions with ones that raise an error, then drives the slider and every evaluation
  endpoint.
- Labels never flow back into detection:
  - Flipping labels in the database changes the evaluation and leaves every detection score
    unchanged. A test checks both.
  - Phase 2 and Phase 3 tests still check that detection and comparison ignore labels.
- Only aggregate figures leave this module. No response lists which accounts are mules. A
  test checks that no evaluation, Overview or comparison-summary response contains an
  account ID or pseudonym.
- Investigation APIs (accounts, detection, comparison) are unchanged and return no labels.

## 3. Confusion matrix and formulas

An account is **flagged** (predicted positive) when its combined score is at or above the
threshold. The default threshold is 70, from `FIN06_DETECTION_THRESHOLD`.

| | Flagged | Not flagged |
|---|---|---|
| **Actual mule** | true positive (TP) | false negative (FN) |
| **Legitimate** | false positive (FP) | true negative (TN) |

| Metric | Formula | Undefined when |
|---|---|---|
| Precision | TP / (TP + FP) | nothing flagged |
| Recall | TP / (TP + FN) | no actual mules |
| F1 score | 2TP / (2TP + FP + FN), the same as 2PR / (P + R) | no mules and nothing flagged |
| Accuracy | (TP + TN) / total | no accounts |
| False positive rate | FP / (FP + TN) | no legitimate accounts |
| False negative rate | FN / (FN + TP) | no actual mules |
| Specificity | TN / (TN + FP) | no legitimate accounts |
| Balanced accuracy | (recall + specificity) / 2 | either part undefined |
| ROC-AUC | area under the ROC curve, from continuous scores | only one class present |
| Average precision | area under the precision-recall curve | no actual mules |

- **Ratios** are returned between 0 and 1. The frontend formats percentages.
- **Undefined metrics** are `null`, never a made-up 0 or 1. The reason is in
  `undefined_metrics`.
- **Checks:** every count satisfies TP + TN + FP + FN = evaluated accounts. Tests compare
  every metric with scikit-learn.

**Who is evaluated.** An account is evaluated in a view when it has a stored score in that
view's compatible run and a consistent label. Everything else is counted under `excluded`
and never treated as "not flagged":
- `missing_prediction`
- `missing_ground_truth`
- `inconsistent_ground_truth` (both mule and legitimate rows)
- `incomplete_evidence` (comparison only)

**Counting.** Each account counts once. The label table has one row per pattern and ring
participation, so an account in two patterns or two rings has several rows; they are merged
before counting.

## 4. Threshold slider

- `GET /api/evaluation/threshold?threshold=55.5` recomputes the confusion matrix, metrics and
  ring results from stored scores. Decimal thresholds work.
- `GET /api/evaluation/threshold-sweep` returns all 101 integer thresholds in one response
  (`step` can be 0.1 to 50). The frontend can load it once and move the slider locally.
  - The sweep uses sorted scores and binary search, not 101 database queries.
  - Ring counts per threshold come from each ring's highest and lowest member score.
- Moving the slider never:
  - regenerates data;
  - re-runs either engine or retrains Isolation Forest;
  - changes stored scores, the operational alert threshold or the investigation pages.
- A test checks that a higher threshold never flags more accounts.

## 5. Candidate thresholds (exploratory)

`GET /api/evaluation/optimal-threshold` suggests thresholds by four criteria:

1. Highest F1 score.
2. Highest recall with precision ≥ `min_precision` (default 0.5).
3. Highest precision with recall ≥ `min_recall` (default 0.5).
4. Lowest cost: `fp_cost` × FP + `fn_cost` × FN (defaults 1 and 5; they are inputs, not
   measured costs).

Nothing is applied automatically: `applied` is always `false`.

**Choosing a threshold on labelled data inflates its own score.** So the endpoint looks for
an **independent validation simulation**. Requirements:
- an inactive simulation with completed detection results;
- the same detection configuration version;
- a different seed, so the data cannot overlap.

If one exists, thresholds are chosen on it and reported on the evaluated simulation
(`methodology: independent_validation`). If not, the result is labelled
`exploratory_in_sample` and says the figures are optimistic.

Real example (seed 42 used to choose, seed 43 used to test, both default size, shared view):

| Criterion | Threshold | F1 on seed 42 (chosen on) | F1 on seed 43 (unseen) |
|---|---|---|---|
| Highest F1 | 48 | 0.683 | 0.667 |
| Highest precision with recall ≥ 0.5 | 51 | 0.662 | 0.649 |
| Default threshold | 70 | 0.319 | 0.425 |

The small drop from 0.683 to 0.667 is the in-sample optimism the procedure guards against.

## 6. Single-bank versus shared evaluation

`GET /api/evaluation/comparison` evaluates both views on **exactly the same accounts**:
- the accounts the Phase 3 comparison can compare;
- the same labels, threshold, detection batch, analysis time and configuration version.

Each account's single-bank result comes from its own bank's run. External counterparties
are never counted. Differences are shared minus single-bank:
- **Accounts:** additional mules caught, previously caught mules now missed, net change in
  true positives, new and removed false positives.
- **Metrics:** changes in percentage points.
- **Rings:** rings newly detected or lost.

A drop is reported as a negative number.

Default dataset (seed 42, 5 banks, 2,000 accounts, 100 mules, 23 planted rings):

| Threshold 70 | Single-bank baseline | Shared view | Change |
|---|---|---|---|
| Mules caught (TP) | 7 | 19 | +12 (0 lost) |
| False positives | 0 | 0 | 0 |
| Precision | 1.000 | 1.000 | 0 pp |
| Recall | 0.070 | 0.190 | +12 pp |
| F1 score | 0.131 | 0.319 | +18.85 pp |
| ROC-AUC (threshold-free) | 0.892 | 0.931 | +0.039 |
| Average precision | 0.624 | 0.707 | +0.082 |
| Rings with a flagged member | 6 | 10 | +4 (0 lost) |
| Rings matched by a detected cluster | 1 | 6 | +6, 1 lost |

| Threshold 50 | Single-bank baseline | Shared view | Change |
|---|---|---|---|
| Mules caught | 22 | 52 | +30 (0 lost) |
| False positives | 2 | 6 | +4 |
| Precision | 0.917 | 0.897 | −2.01 pp |
| Recall | 0.220 | 0.520 | +30 pp |
| Rings fully flagged | 1 | 6 | +5 |

How to read this:
- **At 70 the system is very conservative.** It flags no legitimate account but misses
  most mules, even with shared data: recall is 0.19.
- **Sharing improves the ranking itself** (ROC-AUC and average precision), not only the
  count above one cut-off.
- **At lower thresholds sharing also adds false positives.** At 50, precision drops by 2 pp.
- **One ring was lost.** It was matched by one bank's local cluster, but in the shared view
  it sits inside a larger community and no longer reaches the matching criterion.
- These are synthetic results with invented pattern parameters.

## 7. False positives by account type

`GET /api/evaluation/false-positives` covers legitimate accounts only. It splits them into
ordinary users, merchants, payroll and remittance accounts. For each type and view it gives:
- legitimate accounts, correctly unflagged and incorrectly flagged;
- false positive rate;
- average and median score;
- the most frequent reason codes among the false positives.

Synthetic mules always look like ordinary individual accounts. So the merchant, payroll and
remittance rows measure how often legitimate high-volume behaviour is mistaken for mule
activity.

Default dataset:

| Type (legitimate accounts) | FP at 70, single / shared | FP at 30, single / shared | FP rate at 30, shared | Most common reasons at 30 (shared) |
|---|---|---|---|---|
| Ordinary users (1,600) | 0 / 0 | 3 / 16 | 1.0% | CBL, NETWORK_CONTEXT, PASS_THROUGH |
| Merchants (180) | 0 / 0 | 27 / 34 | 18.9% | GAT, CBL, BEHAVIOUR_ANOMALY |
| Payroll (40) | 0 / 0 | 2 / 4 | 10.0% | BEHAVIOUR_ANOMALY, AEV, NETWORK_CONTEXT |
| Remittance (80) | 0 / 0 | 0 / 0 | 0% | none |

Merchants are the main source of false positives once the threshold is lowered, because
many customers paying in looks like gather-and-transfer. Sharing data makes this worse.

## 8. Pattern performance

`GET /api/evaluation/patterns` asks two separate questions for each planted pattern:
1. **Detection:** was a participating account flagged at all (recall)?
2. **Identification:** did a flagged participant's reason codes name this pattern
   (`pattern_reason_rate`)?

An account can be caught for the wrong reason, and that still counts as detected. Accounts
in two patterns appear under both. Global metrics count them once; there are 3 in the
default data. A pattern with no participants returns `null` metrics.

Default dataset, threshold 70, flagged participants (single-bank → shared):

| Pattern | Participants | Single-bank | Shared | Recall change |
|---|---|---|---|---|
| GAT gather and transfer | 22 | 5 | 12 | +31.8 pp |
| CAL circular layering | 19 | 1 | 5 | +21.1 pp |
| CBL cross-bank layering | 19 | 0 | 2 | +10.5 pp |
| AEV abnormal velocity | 11 | 2 | 2 | 0 |
| DMR dormant reactivation | 13 | 0 | 0 | 0 |
| RBF rapid burst fan-out | 19 | 0 | 0 | 0 |

- Sharing helps the network patterns (GAT, CAL, CBL), where the evidence crosses banks.
- It does not help the single-account behaviour patterns (AEV, DMR).
- RBF is not caught at 70 in either view.

## 9. Ring evaluation

`GET /api/evaluation/rings` evaluates each planted ring (`GAT-01`, `CBL-03`, …) at two levels.

**Member level, which depends on the threshold:**
- `FULLY_FLAGGED`, `PARTIALLY_FLAGGED`, `MISSED`
- coverage = flagged members / members

**Structure level, which does not depend on the threshold.** It compares the ring with
Phase 2's detected suspicious clusters, using their high-scoring (≥ 50) members:
- `identified_together`: at least 2 members and at least half the ring sit in one detected
  suspicious cluster.
- `structurally_matched`: the ring is matched to a detected cluster with Jaccard
  |ring ∩ cluster| / |ring ∪ cluster| ≥ 0.5.
  - Matching is **one-to-one** (Hungarian algorithm), so one cluster can never verify two
    rings.
  - The 0.5 cut-off was fixed before looking at results, like the overlap rule commonly used
    in object detection.
  - These are the "verified rings".

In the single-bank view, each bank's clusters are **separate candidates**. A ring split over
three banks can only be matched by one bank's fragment, and fragments are never merged into
an imaginary combined cluster.

Default dataset, 23 planted rings:

| | Single-bank | Shared |
|---|---|---|
| Rings with ≥ 1 flagged member (threshold 70) | 6 | 10 |
| Fully flagged rings (threshold 70) | 0 | 0 |
| Rings with ≥ 1 flagged member (threshold 50) | 10 | 16 |
| Fully flagged rings (threshold 50) | 1 | 6 |
| Members identified together | 1 | 14 |
| Rings matched by a detected cluster (verified) | 1 of 2 clusters | 6 of 10 clusters |

Four of the 10 shared suspicious clusters match no planted ring. They are a reminder that a
detected cluster is not proof of a ring.

## 10. ROC and precision-recall curves

`GET /api/evaluation/curves` returns both curves for both views on the same accounts.
- They use continuous scores, not flags.
- Precision-recall baseline = mule prevalence (0.05 in the default data). ROC baseline =
  the diagonal.
- scikit-learn's infinite first threshold becomes `null`, so the JSON stays valid.
- With only one class present, the curves are empty and the AUC is `null`, with a reason.

## 11. Bank-wise performance

`GET /api/evaluation/banks` evaluates each bank's own accounts in both views.

Default dataset, threshold 70, mules caught (own bank → shared):
- BANK_A: 0 → 2 of 20
- BANK_B: 4 → 5 of 20
- BANK_C: 1 → 4 of 17
- BANK_D: 2 → 5 of 22
- BANK_E: 0 → 3 of 21

There are no false positives at any bank at 70.

## 12. Changes to the Overview and comparison APIs

New fields were added; no existing field was removed or renamed.

**`GET /api/overview`** (shared view, operational threshold):
- `precision`, `recall`, `f1_score`, `false_positive_count`, `false_negative_count`
- `rings_detected`: planted rings with at least one member flagged.
- `rings_missed`: planted rings with no member flagged.
- `verified_rings_detected`: planted rings matched by a detected suspicious cluster.
- `verified_rings_missed`, `planted_rings`, `evaluation_available`

`suspicious_clusters` is unchanged and remains a separate number.

**`GET /api/comparison/summary`:**
- `verified_additional_detections`: actual mules flagged only in the shared view.
- An `evaluation` block with headline metrics for both views.

Comparison statuses and scores still never use labels.

All of these are `null` when evaluation is not available.

## 13. Caching and performance

- **Cache:** results are cached in the existing in-process LRU cache.
  - Keys include the simulation, detection batch, run IDs and configuration version, plus a
    hash of the label table (`label_version`). Changed labels therefore never hit a stale
    entry.
  - The cache is cleared when a detection batch completes or a simulation is generated.
- **Storage:** no new tables and no migrations.

Measured with `python -m scripts.benchmark_evaluation` on the default dataset (Python
3.14.1, 8 logical CPUs, Windows 11; figures from one machine):

| Request | Median time |
|---|---|
| First summary after a cache clear | 187 ms |
| summary, threshold, sweep (101 points), comparison, rings, curves, banks (cached) | 22–38 ms |
| status (also looks for a validation simulation) | 66 ms |
| 101 slider requests, one after another | 2.7 s total |
| memory | 289 MiB → 293 MiB |

## 14. Testing

- **Known-answer unit tests** (`tests/test_evaluation_units.py`):
  - perfect, all-positive and all-negative predictions;
  - no mules, or no legitimate accounts;
  - 7 mules in 5,000 accounts;
  - threshold equal to a score, 0 and 100;
  - undefined metrics;
  - a sweep that agrees point by point and never flags more at higher thresholds;
  - duplicate, conflicting and multi-pattern labels;
  - one-to-one ring matching and the Jaccard boundary;
  - bank fragments kept separate;
  - a worse shared view reported as negative.
  
  Every metric is checked against scikit-learn.
- **API tests** (`tests/test_evaluation_api.py`) recompute expected values directly from the
  database. They also check:
  - views stay isolated and both are evaluated on the same accounts;
  - per-bank and per-type sums add up;
  - missing labels and missing bank runs are excluded, not treated as unflagged;
  - simulations from another seed or configuration are rejected for validation;
  - no labels leak;
  - the slider never touches detection;
  - the cache key changes when labels change;
  - a detection rerun gives identical results.
- Every Phase 1–3 test still passes. Four assertions in three earlier test files expected the
  Overview and comparison evaluation fields to stay `null`. They were updated to the new
  contract, and the Phase 3 label-flip test now leaves out only the new evaluation block.

## 15. Limitations

- **Synthetic labels.** The generator's patterns and parameters are invented, so these
  numbers measure the prototype against its own simulation, not against real fraud.
- **Pattern difficulty.** Mules also carry normal background activity, and some patterns
  (RBF, DMR) are rarely flagged. Recall depends heavily on the threshold.
- **Small numbers.** 100 mules and 23 rings mean one account moves recall by 1 pp. Treat
  small differences with care.
- **Validation.** It needs a second simulation with detection results (generate one with
  another seed). Without one, threshold suggestions are labelled in-sample.
- **Structural matching** depends on the Jaccard 0.5 cut-off and on Phase 2's community
  detection, which may merge several rings into one community.
- **No hard-negative labels.** The generator's hard-negative categories (such as legitimate
  dormant reactivations) are not stored, so false positives are broken down by account type
  only.
- **Batch evaluation.** It covers the latest completed detection run of the active
  simulation, served by one process.
