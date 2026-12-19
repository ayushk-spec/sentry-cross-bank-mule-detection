import { CircleAlert, FlaskConical, LoaderCircle, Radar, RefreshCw } from 'lucide-react';
import { Link } from 'react-router';
import { isProcessing, useRunDetection, type useAnalysisScope } from '../../hooks/useDetection';
import { designPreview } from '../../hooks/useDashboard';
import { apiConfigured, ApiError } from '../../services/api';
import type { Bank, Visibility } from '../../types/fin06';
import { EmptyState, Segmented, Select } from '../ui/Controls';

export function ScopeControls({ mode, bankId, banks, onChange }: {
  mode: Visibility; bankId: string; banks: Bank[]; onChange: (mode: Visibility, bank?: string) => void;
}) {
  return <div className="analysis-scope">
    <Segmented<Visibility> label="Visibility mode" value={mode} onChange={(value) => onChange(value)}
      options={[{ value: 'single_bank', label: 'Single-bank' }, { value: 'shared', label: 'Shared view' }]} />
    {mode === 'single_bank' && <Select aria-label="Viewing bank" value={bankId} onChange={(event) => onChange(mode, event.target.value)}>
      {!banks.some((bank) => bank.id === bankId) && <option value={bankId}>Select a bank</option>}
      {banks.map((bank) => <option key={bank.id} value={bank.id}>{bank.name}</option>)}
    </Select>}
  </div>;
}

export function DetectionState({ workspace }: { workspace: ReturnType<typeof useAnalysisScope> }) {
  const { simulation, status, outdated, update, bankQuery, bankId, mode } = workspace;
  const run = useRunDetection(simulation.data?.id);
  const state = status.data?.status;
  const error = simulation.error ?? status.error ?? bankQuery.error;

  if (outdated) return <div className="panel analysis-empty"><EmptyState icon={CircleAlert} title="That simulation is no longer active"
    action={<button type="button" className="button button-primary" onClick={() => update({ simulation: simulation.data?.id, mode: undefined, bank: undefined })}>Use active simulation</button>}>
    Detection results are available for the active simulation.
  </EmptyState></div>;

  if (designPreview || !apiConfigured || !simulation.data && simulation.error instanceof ApiError && simulation.error.code === 'no_active_simulation') {
    return <div className="panel analysis-empty"><EmptyState icon={FlaskConical} title={designPreview ? 'Connect Phase 2 to view detection results' : !apiConfigured ? 'Connect the Phase 2 backend' : 'Generate a simulation'}
      action={<Link className="button button-outline" to="/dashboard#generator">Go to generator</Link>}>
      {designPreview ? 'The generator preview uses sample data. Risk scores require a completed backend detection run.' : !apiConfigured ? 'Set VITE_API_BASE_URL to the Phase 2 API origin.' : 'Detection starts when the backend creates a dataset.'}
    </EmptyState></div>;
  }

  if (error) return <div className="panel analysis-empty"><EmptyState icon={CircleAlert} title="Detection status unavailable"
    action={<button className="button button-outline" type="button" onClick={() => {
      void simulation.refetch();
      if (simulation.data) { void status.refetch(); void bankQuery.refetch(); }
    }}><RefreshCw size={14} /> Retry</button>}>
    {error instanceof ApiError && error.status === 404 ? 'Point the frontend at the SENTRY Phase 2 API.' : error.message}
  </EmptyState></div>;

  if (!state || isProcessing(state) || run.isPending) return <div className="panel analysis-empty" role="status"><EmptyState icon={LoaderCircle}
    title={state ? 'Detection processing' : 'Loading simulation'}>{state ? 'Waiting for the detection engines to finish.' : 'Checking the active dataset and available results.'}</EmptyState></div>;

  if (state === 'failed' || state === 'not_run') return <div className="panel analysis-empty"><EmptyState icon={Radar} title={state === 'failed' ? 'Detection failed' : 'Detection has not run'}
    action={<button type="button" className="button button-primary" onClick={() => run.mutate()}>{state === 'failed' ? 'Retry detection' : 'Run detection'}</button>}>
    {run.error?.message ?? status.data?.error_message ?? 'Run detection to prepare account risk scores.'}
  </EmptyState></div>;

  return <div className="panel analysis-empty"><EmptyState icon={Radar} title="No detection results for this view">
    {mode === 'single_bank' && !bankId ? 'Select a viewing bank.' : 'Choose a visibility scope with completed results.'}
  </EmptyState></div>;
}
