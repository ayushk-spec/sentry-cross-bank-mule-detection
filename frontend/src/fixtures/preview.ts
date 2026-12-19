import { DEFAULT_CONFIG } from '../services/simulationConfig';
import type { Account, ActivityPoint, Bank, Edge, Evaluation, Neighbourhood, Pattern, RiskLevel, Scope, Simulation, SimulationConfig, Stats } from '../types/fin06';

let config = DEFAULT_CONFIG;
let revision = 0;
const bankNames = ['Aster Bank', 'Cedar Bank', 'Northline', 'Pine Bank', 'Vale Bank', 'Linden Bank', 'Westhaven', 'Orchard Bank', 'Grove Bank', 'Fenn Bank'];
const reasonOrder: Pattern[] = ['CBL', 'RBF', 'CAL', 'GAT', 'AEV', 'DMR'];
const examples: Record<Pattern, string[]> = {
  CBL: ['Successive transfers through three banks', 'Funds forwarded shortly after receipt'],
  RBF: ['Multiple outgoing transfers in a short window'],
  CAL: ['Funds returned to an earlier account in the path'],
  GAT: ['Several incoming transfers consolidated into one payment'],
  AEV: ['Transfer frequency exceeded the account baseline'],
  DMR: ['New transfer activity after an extended idle period'],
};

function riskLevel(risk: number): RiskLevel {
  if (risk >= 90) return 'critical';
  if (risk >= 70) return 'high';
  if (risk >= 45) return 'medium';
  return 'low';
}

export function current(): Simulation {
  return { id: `preview-${revision}`, seed: config.seed, bankCount: config.bank_count, days: config.simulation_days };
}

export function generate(next: SimulationConfig) {
  config = { ...next, enabled_patterns: [...next.enabled_patterns] };
  revision += 1;
  return current();
}

export function banks(): Bank[] {
  return bankNames.slice(0, config.bank_count).map((name, index) => ({
    id: `preview-bank-${index}`,
    name,
    accountCount: Math.floor(config.account_count / config.bank_count) + Number(index < config.account_count % config.bank_count),
  }));
}

export function accounts(scope: Scope): Account[] {
  const list = banks();
  const availableReasons = reasonOrder.filter((code) => config.enabled_patterns.includes(code));
  if (availableReasons.length === 0 || config.mule_percentage === 0) return [];
  const count = Math.min(96, Math.round(config.account_count * config.mule_percentage * 0.64 / 100));
  const featuredScores = [98, 96, 94, 91, 87, 84, 81, 76];
  return Array.from({ length: count }, (_, index): Account => {
    const risk = featuredScores[index] ?? (index < 21 ? 70 - (index - 8) : 17 + ((index * 23 + config.seed) % 43));
    const bank = list[index % list.length];
    const reason = availableReasons[index % availableReasons.length];
    const token = ((config.seed * 113173 + index * 95443) % 0xFFFFFF).toString(16).padStart(6, '0').toUpperCase();
    return {
      id: scope.mode === 'shared' ? `PSN-${token}` : `AC${String(4839170000 + index * 383 + config.seed).slice(-10)}`,
      bankId: bank.id,
      bank: bank.name,
      risk,
      riskLevel: riskLevel(risk),
      reason,
      factors: examples[reason],
      cluster: risk >= 55 ? `R-${String(7 + (index % 9)).padStart(3, '0')}` : undefined,
      type: index % 9 === 2 ? 'merchant' : 'individual',
      transactionCount: 18 + ((config.seed + index * 11) % 62),
      flagged: risk >= 60,
    };
  }).filter((account) => scope.mode === 'shared' || account.bankId === scope.bankId);
}

export function stats(scope: Scope): Stats {
  const list = accounts(scope).filter((account) => account.flagged);
  const bank = banks().find(({ id }) => id === scope.bankId);
  const single = scope.mode === 'single_bank';
  return {
    transactions: single ? Math.round(config.transaction_count / config.bank_count * 1.31) : config.transaction_count,
    accounts: single ? bank?.accountCount ?? 0 : config.account_count,
    flagged: list.length,
    rings: new Set(list.map((account) => account.cluster).filter(Boolean)).size,
    precision: list.length ? (single ? 87.3 : 94.2) : null,
    recall: list.length ? (single ? 61.4 : 86.8) : null,
  };
}

export function activity(): ActivityPoint[] {
  const shape = [20, 30, 24, 38, 34, 46, 29, 31, 49, 41, 55, 48, 61, 58, 67, 54, 63, 71, 66, 82, 72, 97, 78, 87];
  const total = shape.reduce((sum, point) => sum + point, 0);
  return shape.map((point, index) => ({ date: `Preview period ${index + 1}`, count: Math.round(point / total * config.transaction_count) }));
}

export function evaluation(): Evaluation | null {
  return config.enabled_patterns.length && config.mule_percentage ? { single: 61.4, shared: 86.8 } : null;
}

export function neighbourhood(scope: Scope, account: Account): Neighbourhood {
  const registry = accounts(scope).filter((item) => item.id !== account.id);
  const others = [registry[1], registry[2], registry[24], registry[3], registry[32], registry[10], registry[40], registry[53], registry[35]]
    .filter((item): item is Account => Boolean(item));
  const nodes = [account, ...others];
  const links: [number, number, number][] = [
    [1, 0, 1], [0, 2, 2], [3, 0, 3], [0, 4, 1], [5, 0, 5], [0, 6, 4], [7, 0, 3], [0, 8, 2], [9, 0, 3],
    [1, 2, 5], [2, 6, 4], [3, 7, 4], [4, 8, 8], [9, 5, 5], [5, 3, 8], [6, 8, 9],
  ];
  const edges = links.flatMap(([from, to, weight], index): Edge[] => {
    const source = nodes[from];
    const target = nodes[to];
    if (!source || !target) return [];
    const id = `${source.id}:${target.id}`;
    const amountPaise = Math.round(3900000 / weight + ((index * 923) % 30000));
    return [{ id, source: source.id, target: target.id, amountPaise, crossBank: source.bankId !== target.bankId,
      transfers: [{ id: `PREVIEW-TX-${String(index + 1).padStart(3, '0')}`, amountPaise, date: '2026-02-13T10:42:00', channel: 'Preview transfer' }],
    }];
  });
  return { centre: account, nodes, edges, sampledTransactions: edges.length, totalTransactions: edges.length };
}
