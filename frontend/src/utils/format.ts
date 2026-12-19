import type { Pattern, RiskLevel } from '../types/fin06';

export const number = new Intl.NumberFormat('en-IN');
const percent = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 1 });
const rupees = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR' });
const simulationTime = new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Kolkata' });

export const formatPercent = (value: number) => `${percent.format(value)}%`;
export const formatRupees = (paise: number) => rupees.format(paise / 100);

export function formatSimulationTime(timestamp: string) {
  const date = new Date(/(?:Z|[+-]\d{2}:?\d{2})$/i.test(timestamp) ? timestamp : `${timestamp}+05:30`);
  return Number.isNaN(date.getTime()) ? '—' : `${simulationTime.format(date)} IST`;
}

export const PATTERNS: Record<Pattern, string> = {
  GAT: 'Gather and Transfer',
  DMR: 'Dormant Account Reactivation',
  RBF: 'Rapid Burst Fan-out',
  CAL: 'Circular Asset Layering',
  AEV: 'Abnormal Event Velocity',
  CBL: 'Cross-Bank Layering',
};

export const PATTERN_DESCRIPTIONS: Record<Pattern, string> = {
  GAT: 'Several incoming transfers are consolidated and forwarded.',
  DMR: 'An inactive account resumes activity and quickly forwards incoming funds.',
  RBF: 'Incoming funds are split across several outgoing transfers in a short period.',
  CAL: 'Funds move through a chain of accounts before returning to an earlier account.',
  AEV: 'A burst of transfers exceeds the normal activity of the account.',
  CBL: 'A series of linked transfers moves funds between accounts at different banks.',
};

export const RISK_LABELS: Record<RiskLevel, string> = {
  low: 'Low', medium: 'Medium', high: 'High', critical: 'Critical',
};

export function shortAccount(id: string) {
  return id.length > 17 ? `${id.slice(0, 8)}…${id.slice(-5)}` : id;
}
