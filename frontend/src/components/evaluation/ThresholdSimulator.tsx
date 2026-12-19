import { Minus, Plus, RotateCcw, Sparkles } from 'lucide-react';
import { useEffect, useState } from 'react';
import type { OptimalThreshold, SweepPoint } from '../../types/evaluation';
import { percent, ppDelta, ratioDiffPp } from '../../utils/evaluation';
import { number } from '../../utils/format';
import { Tooltip } from '../ui/Tooltip';
import { AnimatedNumber } from './AnimatedNumber';

/** Position on the range track, compensating for the 20px thumb so markers line up with the thumb centre. */
const trackPosition = (value: number) => `calc(${value}% + ${10 - value * 0.2}px)`;

function plural(count: number, one: string, many: string) {
  return `${number.format(count)} ${count === 1 ? one : many}`;
}

/** Plain-language change versus the default threshold, computed only from sweep counts. */
function ImpactSummary({ point, base, threshold, defaultThreshold }: { point: SweepPoint; base: SweepPoint; threshold: number; defaultThreshold: number }) {
  if (threshold === defaultThreshold) {
    return <ul className="impact-list">
      <li>Default {defaultThreshold} · <strong>{number.format(point.flagged_accounts)}</strong> flagged:
        {' '}{plural(point.true_positives, 'mule account', 'mule accounts')} and {plural(point.false_positives, 'legitimate account', 'legitimate accounts')}.</li>
      <li>{plural(point.false_negatives, 'mule account is', 'mule accounts are')} below the threshold.</li>
    </ul>;
  }
  const tp = point.true_positives - base.true_positives;
  const fp = point.false_positives - base.false_positives;
  const recall = ratioDiffPp(point.recall, base.recall);
  const precision = ratioDiffPp(point.precision, base.precision);
  const f1 = ratioDiffPp(point.f1_score, base.f1_score);
  const rings = point.rings_with_flagged_member != null && base.rings_with_flagged_member != null ? point.rings_with_flagged_member - base.rings_with_flagged_member : null;
  const tpText = tp === 0 ? 'The same mule accounts are detected' : tp > 0 ? `${plural(tp, 'additional mule account', 'additional mule accounts')} detected` : `${plural(-tp, 'fewer mule account', 'fewer mule accounts')} detected`;
  const fpText = fp === 0 ? 'no change in legitimate accounts flagged' : fp > 0 ? `${plural(fp, 'additional legitimate account', 'additional legitimate accounts')} flagged` : `${plural(-fp, 'fewer legitimate account', 'fewer legitimate accounts')} flagged`;
  const move = (value: number | null, name: string) => value == null ? `${name} is unavailable at one of the two thresholds`
    : Math.abs(value) < 0.05 ? `${name} is unchanged` : `${name} ${value > 0 ? 'increased' : 'decreased'} by ${ppDelta(Math.abs(value)).replace('+', '')}`;
  return <ul className="impact-list">
    <li><span className={`impact-dot ${tp > 0 ? 'eval-good' : tp < 0 ? 'eval-bad' : 'eval-flat'}`} />{tpText}; <span className={`impact-dot ${fp < 0 ? 'eval-good' : fp > 0 ? 'eval-bad' : 'eval-flat'}`} />{fpText}.</li>
    <li>{move(recall, 'Recall')}. {move(precision, 'Precision')}. {move(f1, 'F1')}.</li>
    {rings != null && rings !== 0 && <li>{plural(Math.abs(rings), 'planted ring', 'planted rings')} {rings > 0 ? 'gain' : 'lose'} at least one flagged member.</li>}
    {tp > 0 && fp > 0 || tp < 0 && fp < 0 ? <li className="impact-note">More detections can mean more false positives.</li> : null}
  </ul>;
}

export function ThresholdSimulator({ threshold, defaultThreshold, point, base, optimal, onChange }: {
  threshold: number; defaultThreshold: number; point?: SweepPoint; base?: SweepPoint;
  optimal?: OptimalThreshold; onChange: (value: number) => void;
}) {
  const [draft, setDraft] = useState(String(threshold));
  useEffect(() => setDraft(String(threshold)), [threshold]);
  const suggestion = optimal?.candidates.find((candidate) => candidate.criterion === 'highest_f1' && candidate.threshold != null);
  const exploratory = optimal?.methodology !== 'independent_validation';
  const commit = () => {
    const parsed = Number(draft);
    if (draft.trim() !== '' && Number.isFinite(parsed)) onChange(parsed);
    else setDraft(String(threshold));
  };

  return <section className="panel threshold-panel" aria-labelledby="threshold-title">
    <div className="threshold-top">
      <div>
        <h2 id="threshold-title">Evaluation threshold <Tooltip label="About the evaluation threshold"
          content="Scores at or above this threshold count as flagged for evaluation. Detection runs, stored scores, alerts, investigation results, and the operational threshold stay the same.">
          <span aria-hidden="true">i</span></Tooltip></h2>
        <p>Operational threshold <strong>{defaultThreshold}</strong>.</p>
      </div>
      <div className="threshold-value" aria-hidden="true"><strong><AnimatedNumber value={threshold} format={(v) => String(Math.round(v))} duration={200} /></strong><span>/100</span></div>
    </div>

    <div className="threshold-control">
      <button type="button" className="icon-button" aria-label="Decrease threshold by 1" disabled={threshold <= 0} onClick={() => onChange(threshold - 1)}><Minus size={14} /></button>
      <div className="threshold-slider"><div className="threshold-track">
        <input type="range" min={0} max={100} step={1} value={threshold} aria-label="Evaluation risk threshold"
          aria-valuetext={`${threshold} out of 100`} onChange={(event) => onChange(Number(event.target.value))} />
        <span className="threshold-marker marker-default" style={{ left: trackPosition(defaultThreshold) }} title={`Default ${defaultThreshold}`}><i /><em>Default</em></span>
        {suggestion?.threshold != null && <span className="threshold-marker marker-suggested" style={{ left: trackPosition(suggestion.threshold) }} title={`Suggested ${suggestion.threshold}`}><i /><em>Best F1</em></span>}
      </div>
      <div className="threshold-scale"><span>0</span>
        <button type="button" className="button button-quiet" onClick={() => onChange(defaultThreshold)} disabled={threshold === defaultThreshold}><RotateCcw size={13} aria-hidden="true" /> Reset</button>
        <span>100</span></div></div>
      <button type="button" className="icon-button" aria-label="Increase threshold by 1" disabled={threshold >= 100} onClick={() => onChange(threshold + 1)}><Plus size={14} /></button>
      <label className="threshold-input"><span className="sr-only">Threshold value</span>
        <input type="number" inputMode="numeric" min={0} max={100} step={1} value={draft} onChange={(event) => setDraft(event.target.value)}
          onBlur={commit} onKeyDown={(event) => { if (event.key === 'Enter') commit(); }} /></label>
    </div>

    <div className="threshold-impact">
      <div className="impact-main" aria-live="polite"><div className="impact-head"><strong>At threshold {threshold}</strong>
        {point && <span>{number.format(point.flagged_accounts)} flagged · recall {percent(point.recall)} · precision {percent(point.precision)}</span>}</div>
      {point && base ? <ImpactSummary point={point} base={base} threshold={threshold} defaultThreshold={defaultThreshold} /> : <span className="skeleton impact-skeleton" />}</div>
      {suggestion?.threshold != null && <div className="suggestion">
        <button type="button" className="button button-outline" onClick={() => onChange(suggestion.threshold!)} disabled={threshold === suggestion.threshold}>
          <Sparkles size={14} aria-hidden="true" /> Try threshold {suggestion.threshold}</button>
        <span><strong>{suggestion.title}</strong>: {suggestion.explanation}{' '}
          <span className={`method-chip ${exploratory ? 'method-exploratory' : 'method-validated'}`}>{exploratory ? 'Exploratory · in-sample' : 'Independently validated'}</span>
          <Tooltip label="About the suggested threshold" content={<>{optimal?.methodology_note} Suggestions are never applied to operational detection.</>}><span aria-hidden="true">?</span></Tooltip></span>
      </div>}
    </div>
  </section>;
}
