import { CircleAlert, FlaskConical, GitCompareArrows, LoaderCircle, Radar, RefreshCw } from 'lucide-react';
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router';
import { AccountComparison } from '../components/comparison/AccountComparison';
import { ComparisonHeader, ComparisonKpis } from '../components/comparison/ComparisonHeader';
import { ComparisonTable } from '../components/comparison/ComparisonTable';
import { EvaluationStrip } from '../components/comparison/EvaluationStrip';
import { NetworkDiscovery } from '../components/comparison/NetworkDiscovery';
import { EmptyState } from '../components/ui/Controls';
import { designPreview } from '../hooks/useDashboard';
import { useComparisonDetail, useComparisonNetwork, useComparisonSummary, useComparisonWorkspace, useDemoAccount, useEngineFeatures } from '../hooks/useComparison';
import { useRunDetection } from '../hooks/useDetection';
import { ApiError, apiConfigured } from '../services/api';
import type { ComparisonContext, ComparisonDepth } from '../types/comparison';
import type { DetectionScope } from '../types/detection';
import { accountPath } from '../utils/detection';

const ComparisonGraphs = lazy(() => import('../components/comparison/ComparisonGraphs'));
const BankComparison = lazy(() => import('../components/comparison/BankComparison').then((module) => ({ default: module.BankComparison })));
const TABLE_KEYS = ['q', 'tab', 'flag', 'sort', 'page'] as const;

function GraphSkeleton({ label }: { label: string }) {
  return <section className="panel comparison-workspace" aria-busy="true" role="status">
    <span className="sr-only">{label}</span>
    <div className="comparison-graphs"><div className="comparison-graph-panel"><div className="comparison-plot skeleton" /></div>
      <div className="comparison-graph-panel"><div className="comparison-plot skeleton" /></div></div>
  </section>;
}

/** Readiness, missing-run and failure states shown in place of the comparison. */
function ComparisonState({ workspace }: { workspace: ReturnType<typeof useComparisonWorkspace> }) {
  const { simulation, status, outdated, update, bankQuery } = workspace;
  const run = useRunDetection(simulation.data?.id);
  const data = status.data;
  const error = simulation.error ?? status.error ?? bankQuery.error;

  if (outdated) return <div className="panel analysis-empty"><EmptyState icon={CircleAlert} title="That simulation is no longer active"
    action={<button type="button" className="button button-primary" onClick={() => update({ simulation: simulation.data?.id, accountId: undefined, bankId: undefined })}>Use active simulation</button>}>
    Comparison results are available for the active simulation only. Results from different simulations are never mixed.
  </EmptyState></div>;

  if (designPreview || !apiConfigured || !simulation.data && simulation.error instanceof ApiError && simulation.error.code === 'no_active_simulation') {
    return <div className="panel analysis-empty"><EmptyState icon={FlaskConical} title={!apiConfigured || designPreview ? 'Connect the SENTRY backend' : 'Generate a simulation'}
      action={<Link className="button button-outline" to="/dashboard#generator">Go to generator</Link>}>
      {!apiConfigured || designPreview ? 'Set VITE_API_BASE_URL to the SENTRY API origin to compare views.' : 'The comparison needs a synthetic dataset with completed detection runs.'}
    </EmptyState></div>;
  }

  if (error) return <div className="panel analysis-empty"><EmptyState icon={CircleAlert} title="Comparison status unavailable"
    action={<button className="button button-outline" type="button" onClick={() => { void simulation.refetch(); void status.refetch(); void bankQuery.refetch(); }}><RefreshCw size={14} /> Retry</button>}>
    {error instanceof ApiError && error.status === 404 ? 'Point the frontend at the SENTRY API that includes the comparison endpoints.' : error.message}
  </EmptyState></div>;

  if (!data || data.readiness === 'detection_running' || run.isPending) return <div className="panel analysis-empty" role="status"><EmptyState icon={LoaderCircle}
    title={data ? 'Detection running' : 'Loading comparison'}>{data ? data.message : 'Checking the active dataset and its detection runs.'}</EmptyState></div>;

  if (data.readiness === 'detection_failed' || data.readiness === 'not_run') return <div className="panel analysis-empty"><EmptyState icon={Radar}
    title={data.readiness === 'detection_failed' ? 'Detection failed' : 'Detection has not run'}
    action={<button type="button" className="button button-primary" onClick={() => run.mutate()}>{data.readiness === 'detection_failed' ? 'Retry detection' : 'Run detection'}</button>}>
    {data.message}
  </EmptyState></div>;

  return <div className="panel analysis-empty"><EmptyState icon={CircleAlert} title={data.readiness === 'partial' ? 'Comparison incomplete' : 'Comparison unavailable'}
    action={<><button type="button" className="button button-primary" onClick={() => run.mutate()}>Rerun detection</button>
      <Link className="button button-outline" to="/dashboard">Go to dashboard</Link></>}>
    {data.message}
    {data.missing_runs.length > 0 && <> Missing runs: {data.missing_runs.join(', ')}.</>}
    {data.incompatible_runs.length > 0 && <> Incompatible runs: {data.incompatible_runs.join(', ')}.</>}
  </EmptyState></div>;
}

export default function CrossBankComparison() {
  const workspace = useComparisonWorkspace();
  const { status, banks, context, params, update, bankId, accountParam, depth } = workspace;
  const navigate = useNavigate();
  const location = useLocation();
  const [mobileView, setMobileView] = useState<'single' | 'shared'>('shared');
  const scrollToGraphs = useRef(false);
  const bankNames = useMemo(() => new Map(banks.map(({ id, name }) => [id, name])), [banks]);
  const demo = useDemoAccount(context, bankId, !accountParam);
  const accountId = accountParam ?? demo.data?.accountId;
  const network = useComparisonNetwork(context, accountId, depth);
  const detail = useComparisonDetail(context, accountId);
  const features = useEngineFeatures(context, detail.data?.account_id, detail.data?.bank_id);
  const summary = useComparisonSummary(context, bankId || undefined);
  const activeCard = params.get('flag') ?? params.get('tab') ?? '';

  const sharedScope = useCallback((ctx: ComparisonContext): DetectionScope => ({ simulationId: ctx.simulationId, batchId: ctx.batchId, runId: ctx.sharedRunId,
    threshold: ctx.threshold, mode: 'shared', bankId: '' }), []);

  const investigate = useCallback((id: string) => {
    if (!context) return;
    void navigate(accountPath(id, sharedScope(context)), { state: { comparison: location.pathname + location.search } });
  }, [context, location.pathname, location.search, navigate, sharedScope]);

  const focus = useCallback((id: string) => {
    scrollToGraphs.current = true;
    update({ accountId: id }, false);
  }, [update]);

  // Scroll once the new account has rendered; scrolling during the URL update gets cancelled by the layout change.
  useEffect(() => {
    if (!scrollToGraphs.current) return;
    scrollToGraphs.current = false;
    const frame = window.requestAnimationFrame(() => document.getElementById('comparison-graphs')?.scrollIntoView({
      behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'start' }));
    return () => window.cancelAnimationFrame(frame);
  }, [accountId]);

  const reset = () => update({ accountId: undefined, bankId: undefined, depth: undefined, cluster: undefined, ...Object.fromEntries(TABLE_KEYS.map((key) => [key, undefined])) }, false);
  const setDepth = (value: ComparisonDepth) => update({ depth: value === 2 ? undefined : String(value) });
  const setBank = (value: string) => update({ bankId: value || undefined, accountId: undefined, page: undefined, cluster: undefined }, false);
  const filter = (key: string) => {
    const flag = key === 'single' || key === 'shared';
    const same = activeCard === key;
    update({ flag: flag && !same ? key : undefined, tab: !flag && !same ? key : undefined, page: undefined });
    document.getElementById('comparison-table')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  const networkError = network.error;
  const noNewly = summary.data?.newly_flagged === 0;
  const caption = !accountParam && demo.data ? <><strong className="mono">{demo.data.accountId}</strong> · {demo.data.reason.toLowerCase()}
    {noNewly ? ' No newly flagged accounts in this scope.' : ''}</> : <>Account <strong className="mono">{network.data?.account_id ?? accountId}</strong></>;

  return <div className="analysis-page comparison-page">
    <ComparisonHeader context={context} banks={banks} bankId={bankId}
      onBank={setBank} onAccount={(id) => update({ accountId: id }, false)} onReset={reset} />
    {!context ? <ComparisonState workspace={workspace} /> : <>
      {status.data?.newer_detection_in_progress && <p className="analysis-notice" role="status">A newer detection run is in progress. Showing the last complete comparison until it finishes.</p>}
      {status.data?.readiness === 'partial' && <p className="analysis-notice">{status.data.message}</p>}
      <ComparisonKpis summary={summary.data} loading={summary.isLoading} error={summary.error} active={activeCard} onFilter={filter} />

      <div id="comparison-graphs" className="comparison-anchor">
        {!accountId ? demo.error ? <div className="panel analysis-empty"><EmptyState icon={CircleAlert} title="Could not choose an account"
          action={<button type="button" className="button button-outline" onClick={() => void demo.refetch()}>Retry</button>}>{demo.error.message}</EmptyState></div>
          : demo.data === null ? <div className="panel analysis-empty"><EmptyState icon={GitCompareArrows} title="No comparable accounts"
            action={bankId ? <button type="button" className="button button-outline" onClick={() => setBank('')}>Show all banks</button> : undefined}>
            No account in this selection has scores in both views. Search for an account or choose another bank.</EmptyState></div>
            : <GraphSkeleton label="Choosing an account to compare" />
          : networkError ? <div className="panel analysis-empty"><EmptyState icon={CircleAlert} title={networkError instanceof ApiError && networkError.status === 404 ? 'Account not found in this comparison' : 'Network unavailable'}
            action={<><button type="button" className="button button-outline" onClick={() => void network.refetch()}>Retry</button>
              <button type="button" className="button button-quiet" onClick={() => update({ accountId: undefined }, false)}>Select another account</button></>}>
            {networkError.message}</EmptyState></div>
            : !network.data ? <GraphSkeleton label="Loading both networks" />
              : <Suspense fallback={<GraphSkeleton label="Loading the graph view" />}>
                {network.data.shared_graph.edges.length === 0 && <p className="analysis-notice">No visible connections within {depth} {depth === 1 ? 'hop' : 'hops'}.</p>}
                {network.data.shared_graph.edges.length > 0 && network.data.differences.new_edge_ids.length === 0 && network.data.differences.additional_connections === 0
                  && <p className="analysis-notice">No added connections within {depth} {depth === 1 ? 'hop' : 'hops'}. {network.data.differences.note}</p>}
                <ComparisonGraphs network={network.data} context={context} banks={bankNames} depth={depth} mobileView={mobileView} caption={caption}
                  onDepth={setDepth} onMobileView={setMobileView} onCompare={focus} onInvestigate={investigate} />
              </Suspense>}
      </div>

      <AccountComparison detail={detail.data} error={detail.error} loading={detail.isLoading || !accountId} network={network.data}
        single={features.single.data} shared={features.shared.data} threshold={context.threshold} banks={bankNames}
        onInvestigate={investigate} onRetry={() => void detail.refetch()} />

      <ComparisonTable context={context} bankId={bankId} params={params} update={update} banks={bankNames} selected={detail.data?.account_id}
        onFocus={focus} onInvestigate={investigate} />

      <NetworkDiscovery context={context} bankId={bankId} banks={bankNames} selected={params.get('cluster') ?? undefined}
        onSelect={(cluster) => update({ cluster })} />

      <Suspense fallback={<section className="panel bank-comparison" aria-busy="true"><div className="bank-chart skeleton" /></section>}>
        <BankComparison context={context} bankId={bankId} onBank={setBank} />
      </Suspense>

      <EvaluationStrip context={context} bankId={bankId} banks={bankNames} />

    </>}
  </div>;
}
