import { useQuery } from '@tanstack/react-query';
import { ArrowRight } from 'lucide-react';
import { Link } from 'react-router';
import { simulationDataKey } from '../../hooks/useDashboard';
import { evaluationApi } from '../../services/api';
import { percent, ppDelta } from '../../utils/evaluation';

/** Precision, recall, F1, verified rings and the shared-view recall gain at the operational threshold. Hidden until evaluation is ready. */
export function EvaluationSnapshot({ simulationId, enabled }: { simulationId: string; enabled: boolean }) {
  const status = useQuery({ queryKey: [...simulationDataKey(simulationId), 'evaluation-status'], queryFn: ({ signal }) => evaluationApi.status(simulationId, signal),
    enabled, refetchInterval: (query) => query.state.data?.evaluation_available || query.state.status === 'error' ? false : 4_000 });
  const ready = Boolean(status.data?.evaluation_available);
  const snapshot = useQuery({ queryKey: [...simulationDataKey(simulationId), 'evaluation-snapshot', status.data?.results_batch_id],
    queryFn: ({ signal }) => evaluationApi.snapshot(simulationId, signal), enabled: enabled && ready, staleTime: 60_000 });
  const data = snapshot.data;
  if (!data) return null;
  return <div className="evaluation-snapshot" aria-label="Detection performance against synthetic labels">
    <dl>
      <div><dt>Precision</dt><dd>{percent(data.precision)}</dd></div>
      <div><dt>Recall</dt><dd>{percent(data.recall)}</dd></div>
      <div><dt>F1</dt><dd>{percent(data.f1)}</dd></div>
      <div><dt>Verified rings</dt><dd>{data.verifiedRings} / {data.plantedRings}</dd></div>
      <div><dt>Recall vs single-bank</dt><dd>{ppDelta(data.recallChangePp)}</dd></div>
    </dl>
    <p>Shared view at threshold {data.threshold}, scored against synthetic labels. <Link to="/evaluation">Performance evaluation <ArrowRight size={12} aria-hidden="true" /></Link></p>
  </div>;
}
