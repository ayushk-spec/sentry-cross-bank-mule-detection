"""Detection engines (Phase 2).

- feature_extractor: per-account features and behavioural fingerprints
- behaviour_engine: Isolation Forest anomaly score plus rule indicators
- graph_engine: transaction graph, Louvain communities, GAT/RBF/CAL/CBL patterns
- risk_scorer: combined 0-100 score, risk bands, suspicious clusters
- reason_codes: explainable reasons built from the calculated evidence

Contract: every engine takes a ScopeInput built by
app.services.data_access.build_detection_scope(). It holds only the transactions visible
in one scope (the shared view or one bank), keyed by pseudonymous IDs. Because of that,
the same engine code runs on a single bank's view and on the shared view.

Engines must never read the ground_truth table, labels, pattern or ring IDs, the mule
percentage or the generator seed. Only the evaluation service (later phase) may read
ground truth. tests/test_detection_api.py checks this by parsing the engine code.
"""

from typing import Protocol


from app.engines.feature_extractor import FeatureSet, ScopeInput


class DetectionEngine(Protocol):
    def run(self, scope: ScopeInput, features: FeatureSet | None = None):
        """Return a result whose .scores DataFrame has one row per scored node."""
        ...


__all__ = ["DetectionEngine", "FeatureSet", "ScopeInput"]
