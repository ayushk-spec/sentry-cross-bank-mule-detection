import { useCallback } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useLocation, useSearchParams } from 'react-router';
import { api, apiConfigured } from '../services/api';
import type { DetectionScope, DetectionState, NetworkDepth } from '../types/detection';
import { designPreview, simulationDataKey, useBanks, useSimulation } from './useDashboard';

const statusKey = (simulationId?: string) => [...simulationDataKey(simulationId), 'detection-status'] as const;
export const isProcessing = (status?: DetectionState) => status === 'queued' || status === 'running';

export function useDetectionStatus(simulationId?: string) {
  return useQuery({
    queryKey: statusKey(simulationId),
    queryFn: ({ signal }) => api.detectionStatus(simulationId!, signal),
    enabled: Boolean(simulationId && apiConfigured && !designPreview),
    staleTime: 0,
    refetchInterval: (query) => isProcessing(query.state.data?.status) ? 1500 : query.state.status === 'error' ? false : 20_000,
  });
}

export function useRunDetection(simulationId?: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => api.runDetection(simulationId!),
    onSuccess: () => client.invalidateQueries({ queryKey: statusKey(simulationId) }),
  });
}

export function detectionKey(scope?: DetectionScope) {
  return [...simulationDataKey(scope?.simulationId), 'detection', scope?.batchId, scope?.runId, scope?.mode, scope?.bankId, scope?.threshold] as const;
}

export function useAnalysisScope() {
  const [params, setParams] = useSearchParams();
  const { state } = useLocation();
  const simulation = useSimulation(false);
  const id = simulation.data?.id;
  const requested = params.get('simulation');
  const outdated = Boolean(requested && id && requested !== id);
  const status = useDetectionStatus(outdated ? undefined : id);
  const bankQuery = useBanks(outdated ? undefined : id, false);
  const banks = bankQuery.data ?? [];
  const mode = params.get('mode') === 'single_bank' ? 'single_bank' : 'shared';
  const bankId = mode === 'single_bank' ? params.get('bank') ?? banks[0]?.id ?? '' : '';
  const result = status.data?.available_modes.find((item) => item.visibility_mode === mode && item.bank_id === (bankId || null));
  const scope: DetectionScope | undefined = id && status.data?.results_batch_id && result && !outdated
    ? { simulationId: id, batchId: status.data.results_batch_id, runId: result.run_id, threshold: status.data.threshold, mode, bankId }
    : undefined;

  const update = useCallback((changes: Record<string, string | undefined>, replace = true) => {
    setParams((current) => {
      const next = new URLSearchParams(current);
      if (id) next.set('simulation', id);
      for (const [name, value] of Object.entries(changes)) {
        if (value) next.set(name, value);
        else next.delete(name);
      }
      return next;
    }, { replace, preventScrollReset: true, state });
  }, [id, setParams, state]);

  return { simulation, status, bankQuery, banks, mode, bankId, scope, params, update, outdated } as const;
}

export function useHeatmap(scope?: DetectionScope) {
  const key = detectionKey(scope);
  const heatmap = useQuery({ queryKey: [...key, 'heatmap'], queryFn: ({ signal }) => api.heatmap(scope!, signal), enabled: Boolean(scope), staleTime: 60_000 });
  const summary = useQuery({ queryKey: [...key, 'summary'], queryFn: ({ signal }) => api.detectionSummary(scope!, signal), enabled: Boolean(scope), staleTime: 60_000 });
  return { heatmap, summary };
}

export function useDetectionAccount(scope?: DetectionScope, accountId?: string) {
  return useQuery({ queryKey: [...detectionKey(scope), 'account', accountId], queryFn: ({ signal }) => api.detectionAccount(scope!, accountId!, signal),
    enabled: Boolean(scope && accountId), staleTime: 90_000 });
}

export function useInvestigation(scope: DetectionScope | undefined, id: string | undefined, depth: NetworkDepth) {
  const detail = useDetectionAccount(scope, id);
  const key = [...detectionKey(scope), 'investigation', id];
  const network = useQuery({ queryKey: [...key, 'network', depth], queryFn: ({ signal }) => api.detectionNetwork(scope!, id!, depth, signal),
    enabled: Boolean(scope && id && detail.data), staleTime: 60_000 });
  const fingerprint = useQuery({ queryKey: [...key, 'fingerprint'], queryFn: ({ signal }) => api.fingerprint(scope!, id!, signal),
    enabled: Boolean(scope && id && detail.data), staleTime: 90_000 });
  return { detail, network, fingerprint };
}
