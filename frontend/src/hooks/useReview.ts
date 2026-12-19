import { keepPreviousData, useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query';
import { useRef } from 'react';
import { apiConfigured, auditApi, reviewApi } from '../services/api';
import type { DetectionScope } from '../types/detection';
import type { AuditQuery, CaseQuery, NoteRequest, ReviewActionRequest } from '../types/review';
import { designPreview, simulationDataKey } from './useDashboard';

/**
 * Review and audit queries live under the simulation's data key, so generating a new simulation drops them
 * (useGenerate) and an old case status can never show on a new account with the same identifier.
 */
export const reviewKey = (simulationId?: string) => [...simulationDataKey(simulationId), 'reviews'] as const;
export const auditKey = (simulationId?: string) => [...simulationDataKey(simulationId), 'audit'] as const;
const ALL_SIMULATIONS = 'all-simulations';
const enabled = apiConfigured && !designPreview;

export function useReasons() {
  return useQuery({ queryKey: ['review-reasons'], queryFn: ({ signal }) => reviewApi.reasons(signal), enabled, staleTime: Infinity, retry: 1 });
}

/** The account's case in the detection run being viewed. */
export function useAccountReview(scope: DetectionScope | undefined, accountId: string | undefined) {
  return useQuery({
    queryKey: [...reviewKey(scope?.simulationId), 'account', scope?.runId, accountId],
    queryFn: ({ signal }) => reviewApi.account(scope!, accountId!, signal),
    enabled: enabled && Boolean(scope && accountId), staleTime: 15_000,
  });
}

export function useReviewCase(simulationId: string | undefined, caseId: string | undefined) {
  return useQuery({
    queryKey: [...reviewKey(simulationId), 'case', caseId],
    queryFn: ({ signal }) => reviewApi.case(caseId!, signal),
    enabled: enabled && Boolean(caseId), staleTime: 15_000,
  });
}

export function useReviewSummary(query: CaseQuery, active = true) {
  return useQuery({
    queryKey: [...reviewKey(query.simulationId), 'summary', query],
    queryFn: ({ signal }) => reviewApi.summary(query, signal),
    enabled: enabled && active && Boolean(query.simulationId), staleTime: 15_000, placeholderData: keepPreviousData,
  });
}

export function useCases(query: CaseQuery, active = true) {
  return useQuery({
    queryKey: [...reviewKey(query.simulationId), 'cases', query],
    queryFn: ({ signal }) => reviewApi.cases(query, signal),
    enabled: enabled && active && Boolean(query.simulationId), staleTime: 15_000, placeholderData: keepPreviousData,
  });
}

const auditScope = (query: AuditQuery) => auditKey(query.allSimulations ? ALL_SIMULATIONS : query.simulationId);

export function useAuditEvents(query: AuditQuery, active = true) {
  return useQuery({
    queryKey: [...auditScope(query), 'events', query],
    queryFn: ({ signal }) => auditApi.events(query, signal),
    enabled: enabled && active && Boolean(query.allSimulations || query.simulationId), staleTime: 10_000, placeholderData: keepPreviousData,
  });
}

export function useAuditSummary(query: AuditQuery, active = true) {
  return useQuery({
    queryKey: [...auditScope(query), 'summary', query],
    queryFn: ({ signal }) => auditApi.summary(query, signal),
    enabled: enabled && active && Boolean(query.allSimulations || query.simulationId), staleTime: 10_000, placeholderData: keepPreviousData,
  });
}

/**
 * After a confirmed review action, refresh every view that shows review state: case, account lookup, queues,
 * summaries, audit history, the heatmap (review_status) and the detection account detail (review link).
 * Scores, comparison and evaluation queries are left alone: review decisions never change them.
 */
export function refreshReviewState(client: QueryClient, simulationId: string) {
  return Promise.all([
    client.invalidateQueries({ queryKey: reviewKey(simulationId) }),
    client.invalidateQueries({ queryKey: auditKey(simulationId) }),
    client.invalidateQueries({ queryKey: auditKey(ALL_SIMULATIONS) }),
    client.invalidateQueries({ queryKey: simulationDataKey(simulationId),
      predicate: ({ queryKey }) => queryKey[2] === 'detection' && (queryKey.includes('heatmap') || queryKey.includes('account')) }),
  ]);
}

function newKey() {
  return globalThis.crypto?.randomUUID?.() ?? `fin06-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`;
}

/**
 * One idempotency key per user intent: a retry of the same request reuses it (the backend replays the
 * original result), a changed request gets a new one (the backend would reject a reused key with a new body).
 */
export function useIdempotencyKey() {
  const current = useRef<{ fingerprint: string; key: string }>(undefined);
  return {
    keyFor(fingerprint: string) {
      if (current.current?.fingerprint !== fingerprint) current.current = { fingerprint, key: newKey() };
      return current.current.key;
    },
    reset() { current.current = undefined; },
  };
}

export function useReviewAction(simulationId: string | undefined) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ caseId, request, key }: { caseId: string; request: ReviewActionRequest; key: string }) => reviewApi.act(caseId, request, key),
    onSettled: () => simulationId ? refreshReviewState(client, simulationId) : undefined,
  });
}

export function useAddNote(simulationId: string | undefined) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ caseId, body, key }: { caseId: string; body: NoteRequest; key: string }) => reviewApi.addNote(caseId, body, key),
    onSuccess: () => simulationId ? Promise.all([
      client.invalidateQueries({ queryKey: reviewKey(simulationId) }),
      client.invalidateQueries({ queryKey: auditKey(simulationId) }),
      client.invalidateQueries({ queryKey: auditKey(ALL_SIMULATIONS) }),
    ]) : undefined,
  });
}
