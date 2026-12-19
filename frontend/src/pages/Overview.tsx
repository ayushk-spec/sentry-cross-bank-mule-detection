import { ArrowDown, CircleAlert, FlaskConical } from 'lucide-react';
import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router';
import { ReviewSnapshot } from '../components/dashboard/ReviewSnapshot';
import { NetworkSphere } from '../components/dashboard/NetworkSphere';
import { SimulationForm } from '../components/dashboard/SimulationForm';
import { designPreview, useGenerate, useHealth, useSimulation } from '../hooks/useDashboard';
import { isProcessing, useDetectionStatus, useRunDetection } from '../hooks/useDetection';
import { apiConfigured, ApiError } from '../services/api';
import { number } from '../utils/format';

export function Overview() {
  return <>
    <section className="intro-hero" id="intro" aria-labelledby="intro-title">
      <div className="intro-inner experience-width">
        <div className="intro-copy">
          <span className="intro-simulation"><span aria-hidden="true" /> Synthetic data only</span>
          <h1 id="intro-title">Cross-bank mule<br className="hero-break" /> network detection<span>.</span></h1>
          <p>Simulate transactions across fictional banks, with configurable account populations and fraud patterns.</p>
          <Link to="/dashboard#generator" className="intro-action">Generate synthetic data <ArrowDown size={17} aria-hidden="true" /></Link>
        </div>
        <NetworkSphere />
      </div>
    </section>
    <Generator />
  </>;
}

function Generator() {
  const [feedback, setFeedback] = useState('');
  const [awaiting, setAwaiting] = useState<string>();
  const navigate = useNavigate();
  const generation = useGenerate();
  const health = useHealth();
  const active = useSimulation(generation.isPending);
  const detection = useDetectionStatus(awaiting);
  const rerun = useRunDetection(awaiting);
  const detectionState = detection.data?.status;
  const processing = Boolean(awaiting && (detection.isLoading || isProcessing(detectionState) || rerun.isPending));
  const simulation = active.data;
  const configured = apiConfigured || designPreview;
  const noActive = active.error instanceof ApiError && active.error.code === 'no_active_simulation';
  const connectionError = health.error ?? (noActive ? undefined : active.error);
  const status = designPreview ? 'Design preview' : !configured ? 'Backend not configured'
    : connectionError ? 'Backend unavailable' : health.isLoading ? 'Checking backend' : health.data?.status === 'ok' ? 'Backend connected' : 'Backend degraded';

  useEffect(() => {
    if (awaiting && detection.data?.status === 'completed' && detection.data.results_available
        && detection.data.batch_id === detection.data.results_batch_id) {
      void navigate(`/heatmap?${new URLSearchParams({ simulation: awaiting })}`);
    }
  }, [awaiting, detection.data, navigate]);

  return <section className="generator-section" id="generator" tabIndex={-1} aria-labelledby="generator-title">
    <div className="generator-layout experience-width">
      <div className="generator-intro">
        <div className="generator-symbol"><FlaskConical size={20} strokeWidth={1.65} aria-hidden="true" /></div>
        <h2 id="generator-title">Synthetic data<br /> generator.</h2>
        <p>Choose the scale and fraud patterns for a reproducible banking simulation.</p>
        <div className="dataset-status">
          <span className="dataset-connection"><i aria-hidden="true" />{status}</span>
          {simulation && <dl aria-label="Active simulation">
            <div><dt>Banks</dt><dd>{number.format(simulation.bankCount)}</dd></div>
            <div><dt>Period</dt><dd>{simulation.days} days</dd></div>
            <div><dt>Seed</dt><dd>{number.format(simulation.seed)}</dd></div>
          </dl>}
          {simulation && !designPreview && apiConfigured && <ReviewSnapshot simulationId={simulation.id} enabled={!processing && !generation.isPending} />}
          {noActive && <p>Generate a dataset to start a simulation.</p>}
          {!configured && <p>Set <code>VITE_API_BASE_URL</code> to connect FastAPI.</p>}
          {connectionError && <div className="generator-connection-error" role="alert"><CircleAlert size={15} aria-hidden="true" />
            <span>{connectionError.message} <button type="button" onClick={() => { void health.refetch(); void active.refetch(); }}>Retry</button></span>
          </div>}
          {awaiting && <div className="generator-detection" role={detection.error || detectionState === 'failed' ? 'alert' : 'status'}>
            {processing ? 'Dataset created. Detection is processing…'
              : detection.error ? <>{detection.error instanceof ApiError && detection.error.status === 404 ? 'The Phase 2 detection API is unavailable.' : detection.error.message} <button type="button" onClick={() => void detection.refetch()}>Retry status</button></>
                : detectionState === 'failed' || detectionState === 'not_run' ? <>{rerun.error?.message ?? detection.data?.error_message ?? 'The dataset is ready for detection.'} <button type="button" onClick={() => rerun.mutate()}>{detectionState === 'failed' ? 'Retry detection' : 'Run detection'}</button></>
                  : 'Opening the risk heatmap…'}
          </div>}
        </div>
      </div>
      <SimulationForm inline pending={generation.isPending} disabled={!configured || processing} error={generation.error?.message} feedback={feedback}
        onSubmit={(config) => {
          setFeedback('');
          setAwaiting(undefined);
          generation.mutate(config, { onSuccess: (dataset) => {
            if (designPreview) setFeedback('Preview dataset updated.');
            else setAwaiting(dataset.id);
          } });
        }} />
    </div>
  </section>;
}
