"""Engine A: behavioural detection.

Looks at each account's own history (features from feature_extractor) and produces:
- an Isolation Forest anomaly score (unsupervised, fitted per visibility scope)
- rule indicators for specific behaviours (0-1 each)
- behaviour_score (0-100) = 100 * min(1, sum(weight * indicator))

Indicators
  pass_through          share of outgoing value that forwarded what arrived in the last 48 h
  activity_surge        largest jump of a recent 7-day rate over the account's own prior baseline
  dormant_reactivation  long idle gap followed by a burst of activity
  velocity              most transactions on one day
  shared_device         the account's device also initiates transfers for other accounts
  location_spread       most distinct locations used on one day
  anomaly               Isolation Forest anomaly score, bounded to 0-1

The anomaly score is a relative unusualness measure, not a probability of fraud.
"""

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from app.engines.detection_config import DEFAULT_CONFIG, DetectionConfig
from app.engines.feature_extractor import FeatureSet, ScopeInput, extract_features

# Numerical, observable features only. No identifiers, no labels.
IF_FEATURES = [
    "in_count", "out_count", "in_value", "out_value", "avg_amount", "median_amount",
    "amount_cv", "tx_per_day", "unique_senders", "unique_receivers", "connected_banks",
    "account_age_days", "max_gap_days", "flow_ratio", "retention_ratio",
    "holding_hours_median", "forward_share", "max_daily_transactions", "distinct_devices",
    "distinct_locations", "shared_device_accounts", "burst_ratio",
]
LOG_FEATURES = {
    "in_count", "out_count", "in_value", "out_value", "avg_amount", "median_amount",
    "tx_per_day", "unique_senders", "unique_receivers", "account_age_days", "max_gap_days",
    "holding_hours_median", "max_daily_transactions", "burst_ratio",
}
INDICATORS = [
    "anomaly", "pass_through", "activity_surge", "dormant_reactivation", "velocity",
    "shared_device", "location_spread",
]


@dataclass
class BehaviourResult:
    scores: pd.DataFrame  # per node: behaviour_score, anomaly_score, ind_*, contrib_*
    feature_set: FeatureSet
    model: dict = field(default_factory=dict)


def _matrix(features: pd.DataFrame) -> np.ndarray:
    x = features[IF_FEATURES].astype(float).copy()
    for col in LOG_FEATURES:
        x[col] = np.log1p(x[col].clip(lower=0))
    x = x.replace([np.inf, -np.inf], np.nan)
    medians = x.median().fillna(0)
    return x.fillna(medians).to_numpy()


def anomaly_scores(features: pd.DataFrame, cfg: DetectionConfig) -> tuple[pd.Series, dict]:
    """Bounded 0-1 anomaly score per node. Accounts without transactions get 0
    (no evidence) and are excluded from fitting."""
    out = pd.Series(0.0, index=features.index)
    active = features.index[~features["no_transactions"].astype(bool)]
    ic = cfg.isolation_forest
    if len(active) == 0:
        return out, {"method": "none", "fitted_accounts": 0}
    x = _matrix(features.loc[active])
    if len(active) >= ic.min_accounts:
        model = IsolationForest(
            n_estimators=ic.n_estimators,
            max_samples=ic.max_samples,
            random_state=ic.random_state,
            contamination="auto",
        )
        model.fit(x)
        raw = -model.score_samples(x)  # paper anomaly score a in (0, 1]; ~0.5 is ordinary
        bounded = np.clip((raw - ic.score_low) / (ic.score_high - ic.score_low), 0, 1)
        info = {"method": "isolation_forest", "fitted_accounts": int(len(active)),
                "n_estimators": ic.n_estimators, "random_state": ic.random_state}
    else:
        # Fallback for tiny scopes: robust z-scores (median / MAD), mean of the 3 largest.
        med = np.median(x, axis=0)
        mad = np.median(np.abs(x - med), axis=0) * 1.4826 + 1e-9
        z = np.sort(np.abs(x - med) / mad, axis=1)[:, -3:].mean(axis=1)
        raw = z
        bounded = np.clip((z - 2) / 4, 0, 1)
        info = {"method": "robust_zscore_fallback", "fitted_accounts": int(len(active))}
    out.loc[active] = bounded
    info["raw_min"] = float(np.min(raw))
    info["raw_max"] = float(np.max(raw))
    return out, info


def indicators(f: pd.DataFrame, cfg: DetectionConfig) -> pd.DataFrame:
    p = cfg.patterns
    ind = pd.DataFrame(index=f.index)
    ind["pass_through"] = ((f["forward_share"].fillna(0) - 0.2) / 0.5).clip(0, 1)
    burst = f["burst_ratio"].where(f["history_sufficient"].astype(bool))
    with np.errstate(divide="ignore", invalid="ignore"):
        surge = (np.log2(burst) - 1) / 3
    ind["activity_surge"] = surge.clip(0, 1).fillna(0)
    gap = ((f["max_gap_days"] - p.dormant_min_gap_days) / 30).clip(0, 1)
    after = ((f["after_gap_transactions"] - 2) / 6).clip(0, 1)
    ind["dormant_reactivation"] = (gap * after).fillna(0)
    ind["velocity"] = ((f["max_daily_transactions"] - 10) / 20).clip(0, 1)
    ind["shared_device"] = (f["shared_device_accounts"] / 2).clip(0, 1)
    ind["location_spread"] = ((f["max_daily_locations"] - 2) / 2).clip(0, 1)
    return ind


class BehaviourEngine:
    name = "behaviour"

    def __init__(self, config: DetectionConfig = DEFAULT_CONFIG):
        self.config = config

    def run(self, scope: ScopeInput, feature_set: FeatureSet | None = None) -> BehaviourResult:
        cfg = self.config
        fs = feature_set or extract_features(scope, cfg)
        f = fs.features
        ind = indicators(f, cfg)
        anomaly, model_info = anomaly_scores(f, cfg)
        ind.insert(0, "anomaly", anomaly)
        weights = {name: getattr(cfg.behaviour, name) for name in INDICATORS}
        raw = pd.DataFrame({name: ind[name] * w for name, w in weights.items()})
        total = raw.sum(axis=1)
        scale = np.where(total > 1, 1 / total.where(total > 0, 1), 1.0)  # cap at 100, keep shares
        scores = pd.DataFrame(index=f.index)
        scores["behaviour_score"] = (100 * np.minimum(total, 1)).round(2)
        scores["anomaly_score"] = (100 * anomaly).round(2)
        for name in INDICATORS:
            scores[f"ind_{name}"] = ind[name].round(4)
            scores[f"contrib_{name}"] = (100 * raw[name] * scale).round(2)
        return BehaviourResult(scores=scores, feature_set=fs, model=model_info)
