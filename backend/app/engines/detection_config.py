"""Detection configuration: one object shared by every visibility scope.

All weights and cut-offs are prototype starting values chosen by reasoning about the
behaviour they describe. They are not fitted to the hidden labels and are not
scientifically validated.
"""

import hashlib
import json
from dataclasses import asdict, dataclass, field


@dataclass(frozen=True)
class WindowConfig:
    recent_days: int = 7  # latest window
    baseline_days: int = 60  # window immediately before it (no overlap)
    min_baseline_days: int = 14  # less history than this: "history_sufficient" = false
    burst_min_recent_transactions: int = 5
    rate_smoothing: float = 0.2  # transactions/day added to both rates before dividing


@dataclass(frozen=True)
class IsolationForestConfig:
    n_estimators: int = 200
    max_samples: int | str = "auto"
    random_state: int = 42
    min_accounts: int = 50  # fewer scored accounts: use the robust z-score fallback
    # bounded score: clip((a - low) / (high - low), 0, 1), a = paper anomaly score in (0, 1]
    score_low: float = 0.50
    score_high: float = 0.75


@dataclass(frozen=True)
class BehaviourWeights:
    """behaviour_score = 100 * min(1, sum(weight * indicator)). Indicators are 0-1."""

    anomaly: float = 0.25
    pass_through: float = 0.40
    activity_surge: float = 0.15
    dormant_reactivation: float = 0.30
    velocity: float = 0.10
    shared_device: float = 0.20
    location_spread: float = 0.10


@dataclass(frozen=True)
class GraphWeights:
    """graph_score = 100 * min(1, pattern * noisy_or(patterns) + context * neighbour_share)."""

    pattern: float = 0.85
    context: float = 0.30


@dataclass(frozen=True)
class PatternConfig:
    forward_window_hours: float = 48.0  # inflow window an outgoing transfer is compared with
    forward_ratio_low: float = 0.5  # outgoing / recent inflow counted as "forwarding"
    forward_ratio_high: float = 1.1
    fast_hold_hours: float = 6.0
    gather_window_hours: float = 48.0
    fanout_window_hours: float = 2.0
    fanout_funding_hours: float = 6.0
    relay_window_hours: float = 12.0
    relay_ratio_low: float = 0.6
    relay_ratio_high: float = 1.5
    cycle_max_length: int = 5
    cycle_max_hop_hours: float = 48.0
    cycle_min_amount_vs_median: float = 3.0
    cycle_enumeration_limit: int = 5000
    dormant_min_gap_days: float = 21.0
    reactivation_window_hours: float = 48.0


@dataclass(frozen=True)
class DetectionConfig:
    version: str = "phase2-v1"
    behaviour_weight: float = 0.5
    graph_weight: float = 0.5
    risk_bands: tuple = ((85, "critical"), (70, "high"), (50, "elevated"), (25, "medium"), (0, "low"))
    reason_min_strength: float = 0.4  # indicator strength needed to emit a reason code
    suspicious_member_score: float = 50.0  # account score counted as suspicious in a cluster
    suspicious_cluster_min_members: int = 2
    louvain_seed: int = 42
    louvain_resolution: float = 1.0
    windows: WindowConfig = field(default_factory=WindowConfig)
    isolation_forest: IsolationForestConfig = field(default_factory=IsolationForestConfig)
    behaviour: BehaviourWeights = field(default_factory=BehaviourWeights)
    graph: GraphWeights = field(default_factory=GraphWeights)
    patterns: PatternConfig = field(default_factory=PatternConfig)

    def fingerprint(self) -> str:
        """Short hash so stored runs say exactly which configuration produced them."""
        payload = json.dumps(asdict(self), sort_keys=True, default=str).encode()
        return f"{self.version}-{hashlib.sha256(payload).hexdigest()[:8]}"

    def risk_level(self, score: float) -> str:
        for floor, level in self.risk_bands:
            if score >= floor:
                return level
        return "low"


DEFAULT_CONFIG = DetectionConfig()
