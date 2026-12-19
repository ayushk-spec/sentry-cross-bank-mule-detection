import { ArrowRight, LoaderCircle, RotateCcw } from 'lucide-react';
import { useState, type FormEvent, type ReactNode } from 'react';
import { useHealth } from '../../hooks/useDashboard';
import { DEFAULT_CONFIG, SIMULATION_FIELDS, configProblem } from '../../services/simulationConfig';
import type { Pattern, SimulationConfig } from '../../types/fin06';
import { PATTERNS } from '../../utils/format';

const defaults = () => Object.fromEntries(SIMULATION_FIELDS.map(({ key, defaults: value }) => [key, String(value)]));

export function SimulationForm({ onSubmit, pending, error, disabled, header, cancel, inline, feedback }: {
  onSubmit: (config: SimulationConfig) => void;
  pending: boolean;
  error?: string;
  disabled?: boolean;
  header?: ReactNode;
  cancel?: ReactNode;
  inline?: boolean;
  feedback?: string;
}) {
  const [values, setValues] = useState(defaults);
  const [patterns, setPatterns] = useState<Pattern[]>(DEFAULT_CONFIG.enabled_patterns);
  const health = useHealth();
  // The backend reports its allowed ranges; the public demo lowers the account and transaction maxima.
  const limits = health.data?.generation_limits;
  const fields = SIMULATION_FIELDS.map((field) => ({ ...field, max: Math.min(field.max, limits?.[field.key]?.max ?? field.max) }));
  const maxOf = (key: string) => fields.find((field) => field.key === key)?.max.toLocaleString('en-IN');

  const numbers = Object.fromEntries(SIMULATION_FIELDS.map(({ key }) => [key, Number(values[key])]));
  const config: SimulationConfig = { ...DEFAULT_CONFIG, ...numbers, enabled_patterns: patterns };
  const problem = configProblem(config);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending || disabled || problem) return;
    onSubmit(config);
  }

  return <form className={`generation-form${inline ? ' generator-form' : ''}`} onSubmit={submit} aria-busy={pending}>
    {header}
    <div className="dialog-content">
      <fieldset disabled={pending} className="generation-fields">
        {fields.map(({ key, label, min, max, step = 1, unit }) => <label key={key}>
          <span>{label}{key !== 'seed' && <small className="field-range">{min.toLocaleString('en-IN')}–{max.toLocaleString('en-IN')}</small>}</span><span className="number-field"><input type="number" name={key} required min={min} max={max} step={step} value={values[key]}
            onChange={(event) => setValues({ ...values, [key]: event.target.value })} />{unit && <span>{unit}</span>}</span>
        </label>)}
      </fieldset>
      <fieldset className="pattern-fields" disabled={pending}><legend>Fraud patterns</legend>
        {DEFAULT_CONFIG.enabled_patterns.map((code) => <label key={code}><input type="checkbox" checked={patterns.includes(code)}
          onChange={(event) => setPatterns(event.target.checked ? [...patterns, code] : patterns.filter((item) => item !== code))} />
          <span>{PATTERNS[code]} <small>({code})</small></span></label>)}
      </fieldset>
      {health.data?.demo_mode && <p className="demo-note">Public demo: up to {maxOf('account_count')} accounts and {maxOf('transaction_count')} transactions. Run SENTRY locally for larger datasets.</p>}
      {problem && <div className="form-error" role="status">{problem}</div>}
      {error && <div className="form-error" role="alert">{error}</div>}
    </div>
    <div className="dialog-footer">
      <button type="button" className="button button-quiet reset-button" disabled={pending} onClick={() => {
        setValues(defaults());
        setPatterns(DEFAULT_CONFIG.enabled_patterns);
      }}><RotateCcw size={15} aria-hidden="true" /> Reset defaults</button>
      {cancel}
      <button type="submit" className="button button-primary" disabled={pending || disabled || Boolean(problem)}>
        {pending ? <LoaderCircle size={16} className="busy-icon" aria-hidden="true" /> : null}
        {pending ? 'Generating…' : 'Generate dataset'}{inline && !pending && <ArrowRight size={16} aria-hidden="true" />}
      </button>
    </div>
    {feedback && <div className="generator-feedback" role="status">{feedback}</div>}
  </form>;
}
