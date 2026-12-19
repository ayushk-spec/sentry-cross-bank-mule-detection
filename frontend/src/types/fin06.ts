export type Visibility = 'shared' | 'single_bank';
export type RiskLevel = 'low' | 'medium' | 'high' | 'critical';
export type Pattern = 'GAT' | 'DMR' | 'RBF' | 'CAL' | 'AEV' | 'CBL';

export interface SimulationConfig {
  seed: number;
  bank_count: number;
  account_count: number;
  transaction_count: number;
  mule_percentage: number;
  simulation_days: number;
  enabled_patterns: Pattern[];
}

export interface Simulation {
  id: string;
  seed: number;
  bankCount: number;
  days: number;
}

export interface Bank {
  id: string;
  name: string;
  accountCount: number;
}

export interface Scope {
  simulationId: string;
  mode: Visibility;
  bankId: string;
}

export interface Account {
  id: string;
  bankId: string;
  bank: string;
  type?: string;
  risk?: number;
  riskLevel?: RiskLevel;
  reason?: Pattern;
  factors?: string[];
  cluster?: string;
  transactionCount?: number;
  flagged?: boolean;
}

export interface ActivityPoint {
  date: string;
  count: number;
}

export interface Stats {
  transactions: number;
  accounts: number;
  flagged: number | null;
  rings: number | null;
  precision: number | null;
  recall: number | null;
}

export interface Evaluation {
  single: number;
  shared: number;
}

export interface Transfer {
  id: string;
  date: string;
  channel: string;
  amountPaise: number;
}

export interface Edge {
  id: string;
  source: string;
  target: string;
  crossBank: boolean;
  amountPaise: number;
  transfers: Transfer[];
}

export interface Neighbourhood {
  centre: Account;
  nodes: Account[];
  edges: Edge[];
  totalTransactions: number;
  sampledTransactions: number;
}
