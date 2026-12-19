import type { SweepPoint } from '../types/evaluation';
import { number } from './format';

export type MetricKey = 'precision' | 'recall' | 'f1_score' | 'accuracy' | 'false_positive_rate' | 'false_negative_rate';

const pct = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 1, minimumFractionDigits: 1 });
const pp = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 1, minimumFractionDigits: 1, signDisplay: 'exceptZero' });

/** 0-1 ratio as a percentage with one decimal; null stays unavailable, never zero. */
export const percent = (ratio: number | null | undefined) => ratio == null ? '—' : `${pct.format(ratio * 100)}%`;
/** Percentage-point difference between two ratios. */
export const ppDelta = (value: number | null | undefined) => value == null || !Number.isFinite(value) ? '—' : `${pp.format(value).replace('-', '−')} pp`;
export const signedInt = (value: number | null | undefined) => value == null ? '—' : value === 0 ? '0' : `${value > 0 ? '+' : '−'}${number.format(Math.abs(value))}`;
export const ratioDiffPp = (after: number | null | undefined, before: number | null | undefined) => after == null || before == null ? null : (after - before) * 100;

/** Which direction is better for each measure: higher precision is good, a higher false-positive rate is not. */
export const HIGHER_IS_BETTER: Record<MetricKey | 'detected' | 'missed' | 'false_positives' | 'rings' | 'flagged', boolean | null> = {
  precision: true, recall: true, f1_score: true, accuracy: true, false_positive_rate: false, false_negative_rate: false,
  detected: true, missed: false, false_positives: false, rings: true, flagged: null,
};

export function benefit(change: number | null | undefined, higherIsBetter: boolean | null): 'good' | 'bad' | 'flat' {
  if (change == null || Math.abs(change) < 1e-9 || higherIsBetter == null) return 'flat';
  return (change > 0) === higherIsBetter ? 'good' : 'bad';
}

/** Why a metric is undefined at a sweep point, derived from its confusion counts. */
export function undefinedReason(key: MetricKey, point: SweepPoint): string | undefined {
  const { true_positives: tp, false_positives: fp, false_negatives: fn, true_negatives: tn } = point;
  if (point[key] != null) return undefined;
  switch (key) {
    case 'precision': return tp + fp === 0 ? 'No accounts are flagged at this threshold (TP + FP = 0).' : 'Undefined for this population.';
    case 'recall': case 'false_negative_rate': return tp + fn === 0 ? 'No mule accounts in this population (TP + FN = 0).' : 'Undefined for this population.';
    case 'false_positive_rate': return fp + tn === 0 ? 'No legitimate accounts in this population (FP + TN = 0).' : 'Undefined for this population.';
    case 'f1_score': return 'F1 needs both precision and recall to be defined.';
    case 'accuracy': return 'No accounts were evaluated.';
  }
}

export const pointAt = (points: SweepPoint[] | undefined, threshold: number) =>
  points?.find((point) => Math.abs(point.threshold - threshold) < 1e-6);

export const METRIC_INFO: Record<MetricKey, { label: string; short: string; help: string }> = {
  precision: { label: 'Precision', short: 'Precision', help: 'Of all accounts flagged, how many were actually synthetic mule accounts? TP ÷ (TP + FP).' },
  recall: { label: 'Recall', short: 'Recall', help: 'Of all actual synthetic mule accounts, how many did the detector catch? TP ÷ (TP + FN).' },
  f1_score: { label: 'F1 Score', short: 'F1', help: 'The harmonic mean of precision and recall. It is high only when both are high.' },
  accuracy: { label: 'Accuracy', short: 'Accuracy', help: 'The percentage of all evaluated accounts that were classified correctly. About 95% of accounts are legitimate, so flagging nobody already scores highly: read it with precision and recall.' },
  false_positive_rate: { label: 'False Positive Rate', short: 'FPR', help: 'The percentage of legitimate accounts that were incorrectly flagged. FP ÷ (FP + TN). Lower is better.' },
  false_negative_rate: { label: 'False Negative Rate', short: 'FNR', help: 'The percentage of mule accounts that were missed. FN ÷ (TP + FN). Lower is better.' },
};

export const REASON_LABELS: Record<string, string> = {
  GAT: 'Gather and transfer', DMR: 'Dormant reactivation', RBF: 'Rapid burst fan-out', CAL: 'Circular layering', AEV: 'Abnormal velocity',
  CBL: 'Cross-bank layering', BEHAVIOUR_ANOMALY: 'Behaviour anomaly', NETWORK_CONTEXT: 'Network context', PASS_THROUGH: 'Pass-through',
  ACTIVITY_SURGE: 'Activity surge',
};
export const reasonLabel = (code: string) => REASON_LABELS[code] ?? code.replaceAll('_', ' ').toLowerCase().replace(/^./, (c) => c.toUpperCase());

export const VIEW_LABELS = { single_bank: 'Single-bank', shared: 'Shared view' } as const;

/** Chart colours for the dark panel (#101010). P/R/F1 are the validated categorical slots 1-3;
 * single-bank vs shared separate by lightness (grey vs mint cream), backed by legends and labels. */
export const CHART = {
  precision: '#338ced', recall: '#00a888', f1: '#9887ef',
  single: '#6e6e6e', shared: '#eff9f0',
  grid: '#262626', axis: '#3a3a3a', tick: '#a4a4a4', label: '#d6d6d6',
  good: '#22c55e', warning: '#facc15', negative: '#ef4444', critical: '#b91c1c',
} as const;
