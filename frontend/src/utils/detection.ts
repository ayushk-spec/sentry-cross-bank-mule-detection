import type { DetectionLevel, DetectionScope, HeatmapAccount } from '../types/detection';
import type { Pattern } from '../types/fin06';
import { number, PATTERNS } from './format';

export type DisplayRisk = 'normal' | 'watch' | 'high';
export const RISK_TITLES: Record<DisplayRisk, string> = { normal: 'Normal', watch: 'Low risk', high: 'High risk' };

export function displayRisk(score: number, threshold: number): DisplayRisk {
  if (score >= threshold) return 'high';
  return score < 25 ? 'normal' : 'watch';
}

export function riskTone(score: number, threshold: number, level?: DetectionLevel | null) {
  const band = displayRisk(score, threshold);
  return band === 'high' && level === 'critical' ? 'critical' : band;
}

export const label = (value: string) => value.replaceAll('_', ' ').replace(/\b\w/g, (letter) => letter.toUpperCase());
export const scoreText = (value: number | null | undefined) => value == null ? '—' : number.format(value);
export function titleForReason(code: string | null) {
  if (!code) return '—';
  return Object.hasOwn(PATTERNS, code) ? PATTERNS[code as Pattern] : label(code.toLowerCase());
}
export const numeric = (value: unknown) => typeof value === 'number' && Number.isFinite(value) ? value : null;

export function scopeParams(scope: Pick<DetectionScope, 'simulationId' | 'mode' | 'bankId'>) {
  const params = new URLSearchParams({ simulation: scope.simulationId });
  if (scope.mode === 'single_bank') { params.set('mode', scope.mode); params.set('bank', scope.bankId); }
  return params;
}

export function accountPath(id: string, scope: DetectionScope) {
  return `/investigation/${encodeURIComponent(id)}?${scopeParams(scope)}`;
}

export function transactionCount(features: Record<string, unknown>) {
  const incoming = numeric(features.in_count);
  const outgoing = numeric(features.out_count);
  return incoming == null || outgoing == null ? null : incoming + outgoing;
}

export function riskCellLabel(account: HeatmapAccount, bank: string) {
  return `${account.account_id}, ${bank}, ${label(account.risk_level)} risk, ${scoreText(account.combined_score)} out of 100`;
}
