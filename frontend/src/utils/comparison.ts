import type { ComparisonStatus, ComparisonDepth } from '../types/comparison';
import type { DetectionLevel } from '../types/detection';
import { riskTone } from './detection';
import { number } from './format';

export const STATUS_LABELS: Record<ComparisonStatus, string> = {
  NEWLY_FLAGGED: 'Newly flagged',
  FLAGGED_IN_BOTH: 'Flagged in both',
  NO_LONGER_FLAGGED: 'No longer flagged',
  UNFLAGGED_IN_BOTH: 'Unflagged in both',
  INSUFFICIENT_DATA: 'Insufficient data',
};

export const STATUS_TABS: { value: '' | ComparisonStatus; label: string }[] = [
  { value: '', label: 'All accounts' },
  { value: 'NEWLY_FLAGGED', label: 'Newly flagged' },
  { value: 'FLAGGED_IN_BOTH', label: 'Flagged in both' },
  { value: 'NO_LONGER_FLAGGED', label: 'No longer flagged' },
  { value: 'UNFLAGGED_IN_BOTH', label: 'Unflagged in both' },
];

export const isStatus = (value: string | null): value is ComparisonStatus => value != null && Object.hasOwn(STATUS_LABELS, value);

export const statusClass = (status: ComparisonStatus | null | undefined) => `status-${(status ?? 'INSUFFICIENT_DATA').toLowerCase().replaceAll('_', '-')}`;

const signedFormat = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 2, signDisplay: 'exceptZero' });
const oneDecimal = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 1, signDisplay: 'exceptZero' });
const ratioFormat = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 1 });

/** Signed difference with a true minus sign, or an em dash when unavailable. */
export function signed(value: number | null | undefined, digits: 'two' | 'one' = 'two') {
  if (value == null || !Number.isFinite(value)) return '—';
  return (digits === 'one' ? oneDecimal : signedFormat).format(value).replace('-', '−');
}

export const signedCount = (value: number | null | undefined) => value == null ? '—' : signed(value);
export const points = (value: number | null | undefined) => value == null ? '—' : `${signed(value)} pts`;
export const percentagePoints = (value: number | null | undefined) => value == null ? '—' : `${signed(value, 'one')} pp`;
export const ratioPercent = (value: number | null | undefined) => value == null ? '—' : `${ratioFormat.format(value * 100)}%`;
export const count = (value: number | null | undefined) => value == null ? '—' : number.format(value);

export function changeDirection(value: number | null | undefined) {
  if (value == null || value === 0) return 'flat';
  return value > 0 ? 'up' : 'down';
}

/** Colour tone for a scored node, or `unscored` for external counterparties. */
export function nodeTone(score: number | null | undefined, threshold: number, level?: DetectionLevel | null) {
  return score == null ? 'unscored' : riskTone(score, threshold, level);
}

export const RISK_LEVEL_LABELS: Record<DetectionLevel, string> = {
  low: 'Low', medium: 'Medium', elevated: 'Elevated', high: 'High', critical: 'Critical',
};

export const levelLabel = (level: DetectionLevel | null | undefined) => level ? RISK_LEVEL_LABELS[level] : 'Unscored';

export const parseDepth = (value: string | null): ComparisonDepth => value === '1' ? 1 : value === '3' ? 3 : 2;

export function comparisonPath(accountId: string, simulationId?: string, bankId?: string) {
  const params = new URLSearchParams();
  if (simulationId) params.set('simulation', simulationId);
  params.set('accountId', accountId);
  if (bankId) params.set('bankId', bankId);
  return `/comparison?${params}`;
}

export const ACCOUNT_TYPE_LABELS: Record<string, string> = {
  individual: 'Individual', merchant: 'Merchant', payroll: 'Payroll', remittance: 'Remittance',
};

export const accountTypeLabel = (type: string | null | undefined) => type ? ACCOUNT_TYPE_LABELS[type] ?? type : 'Not visible';

/** Risk colours for graph canvases, which need literal values rather than CSS variables. */
export const RISK_COLORS = { normal: '#22c55e', watch: '#facc15', high: '#ef4444', critical: '#b91c1c', unscored: '#a3a3a3' } as const;

const compactRupees = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', notation: 'compact', maximumFractionDigits: 1 });
/** Short rupee amount for tight layouts; API amounts are integer paise. */
export const formatCompactRupees = (paise: number) => compactRupees.format(paise / 100);
