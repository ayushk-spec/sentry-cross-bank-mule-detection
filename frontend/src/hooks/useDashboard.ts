import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, apiConfigured, ApiError } from '../services/api';
import type { Account, Bank, Scope } from '../types/fin06';

export const designPreview = import.meta.env.DEV && import.meta.env.VITE_USE_MOCK_DATA === 'true';
const fixtures = designPreview ? import('../fixtures/preview') : null;

const HEALTH = ['health'] as const;
const CURRENT = ['simulation', 'current'] as const;
const DATA = ['simulation-data'] as const;
export const simulationDataKey = (simulationId: string | undefined) => [...DATA, simulationId] as const;

export function useHealth() {
  return useQuery({ queryKey: HEALTH, queryFn: ({ signal }) => api.health(signal), enabled: apiConfigured && !designPreview,
    refetchInterval: 30_000 });
}

export function useSimulation(paused: boolean) {
  return useQuery({
    queryKey: CURRENT,
    queryFn: async ({ signal }) => fixtures ? (await fixtures).current() : api.current(signal),
    enabled: (apiConfigured || designPreview) && !paused,
    refetchInterval: designPreview ? false : 30_000,
  });
}

export function useBanks(simulationId: string | undefined, paused: boolean) {
  return useQuery({
    queryKey: [...DATA, simulationId, 'banks'],
    queryFn: async ({ signal }) => fixtures ? (await fixtures).banks() : api.banks(signal),
    enabled: Boolean(simulationId) && !paused,
  });
}

export function useOverview(scope: Scope, banks: Bank[], paused: boolean) {
  const canRead = Boolean(scope.simulationId && (scope.mode === 'shared' || scope.bankId)) && !paused;
  const key = [...DATA, scope.simulationId, scope.mode, scope.bankId];
  const stats = useQuery({ queryKey: [...key, 'overview'],
    queryFn: async ({ signal }) => fixtures ? (await fixtures).stats(scope) : api.stats(scope, banks, signal), enabled: canRead });
  const activity = useQuery({ queryKey: [...key, 'activity'],
    queryFn: async ({ signal }) => fixtures ? (await fixtures).activity() : api.activity(scope, signal),
    enabled: canRead && scope.mode === 'shared' });
  const risk = useQuery({ queryKey: [...key, 'preview-risk'], queryFn: async () => (await fixtures)?.accounts(scope) ?? [],
    enabled: canRead && designPreview });
  const evaluation = useQuery({ queryKey: [...DATA, scope.simulationId, 'preview-evaluation'],
    queryFn: async () => (await fixtures)?.evaluation() ?? null, enabled: canRead && designPreview });

  return { stats, activity, risk, evaluation };
}

export function useLookup(scope: Scope, text: string | null, paused: boolean) {
  return useQuery({
    queryKey: [...DATA, scope.simulationId, scope.mode, scope.bankId, 'lookup', text],
    queryFn: async ({ signal }) => {
      const query = text?.trim() ?? '';
      if (!fixtures) return api.search(scope, query, signal);
      return (await fixtures).accounts(scope).filter((item) => item.id.toLowerCase().includes(query.toLowerCase())).slice(0, 8);
    },
    enabled: !paused && text !== null && Boolean(scope.simulationId && (scope.mode === 'shared' || scope.bankId)),
  });
}

export function useNeighbourhood(scope: Scope, banks: Bank[], account: Account | undefined, paused: boolean) {
  const details = useQuery({
    queryKey: [...DATA, scope.simulationId, scope.mode, scope.bankId, 'detail', account?.id],
    queryFn: ({ signal }) => account ? api.detail(scope, account, signal) : Promise.resolve(undefined),
    enabled: !designPreview && !paused && Boolean(account && scope.mode === 'single_bank' && scope.bankId === account.bankId),
  });
  const graph = useQuery({
    queryKey: [...DATA, scope.simulationId, scope.mode, scope.bankId, 'neighbourhood', account?.id],
    queryFn: async ({ signal }) => {
      if (!account) throw new ApiError('Select an account first.');
      return fixtures ? (await fixtures).neighbourhood(scope, account) : api.neighbourhood(scope, account, banks, signal);
    },
    enabled: Boolean(account && scope.simulationId) && !paused,
  });
  return { graph, transactionCount: details.data };
}

export function useGenerate() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (config: Parameters<typeof api.generate>[0]) => fixtures ? (await fixtures).generate(config) : api.generate(config),
    onMutate: async () => {
      await Promise.all([client.cancelQueries({ queryKey: DATA }), client.cancelQueries({ queryKey: CURRENT })]);
    },
    onSuccess: (simulation) => {
      client.removeQueries({ queryKey: DATA, predicate: (query) => query.queryKey[1] !== simulation.id });
      client.setQueryData(CURRENT, simulation);
      void client.invalidateQueries({ queryKey: HEALTH });
    },
  });
}
