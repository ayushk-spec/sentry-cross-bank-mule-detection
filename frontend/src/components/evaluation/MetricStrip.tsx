import type { SweepPoint } from '../../types/evaluation';
import { benefit, HIGHER_IS_BETTER, METRIC_INFO, percent, ppDelta, ratioDiffPp, undefinedReason, type MetricKey } from '../../utils/evaluation';
import { Tooltip } from '../ui/Tooltip';
import { AnimatedNumber } from './AnimatedNumber';

const KEYS: MetricKey[] = ['precision', 'recall', 'f1_score', 'accuracy', 'false_positive_rate'];
const pct1 = (ratio: number) => `${(ratio * 100).toFixed(1)}%`;

/** One row of five metric cells, as in the wireframe. Accuracy and FPR are set quieter: the dataset is imbalanced. */
export function MetricStrip({ point, base, threshold, defaultThreshold, viewLabel }: {
  point?: SweepPoint; base?: SweepPoint; threshold: number; defaultThreshold: number; viewLabel: string;
}) {
  if (!point) return <section className="panel kpi-strip" aria-busy="true" aria-label="Evaluation metrics">
    {KEYS.map((key) => <div key={key} className="kpi-cell"><span className="skeleton kpi-skeleton-label" /><span className="skeleton kpi-skeleton-value" /></div>)}
  </section>;
  const moved = threshold !== defaultThreshold && base;
  return <section className="panel kpi-strip eval-kpis" aria-label={`Evaluation metrics, ${viewLabel}, threshold ${threshold}`}>
    {KEYS.map((key) => {
      const info = METRIC_INFO[key];
      const value = point[key];
      const reason = undefinedReason(key, point);
      const change = moved ? ratioDiffPp(value, base[key]) : null;
      const tone = benefit(change, HIGHER_IS_BETTER[key]);
      const secondary = key === 'accuracy' || key === 'false_positive_rate';
      return <div key={key} className={`kpi-cell eval-kpi${secondary ? ' eval-kpi-secondary' : ''}`}>
        <span className="kpi-label">{info.label}<Tooltip label={`About ${info.label}`} content={info.help}><span aria-hidden="true">i</span></Tooltip></span>
        <strong className={value == null ? 'metric-unavailable' : undefined} aria-live="polite">
          {value == null ? 'Unavailable' : <AnimatedNumber value={value} format={pct1} />}
        </strong>
        {value != null && <span className={`eval-meter${key === 'false_positive_rate' ? ' eval-meter-inverse' : ''}`} aria-hidden="true"><i style={{ width: `${Math.max(1, value * 100)}%` }} /></span>}
        <small>{value == null ? reason
          : moved ? <><span className={`eval-change eval-${tone}`}>{ppDelta(change)}</span> vs default {defaultThreshold} ({percent(base[key])})</>
            : ''}</small>
      </div>;
    })}
  </section>;
}
