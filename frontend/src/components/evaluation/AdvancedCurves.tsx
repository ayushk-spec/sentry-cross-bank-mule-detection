import { CircleAlert } from 'lucide-react';
import { useMemo } from 'react';
import { CartesianGrid, Legend, Line, LineChart, ReferenceDot, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import type { CurvesResponse, SweepPoint } from '../../types/evaluation';
import { CHART, percent } from '../../utils/evaluation';
import { EmptyState } from '../ui/Controls';

type Pt = { x: number; y: number; threshold: number | null };

const axis = { tick: { fill: CHART.tick, fontSize: 12 }, axisLine: { stroke: CHART.axis }, tickLine: false } as const;
const pctTick = (value: number) => `${Math.round(value * 100)}%`;
const auc = (value: number | null | undefined) => value == null ? 'n/a' : value.toFixed(3);

function CurveChart({ title, xLabel, yLabel, single, shared, baseline, points, legendNames }: {
  title: string; xLabel: string; yLabel: string; single: Pt[]; shared: Pt[]; baseline: { kind: 'diagonal' } | { kind: 'horizontal'; y: number | null };
  points: { single?: { x: number | null; y: number | null }; shared?: { x: number | null; y: number | null } }; legendNames: [string, string];
}) {
  return <div className="curve-card">
    <h3>{title}</h3>
    <div className="curve-chart" role="img" aria-label={`${title}: ${legendNames.join(' and ')}`}>
      <ResponsiveContainer width="100%" height="100%">
        <LineChart margin={{ top: 8, right: 14, bottom: 18, left: 0 }} accessibilityLayer={false}>
          <CartesianGrid stroke={CHART.grid} />
          <XAxis type="number" dataKey="x" domain={[0, 1]} ticks={[0, 0.25, 0.5, 0.75, 1]} tickFormatter={pctTick} {...axis}
            label={{ value: xLabel, position: 'insideBottom', offset: -10, fill: CHART.tick, fontSize: 12 }} />
          <YAxis type="number" dataKey="y" domain={[0, 1]} ticks={[0, 0.25, 0.5, 0.75, 1]} tickFormatter={pctTick} width={58} {...axis}
            label={{ value: yLabel, angle: -90, position: 'insideLeft', offset: 2, fill: CHART.tick, fontSize: 12, style: { textAnchor: 'middle' } }} />
          <Tooltip isAnimationActive={false} cursor={{ stroke: '#5a5a5a' }} content={({ active, payload }) => {
            const item = payload?.[0];
            const row = item?.payload as Pt | undefined;
            if (!active || !row) return null;
            return <div className="comparison-tooltip chart-tooltip"><strong>{item?.name}</strong>
              <dl><div><dt>{xLabel}</dt><dd>{percent(row.x)}</dd></div><div><dt>{yLabel}</dt><dd>{percent(row.y)}</dd></div>
                <div><dt>Score threshold</dt><dd>{row.threshold ?? '—'}</dd></div></dl></div>;
          }} />
          <Legend verticalAlign="top" align="left" height={26} iconType="plainline" iconSize={14} wrapperStyle={{ fontSize: 12.5, color: CHART.label }} />
          {baseline.kind === 'diagonal'
            ? <ReferenceLine segment={[{ x: 0, y: 0 }, { x: 1, y: 1 }]} stroke="#5a5a5a" strokeDasharray="4 4" label={{ value: 'Random', position: 'insideBottomRight', fill: CHART.tick, fontSize: 11 }} />
            : baseline.y != null && <ReferenceLine y={baseline.y} stroke="#5a5a5a" strokeDasharray="4 4" label={{ value: `Prevalence ${percent(baseline.y)}`, position: 'insideTopRight', fill: CHART.tick, fontSize: 11 }} />}
          <Line data={single} dataKey="y" name={legendNames[0]} type="linear" stroke={CHART.single} strokeWidth={2} strokeDasharray="6 4" dot={false} isAnimationActive={false} />
          <Line data={shared} dataKey="y" name={legendNames[1]} type="linear" stroke={CHART.shared} strokeWidth={2} dot={false} isAnimationActive={false} />
          {points.single?.x != null && points.single.y != null && <ReferenceDot x={points.single.x} y={points.single.y} r={5} fill={CHART.single} stroke="#101010" strokeWidth={2} />}
          {points.shared?.x != null && points.shared.y != null && <ReferenceDot x={points.shared.x} y={points.shared.y} r={5} fill={CHART.shared} stroke="#101010" strokeWidth={2} />}
        </LineChart>
      </ResponsiveContainer>
    </div>
  </div>;
}

/** ROC and precision-recall curves from continuous scores. Curve geometry is drawn as measured (straight segments). */
export function AdvancedCurves({ data, error, single, shared, threshold, onRetry }: {
  data?: CurvesResponse; error?: Error | null; single?: SweepPoint; shared?: SweepPoint; threshold: number; onRetry: () => void;
}) {
  const curves = useMemo(() => {
    if (!data) return null;
    const roc = (view: 'single_bank' | 'shared') => data[view].roc_curve.flatMap((p) => p.false_positive_rate != null && p.true_positive_rate != null
      ? [{ x: p.false_positive_rate, y: p.true_positive_rate, threshold: p.threshold }] : []).sort((a, b) => a.x - b.x || a.y - b.y);
    const pr = (view: 'single_bank' | 'shared') => data[view].precision_recall_curve.flatMap((p) => p.recall != null && p.precision != null
      ? [{ x: p.recall, y: p.precision, threshold: p.threshold }] : []).sort((a, b) => a.x - b.x || b.y - a.y);
    return { rocSingle: roc('single_bank'), rocShared: roc('shared'), prSingle: pr('single_bank'), prShared: pr('shared') };
  }, [data]);

  if (error) return <EmptyState icon={CircleAlert} title="Curves unavailable" action={<button type="button" className="button button-outline" onClick={onRetry}>Retry</button>}>{error.message}</EmptyState>;
  if (!data || !curves) return <div className="curve-grid"><div className="curve-chart skeleton" /><div className="curve-chart skeleton" /></div>;
  return <>
    <div className="curve-grid">
      <CurveChart title="ROC Curve" xLabel="False positive rate" yLabel="True positive rate" single={curves.rocSingle} shared={curves.rocShared}
        baseline={{ kind: 'diagonal' }} legendNames={[`Single-bank · AUC ${auc(data.single_bank.roc_auc)}`, `Shared · AUC ${auc(data.shared.roc_auc)}`]}
        points={{ single: { x: single?.false_positive_rate ?? null, y: single?.recall ?? null }, shared: { x: shared?.false_positive_rate ?? null, y: shared?.recall ?? null } }} />
      <CurveChart title="Precision-Recall Curve" xLabel="Recall" yLabel="Precision" single={curves.prSingle} shared={curves.prShared}
        baseline={{ kind: 'horizontal', y: data.precision_recall_baseline }} legendNames={[`Single-bank · AP ${auc(data.single_bank.average_precision)}`, `Shared · AP ${auc(data.shared.average_precision)}`]}
        points={{ single: { x: single?.recall ?? null, y: single?.precision ?? null }, shared: { x: shared?.recall ?? null, y: shared?.precision ?? null } }} />
    </div>
    <p className="analysis-panel-message">Dots mark threshold {threshold}.</p>
  </>;
}
