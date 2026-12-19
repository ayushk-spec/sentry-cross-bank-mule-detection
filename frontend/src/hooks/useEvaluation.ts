import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { useLocation, useSearchParams } from 'react-router';
import { apiConfigured, evaluationApi } from '../services/api';
import type { EvaluationContext, EvaluationMode } from '../types/evaluation';
import { designPreview, simulationDataKey, useBanks, useSimulation } from './useDashboard';

const MODE_KEY = 'fin06.evaluation.mode';

/** Every key carries the simulation, detection batch, shared run and configuration, so a new run never reuses old results. */
const evaluationKey = (context?: EvaluationContext) =>
  [...simulationDataKey(context?.simulationId), 'evaluation', context?.batchId, context?.sharedRunId, context?.configurationVersion] as const;

function storedMode(): EvaluationMode {
  try {
    return window.sessionStorage.getItem(MODE_KEY) === 'single_bank' ? 'single_bank' : 'shared';
  } catch {
    return 'shared';
  }
}

export const clampThreshold = (value: number) => Math.min(100, Math.max(0, Math.round(value)));

function parseThreshold(value: string | null) {
  if (value == null || value.trim() === '') return undefined;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? clampThreshold(parsed) : undefined;
}

export function useDebounced<T>(value: T, delay: number) {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(value), delay);
    return () => window.clearTimeout(timer);
  }, [delay, value]);
  return debounced;
}

/** Active simulation, evaluation readiness and URL state (view, bank, evaluation threshold) for the Evaluation page. */
export function useEvaluationWorkspace() {
  const [params, setParams] = useSearchParams();
  const { state } = useLocation();
  const simulation = useSimulation(false);
  const id = simulation.data?.id;
  const requested = params.get('simulation');
  const outdated = Boolean(requested && id && requested !== id);

  const status = useQuery({
    queryKey: [...simulationDataKey(id), 'evaluation-status'],
    queryFn: ({ signal }) => evaluationApi.status(id!, signal),
    enabled: Boolean(id && apiConfigured && !designPreview && !outdated),
    staleTime: 0,
    refetchInterval: (query) => query.state.status === 'error' ? false
      : query.state.data?.evaluation_available ? 30_000 : 2_500,
  });
  const bankQuery = useBanks(outdated ? undefined : id, false);
  const banks = useMemo(() => bankQuery.data ?? [], [bankQuery.data]);
  const data = status.data;

  const context = useMemo<EvaluationContext | undefined>(() => {
    if (!id || outdated || !data?.evaluation_available || !data.results_batch_id || !data.shared_run_id || !data.configuration_version) return undefined;
    return { simulationId: id, batchId: data.results_batch_id, sharedRunId: data.shared_run_id,
      configurationVersion: data.configuration_version, defaultThreshold: data.default_threshold };
  }, [data, id, outdated]);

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

  const modeParam = params.get('mode');
  const mode: EvaluationMode = modeParam === 'single_bank' || modeParam === 'shared' ? modeParam : storedMode();
  const setMode = useCallback((value: EvaluationMode) => {
    try { window.sessionStorage.setItem(MODE_KEY, value); } catch { /* storage unavailable: the URL still holds the mode */ }
    update({ mode: value });
  }, [update]);

  const bankParam = params.get('bankId') ?? '';
  const bankId = banks.some((bank) => bank.id === bankParam) ? bankParam : '';
  const setBank = useCallback((value: string) => update({ bankId: value || undefined }, false), [update]);

  // The slider moves local state at once; the URL and the debounced API reads follow.
  const defaultThreshold = context?.defaultThreshold ?? data?.default_threshold ?? 70;
  const urlThreshold = parseThreshold(params.get('threshold'));
  const [local, setLocal] = useState<number>();
  const threshold = local ?? urlThreshold ?? defaultThreshold;
  const settled = useDebounced(threshold, 320);
  useEffect(() => {
    if (!context) return;
    const value = settled === context.defaultThreshold ? undefined : String(settled);
    if ((params.get('threshold') ?? undefined) !== value) update({ threshold: value });
  }, [context, params, settled, update]);
  const setThreshold = useCallback((value: number) => setLocal(clampThreshold(value)), []);

  return { simulation, status, bankQuery, banks, context, outdated, update, mode, setMode, bankId, setBank,
    threshold, settledThreshold: settled, setThreshold, defaultThreshold } as const;
}

export function useThresholdSweep(context: EvaluationContext | undefined, mode: EvaluationMode, bankId: string) {
  return useQuery({ queryKey: [...evaluationKey(context), 'sweep', mode, bankId],
    queryFn: ({ signal }) => evaluationApi.sweep(context!, mode, bankId || undefined, signal),
    enabled: Boolean(context), staleTime: Infinity });
}

export function useOptimalThreshold(context: EvaluationContext | undefined, mode: EvaluationMode, enabled: boolean) {
  return useQuery({ queryKey: [...evaluationKey(context), 'optimal', mode],
    queryFn: ({ signal }) => evaluationApi.optimal(context!, mode, signal),
    enabled: Boolean(context) && enabled, staleTime: Infinity });
}

const thresholdQuery = { staleTime: 300_000, placeholderData: keepPreviousData } as const;

export function useViewComparison(context: EvaluationContext | undefined, threshold: number, bankId: string) {
  return useQuery({ queryKey: [...evaluationKey(context), 'comparison', threshold, bankId],
    queryFn: ({ signal }) => evaluationApi.comparison(context!, threshold, bankId || undefined, signal), enabled: Boolean(context), ...thresholdQuery });
}

export function useFalsePositives(context: EvaluationContext | undefined, threshold: number, bankId: string) {
  return useQuery({ queryKey: [...evaluationKey(context), 'false-positives', threshold, bankId],
    queryFn: ({ signal }) => evaluationApi.falsePositives(context!, threshold, bankId || undefined, signal), enabled: Boolean(context), ...thresholdQuery });
}

export function usePatterns(context: EvaluationContext | undefined, threshold: number, bankId: string) {
  return useQuery({ queryKey: [...evaluationKey(context), 'patterns', threshold, bankId],
    queryFn: ({ signal }) => evaluationApi.patterns(context!, threshold, bankId || undefined, signal), enabled: Boolean(context), ...thresholdQuery });
}

export function useRings(context: EvaluationContext | undefined, threshold: number, bankId: string) {
  return useQuery({ queryKey: [...evaluationKey(context), 'rings', threshold, bankId],
    queryFn: ({ signal }) => evaluationApi.rings(context!, threshold, bankId || undefined, signal), enabled: Boolean(context), ...thresholdQuery });
}

export function useBankEvaluation(context: EvaluationContext | undefined, threshold: number) {
  return useQuery({ queryKey: [...evaluationKey(context), 'banks', threshold],
    queryFn: ({ signal }) => evaluationApi.banks(context!, threshold, signal), enabled: Boolean(context), ...thresholdQuery });
}

export function useCurves(context: EvaluationContext | undefined, bankId: string, enabled: boolean) {
  return useQuery({ queryKey: [...evaluationKey(context), 'curves', bankId],
    queryFn: ({ signal }) => evaluationApi.curves(context!, bankId || undefined, signal), enabled: Boolean(context) && enabled, staleTime: Infinity });
}
