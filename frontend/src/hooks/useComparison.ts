import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { useCallback, useMemo } from 'react';
import { useLocation, useSearchParams } from 'react-router';
import { apiConfigured, comparisonApi, type ComparisonAccountQuery } from '../services/api';
import type { ComparisonContext, ComparisonDepth, HighlightType } from '../types/comparison';
import type { DetectionScope } from '../types/detection';
import { parseDepth } from '../utils/comparison';
import { designPreview, simulationDataKey, useBanks, useSimulation } from './useDashboard';
import { useDetectionAccount } from './useDetection';

const comparisonKey = (context?: ComparisonContext) =>
  [...simulationDataKey(context?.simulationId), 'comparison', context?.batchId, context?.sharedRunId, context?.threshold] as const;

/** Active simulation, comparison readiness and URL state for the Cross-Bank Comparison page. */
export function useComparisonWorkspace() {
  const [params, setParams] = useSearchParams();
  const { state } = useLocation();
  const simulation = useSimulation(false);
  const id = simulation.data?.id;
  const requested = params.get('simulation');
  const outdated = Boolean(requested && id && requested !== id);
  const status = useQuery({
    queryKey: [...simulationDataKey(id), 'comparison-status'],
    queryFn: ({ signal }) => comparisonApi.status(id!, signal),
    enabled: Boolean(id && apiConfigured && !designPreview && !outdated),
    staleTime: 0,
    refetchInterval: (query) => query.state.status === 'error' ? false
      : query.state.data?.comparison_available && !query.state.data.newer_detection_in_progress ? 20_000 : 2_000,
  });
  const bankQuery = useBanks(outdated ? undefined : id, false);
  const banks = useMemo(() => bankQuery.data ?? [], [bankQuery.data]);
  const data = status.data;

  const context = useMemo<ComparisonContext | undefined>(() => {
    if (!id || outdated || !data?.comparison_available || !data.results_batch_id || !data.shared_run?.run_id) return undefined;
    const bankRunIds = Object.fromEntries(data.bank_runs.flatMap((run) => run.bank_id && run.run_id && run.compatible ? [[run.bank_id, run.run_id]] : []));
    return { simulationId: id, batchId: data.results_batch_id, sharedRunId: data.shared_run.run_id, bankRunIds, threshold: data.threshold, readiness: data.readiness };
  }, [data, id, outdated]);

  const bankParam = params.get('bankId') ?? '';
  const bankId = banks.some((bank) => bank.id === bankParam) ? bankParam : '';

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

  return {
    simulation, status, bankQuery, banks, context, outdated, params, update, bankId,
    accountParam: params.get('accountId') ?? undefined,
    depth: parseDepth(params.get('depth')) as ComparisonDepth,
  } as const;
}

export function useComparisonSummary(context?: ComparisonContext, bankId?: string) {
  return useQuery({ queryKey: [...comparisonKey(context), 'summary', bankId], queryFn: ({ signal }) => comparisonApi.summary(context!, bankId || undefined, signal),
    enabled: Boolean(context), staleTime: 60_000 });
}

export function useComparisonAccounts(context: ComparisonContext | undefined, query: ComparisonAccountQuery) {
  return useQuery({ queryKey: [...comparisonKey(context), 'accounts', query], queryFn: ({ signal }) => comparisonApi.accounts(context!, query, signal),
    enabled: Boolean(context), staleTime: 60_000, placeholderData: keepPreviousData });
}

export function useAccountSearch(context: ComparisonContext | undefined, bankId: string, search: string) {
  const term = search.trim();
  return useQuery({ queryKey: [...comparisonKey(context), 'search', bankId, term],
    queryFn: ({ signal }) => comparisonApi.accounts(context!, { bankId: bankId || undefined, search: term, sort: 'shared_score_desc', pageSize: 8 }, signal),
    enabled: Boolean(context && term.length >= 2), staleTime: 60_000, placeholderData: keepPreviousData });
}

export function useComparisonDetail(context?: ComparisonContext, accountId?: string) {
  return useQuery({ queryKey: [...comparisonKey(context), 'account', accountId], queryFn: ({ signal }) => comparisonApi.account(context!, accountId!, signal),
    enabled: Boolean(context && accountId), staleTime: 120_000 });
}

export function useComparisonNetwork(context: ComparisonContext | undefined, accountId: string | undefined, depth: ComparisonDepth) {
  return useQuery({ queryKey: [...comparisonKey(context), 'network', accountId, depth], queryFn: ({ signal }) => comparisonApi.network(context!, accountId!, depth, signal),
    enabled: Boolean(context && accountId), staleTime: 120_000 });
}

export function useComparisonClusters(context?: ComparisonContext, bankId?: string) {
  return useQuery({ queryKey: [...comparisonKey(context), 'clusters', bankId], queryFn: ({ signal }) => comparisonApi.clusters(context!, bankId || undefined, signal),
    enabled: Boolean(context), staleTime: 120_000 });
}

export function useComparisonCluster(context?: ComparisonContext, clusterId?: string) {
  return useQuery({ queryKey: [...comparisonKey(context), 'cluster', clusterId], queryFn: ({ signal }) => comparisonApi.cluster(context!, clusterId!, signal),
    enabled: Boolean(context && clusterId), staleTime: 120_000 });
}

export function useBankComparison(context?: ComparisonContext) {
  return useQuery({ queryKey: [...comparisonKey(context), 'banks'], queryFn: ({ signal }) => comparisonApi.banks(context!, signal),
    enabled: Boolean(context), staleTime: 120_000 });
}

export function useComparisonEvaluation(context?: ComparisonContext, bankId?: string) {
  return useQuery({ queryKey: [...comparisonKey(context), 'evaluation', bankId], queryFn: ({ signal }) => comparisonApi.evaluation(context!, bankId || undefined, signal),
    enabled: Boolean(context), staleTime: 120_000 });
}

/** Highlight types in the order the page prefers them for its opening example. */
const DEMO_ORDER: HighlightType[] = ['newly_flagged', 'largest_graph_score_increase', 'most_new_connections', 'largest_risk_reduction', 'largest_risk_increase'];

export interface DemoAccount { accountId: string; reason: string }

/**
 * Picks an informative account from detection scores only (never ground truth): the backend highlights
 * for all banks, or the selected bank's own newly flagged and largest graph-score changes.
 */
export function useDemoAccount(context: ComparisonContext | undefined, bankId: string, enabled: boolean) {
  return useQuery({
    queryKey: [...comparisonKey(context), 'demo-account', bankId],
    enabled: Boolean(context) && enabled,
    staleTime: Infinity,
    queryFn: async ({ signal }): Promise<DemoAccount | null> => {
      if (!bankId) {
        const { items } = await comparisonApi.highlights(context!, signal);
        for (const type of DEMO_ORDER) {
          const hit = items.find((item) => item.type === type && item.account_id);
          if (hit?.account_id) return { accountId: hit.account_id, reason: hit.title };
        }
      } else {
        const newly = await comparisonApi.newlyFlagged(context!, bankId, 1, signal);
        if (newly.items[0]) return { accountId: newly.items[0].account_id, reason: 'Flagged only in the shared view' };
        const graph = await comparisonApi.accounts(context!, { bankId, sort: 'graph_delta_desc', pageSize: 1 }, signal);
        const top = graph.items[0];
        if (top && (top.graph_delta ?? 0) >= 1) return { accountId: top.account_id, reason: 'Largest graph-score increase at this bank' };
      }
      const any = await comparisonApi.accounts(context!, { bankId: bankId || undefined, sort: 'risk_delta_desc', pageSize: 1 }, signal);
      return any.items[0] ? { accountId: any.items[0].account_id, reason: 'Largest risk change with comparison data' } : null;
    },
  });
}

/** Phase 2 engine features for one account in its own bank's run and in the shared run. */
export function useEngineFeatures(context: ComparisonContext | undefined, accountId: string | undefined, bankId: string | undefined) {
  const base = context ? { simulationId: context.simulationId, batchId: context.batchId, threshold: context.threshold } : undefined;
  const sharedScope: DetectionScope | undefined = base && { ...base, runId: context!.sharedRunId, mode: 'shared', bankId: '' };
  const bankRun = bankId ? context?.bankRunIds[bankId] : undefined;
  const singleScope: DetectionScope | undefined = base && bankRun && bankId ? { ...base, runId: bankRun, mode: 'single_bank', bankId } : undefined;
  return { shared: useDetectionAccount(sharedScope, accountId), single: useDetectionAccount(singleScope, accountId) };
}
