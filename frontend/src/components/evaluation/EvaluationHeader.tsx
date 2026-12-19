import { RotateCcw } from 'lucide-react';
import type { EvaluationMode, EvaluationStatus } from '../../types/evaluation';
import type { Bank } from '../../types/fin06';
import { Segmented, Select } from '../ui/Controls';
import { Tooltip } from '../ui/Tooltip';

const READINESS: Record<string, { label: string; tone: string }> = {
  ready: { label: 'Evaluation ready', tone: 'ready' },
  partial: { label: 'Partially ready', tone: 'partial' },
  detection_running: { label: 'Detection running', tone: 'pending' },
  not_run: { label: 'Detection not run', tone: 'blocked' },
  detection_failed: { label: 'Detection failed', tone: 'blocked' },
  ground_truth_missing: { label: 'Labels missing', tone: 'blocked' },
  unavailable: { label: 'Unavailable', tone: 'blocked' },
};

export function EvaluationHeader({ status, banks, bankId, mode, threshold, defaultThreshold, onBank, onMode, onReset }: {
  status?: EvaluationStatus; banks: Bank[]; bankId: string; mode: EvaluationMode;
  threshold: number; defaultThreshold: number; onBank: (bankId: string) => void; onMode: (mode: EvaluationMode) => void; onReset: () => void;
}) {
  const readiness = status ? READINESS[status.readiness] ?? { label: status.readiness, tone: 'blocked' } : { label: 'Checking', tone: 'pending' };
  return <header className="comparison-header evaluation-header">
    <div className="comparison-title">
      <div className="analysis-heading"><h1>Performance Evaluation</h1><span className="synthetic-badge">Synthetic labels · testing only</span></div>
      <p className="comparison-subtitle">Detection results against planted labels.
        {' '}<span className={`readiness-chip readiness-${readiness.tone}`} role="status"><i aria-hidden="true" />{readiness.label}
          {status && <Tooltip label="About evaluation readiness" content={<>{status.message}{status.ground_truth.available
            ? ` ${status.ground_truth.actual_mules} planted mule accounts, ${status.ground_truth.planted_rings} planted rings.` : ''}</>}><span aria-hidden="true">?</span></Tooltip>}
        </span></p>
    </div>
    <div className="comparison-controls">
      <Segmented<EvaluationMode> label="Visibility mode" value={mode} onChange={onMode}
        options={[{ value: 'single_bank', label: 'Single-Bank' }, { value: 'shared', label: 'Shared View' }]} />
      <Select aria-label="Bank" value={bankId} onChange={(event) => onBank(event.target.value)}>
        <option value="">All Banks</option>{banks.map((bank) => <option key={bank.id} value={bank.id}>{bank.name}</option>)}
      </Select>
      <button type="button" className="button button-outline" onClick={onReset} disabled={threshold === defaultThreshold}
        title={`Reset the evaluation threshold to ${defaultThreshold}`}><RotateCcw size={14} aria-hidden="true" /> Reset threshold</button>
    </div>
  </header>;
}
