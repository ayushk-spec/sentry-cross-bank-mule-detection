import { ChevronDown, CircleAlert, FlaskConical, LoaderCircle, Radar, RefreshCw } from 'lucide-react';
import { useMemo, useState } from 'react';
import { Link } from 'react-router';
import { AdvancedCurves } from '../components/evaluation/AdvancedCurves';
import { BankTable } from '../components/evaluation/BankTable';
import { ConfusionMatrix } from '../components/evaluation/ConfusionMatrix';
import { EvaluationHeader } from '../components/evaluation/EvaluationHeader';
import { FalsePositives } from '../components/evaluation/FalsePositives';
import { MetricStrip } from '../components/evaluation/MetricStrip';
import { PatternTable } from '../components/evaluation/PatternTable';
import { RingAnalysis } from '../components/evaluation/RingAnalysis';
import { ThresholdChart } from '../components/evaluation/ThresholdChart';
import { ThresholdSimulator } from '../components/evaluation/ThresholdSimulator';
import { ViewImpact } from '../components/evaluation/ViewImpact';
import { EmptyState } from '../components/ui/Controls';
import { designPreview } from '../hooks/useDashboard';
import { useRunDetection } from '../hooks/useDetection';
import { useBankEvaluation, useCurves, useEvaluationWorkspace, useFalsePositives, useOptimalThreshold, usePatterns, useRings, useThresholdSweep, useViewComparison } from '../hooks/useEvaluation';
import { ApiError, apiConfigured } from '../services/api';
import { pointAt, VIEW_LABELS } from '../utils/evaluation';

/** Readiness, missing-run and failure states shown in place of the evaluation. */
function EvaluationState({ workspace }: { workspace: ReturnType<typeof useEvaluationWorkspace> }) {
  const { simulation, status, outdated, update, bankQuery } = workspace;
  const run = useRunDetection(simulation.data?.id);
  const data = status.data;
  const error = simulation.error ?? status.error ?? bankQuery.error;
  const retry = <button className="button button-outline" type="button" onClick={() => { void simulation.refetch(); void status.refetch(); void bankQuery.refetch(); }}><RefreshCw size={14} /> Retry</button>;
  const home = <Link className="button button-quiet" to="/dashboard">Return to dashboard</Link>;

  if (outdated) return <div className="panel analysis-empty"><EmptyState icon={CircleAlert} title="That simulation is no longer active"
    action={<button type="button" className="button button-primary" onClick={() => update({ simulation: simulation.data?.id, threshold: undefined, bankId: undefined })}>Use active simulation</button>}>
    Evaluation results are available for the active simulation only. Results from different simulations are never mixed.
  </EmptyState></div>;

  if (designPreview || !apiConfigured || !simulation.data && simulation.error instanceof ApiError && simulation.error.code === 'no_active_simulation') {
    return <div className="panel analysis-empty"><EmptyState icon={FlaskConical} title={!apiConfigured || designPreview ? 'Connect the SENTRY backend' : 'No simulation generated'}
      action={<><Link className="button button-primary" to="/dashboard#generator">Generate dataset</Link>{home}</>}>
      {!apiConfigured || designPreview ? 'Set VITE_API_BASE_URL to the SENTRY API origin to evaluate detection.' : 'Evaluation needs a synthetic dataset with completed detection runs.'}
    </EmptyState></div>;
  }

  if (error) return <div className="panel analysis-empty"><EmptyState icon={CircleAlert} title="Evaluation status unavailable" action={<>{retry}{home}</>}>
    {error instanceof ApiError && error.status === 404 ? 'Point the frontend at the SENTRY API that includes the evaluation endpoints.' : error.message}
  </EmptyState></div>;

  if (!data || data.readiness === 'detection_running' || run.isPending) return <div className="panel analysis-empty" role="status"><EmptyState icon={LoaderCircle}
    title={data ? 'Detection running' : 'Loading evaluation'}>{data ? `${data.message} The page updates when detection finishes.` : 'Checking the active dataset, its detection runs and synthetic labels.'}</EmptyState></div>;

  if (data.readiness === 'detection_failed' || data.readiness === 'not_run') return <div className="panel analysis-empty"><EmptyState icon={Radar}
    title={data.readiness === 'detection_failed' ? 'Detection failed' : 'Detection has not run'}
    action={<><button type="button" className="button button-primary" onClick={() => run.mutate()}>{data.readiness === 'detection_failed' ? 'Retry detection' : 'Run detection'}</button>{home}</>}>
    {data.message}
  </EmptyState></div>;

  return <div className="panel analysis-empty"><EmptyState icon={CircleAlert}
    title={data.readiness === 'ground_truth_missing' ? 'Synthetic labels missing' : 'Evaluation unavailable'}
    action={<><Link className="button button-primary" to="/dashboard#generator">Generate dataset</Link>{retry}{home}</>}>
    {data.message}
    {data.missing_prerequisites.length > 0 && <> Missing: {data.missing_prerequisites.join(', ')}.</>}
    {data.missing_runs.length > 0 && <> Missing runs: {data.missing_runs.join(', ')}.</>}
  </EmptyState></div>;
}

export default function PerformanceEvaluation() {
  const workspace = useEvaluationWorkspace();
  const { status, banks, context, mode, setMode, bankId, setBank, threshold, settledThreshold, setThreshold, defaultThreshold } = workspace;
  const [advanced, setAdvanced] = useState(false);

  const sharedSweep = useThresholdSweep(context, 'shared', bankId);
  const singleSweep = useThresholdSweep(context, 'single_bank', bankId);
  const sweep = mode === 'shared' ? sharedSweep : singleSweep;
  const optimal = useOptimalThreshold(context, mode, !bankId);
  const comparison = useViewComparison(context, settledThreshold, bankId);
  const falsePositives = useFalsePositives(context, settledThreshold, bankId);
  const patterns = usePatterns(context, settledThreshold, bankId);
  const rings = useRings(context, settledThreshold, bankId);
  const bankEval = useBankEvaluation(context, settledThreshold);
  const curves = useCurves(context, bankId, advanced);

  const points = useMemo(() => ({
    current: pointAt(sweep.data?.thresholds, threshold),
    base: pointAt(sweep.data?.thresholds, defaultThreshold),
    single: pointAt(singleSweep.data?.thresholds, threshold),
    shared: pointAt(sharedSweep.data?.thresholds, threshold),
  }), [defaultThreshold, sharedSweep.data, singleSweep.data, sweep.data, threshold]);
  const bankName = banks.find((bank) => bank.id === bankId)?.name;
  const sweepError = sweep.error ?? (mode === 'shared' ? singleSweep.error : sharedSweep.error);

  return <div className="analysis-page comparison-page evaluation-page">
    <EvaluationHeader status={status.data} banks={banks} bankId={bankId} mode={mode} threshold={threshold}
      defaultThreshold={defaultThreshold} onBank={setBank} onMode={setMode} onReset={() => setThreshold(defaultThreshold)} />
    {!context ? <EvaluationState workspace={workspace} /> : <>
      {status.data?.readiness === 'partial' && <p className="analysis-notice">{status.data.message}</p>}
      {sweepError && <p className="analysis-notice" role="alert">Threshold sweep unavailable: {sweepError.message}{' '}
        <button type="button" className="button button-quiet" onClick={() => { void sharedSweep.refetch(); void singleSweep.refetch(); }}>Retry</button></p>}

      <MetricStrip point={points.current} base={points.base} threshold={threshold} defaultThreshold={defaultThreshold} viewLabel={VIEW_LABELS[mode]} />

      <ThresholdSimulator threshold={threshold} defaultThreshold={defaultThreshold} point={points.current} base={points.base}
        optimal={bankId ? undefined : optimal.data} onChange={setThreshold} />

      <div className="eval-pair">
        <ConfusionMatrix point={points.current} mode={mode} patterns={patterns.data} falsePositives={falsePositives.data} settled={settledThreshold} threshold={threshold} />
        <ThresholdChart points={sweep.data?.thresholds} threshold={threshold} defaultThreshold={defaultThreshold} onThreshold={setThreshold} />
      </div>

      <ViewImpact single={points.single} shared={points.shared} comparison={comparison.data} threshold={threshold} bankId={bankId} bankName={bankName} />

      <div className="eval-pair eval-pair-even">
        <FalsePositives data={falsePositives.data} error={falsePositives.error} loading={falsePositives.isFetching} onRetry={() => void falsePositives.refetch()} />
        <PatternTable data={patterns.data} error={patterns.error} mode={mode} onRetry={() => void patterns.refetch()} />
      </div>

      <RingAnalysis data={rings.data} error={rings.error} mode={mode} onRetry={() => void rings.refetch()} />

      <section className="panel advanced-panel">
        <button type="button" className="advanced-toggle" aria-expanded={advanced} aria-controls="advanced-content" onClick={() => setAdvanced(!advanced)}>
          <span><strong>Advanced Analytics</strong><small>ROC and precision-recall curves</small></span><ChevronDown size={16} aria-hidden="true" />
        </button>
        <div id="advanced-content" className="advanced-content" hidden={!advanced}>
          {advanced && <AdvancedCurves data={curves.data} error={curves.error} single={points.single} shared={points.shared} threshold={threshold} onRetry={() => void curves.refetch()} />}
        </div>
      </section>

      <BankTable data={bankEval.data} error={bankEval.error} mode={mode} bankId={bankId} onBank={setBank} onRetry={() => void bankEval.refetch()} />

    </>}
  </div>;
}
