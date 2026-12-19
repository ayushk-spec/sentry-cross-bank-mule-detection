import type { Pattern, SimulationConfig } from '../types/fin06';

type NumericField = Exclude<keyof SimulationConfig, 'enabled_patterns'>;

export const SIMULATION_FIELDS: {
  key: NumericField;
  label: string;
  defaults: number;
  min: number;
  max: number;
  step?: number | 'any';
  unit?: string;
}[] = [
  { key: 'seed', label: 'Random seed', defaults: 42, min: 0, max: 4294967295 },
  { key: 'bank_count', label: 'Number of banks', defaults: 5, min: 2, max: 20 },
  { key: 'account_count', label: 'Total accounts', defaults: 2000, min: 20, max: 50000 },
  { key: 'transaction_count', label: 'Total transactions', defaults: 30000, min: 100, max: 500000 },
  { key: 'mule_percentage', label: 'Mule percentage', defaults: 5, min: 0, max: 50, step: 'any', unit: '%' },
  { key: 'simulation_days', label: 'Simulation period', defaults: 90, min: 30, max: 730, unit: 'days' },
];

/** Smallest ring the generator plants per pattern (backend app/generator/mule_patterns.py MIN_RING). */
export const MIN_RING: Record<Pattern, number> = { GAT: 4, DMR: 3, RBF: 5, CAL: 3, AEV: 2, CBL: 3 };

/** Explains a setting the generator would reject, or returns undefined when it can build the dataset. */
export function configProblem(config: SimulationConfig): string | undefined {
  const accounts = config.account_count;
  const mules = Math.round((accounts * config.mule_percentage) / 100);
  const needed = config.enabled_patterns.reduce((sum, code) => sum + MIN_RING[code], 0);
  if (!Number.isFinite(mules) || !Number.isFinite(accounts) || accounts <= 0) return undefined;
  if (mules > 0 && !config.enabled_patterns.length) return 'Select at least one fraud pattern, or set the mule percentage to 0.';
  if (mules === 0 && config.enabled_patterns.length) return 'This mule percentage gives 0 mule accounts. Raise it, or clear the fraud patterns.';
  if (mules < needed) {
    const percent = Math.ceil((needed / accounts) * 1000) / 10;
    return percent <= 50
      ? `${mules} mule accounts are too few: the selected patterns need at least ${needed}. Set the mule percentage to ${percent}% or more, or select fewer patterns.`
      : `${mules} mule accounts are too few: the selected patterns need at least ${needed}. Add accounts or select fewer patterns.`;
  }
  if (config.transaction_count < accounts - mules) return `Use at least ${(accounts - mules).toLocaleString('en-IN')} transactions: one for each legitimate account.`;
  return undefined;
}

export const DEFAULT_CONFIG: SimulationConfig = {
  seed: 42,
  bank_count: 5,
  account_count: 2000,
  transaction_count: 30000,
  mule_percentage: 5,
  simulation_days: 90,
  enabled_patterns: ['GAT', 'DMR', 'RBF', 'CAL', 'AEV', 'CBL'] satisfies Pattern[],
};
