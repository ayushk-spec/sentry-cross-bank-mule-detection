import { useMemo, useState } from 'react';
import { CartesianGrid, Line, LineChart, ReferenceDot, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis, type TooltipContentProps } from 'recharts';
import type { NameType, ValueType } from 'recharts/types/component/DefaultTooltipContent';
import type { SweepPoint } from '../../types/evaluation';
import { CHART, percent } from '../../utils/evaluation';
import { number } from '../../utils/format';

const SERIES = [
  { key: 'precision', name: 'Precision', color: CHART.precision, dash: undefined },
  { key: 'recall', name: 'Recall', color: CHART.recall, dash: '6 4' },
  { key: 'f1', name: 'F1 Score', color: CHART.f1, dash: undefined },
] as const;
type Key = typeof SERIES[number]['key'];
type Row = { threshold: number; precision: number | null; recall: number | null; f1: number | null; raw: SweepPoint };

function ChartTooltip({ active, payload }: Pick<TooltipContentProps<ValueType, NameType>, 'active' | 'payload'>) {
  const row = payload?.[0]?.payload as Row | undefined;
  if (!active || !row) return null;
  return <div className="comparison-tooltip chart-tooltip">
    <strong>Threshold {row.threshold}</strong>
    <dl>{SERIES.map((series) => <div key={series.key}><dt><i style={{ background: series.color }} />{series.name}</dt>
      <dd>{percent(series.key === 'f1' ? row.raw.f1_score : row.raw[series.key])}</dd></div>)}
      <div><dt>Flagged</dt><dd>{number.format(row.raw.flagged_accounts)}</dd></div></dl>
    <small>Click to move the threshold here</small>
  </div>;
}

export function ThresholdChart({ points, threshold, defaultThreshold, onThreshold }: {
  points?: SweepPoint[]; threshold: number; defaultThreshold: number; onThreshold: (value: number) => void;
}) {
  const [hidden, setHidden] = useState<Set<Key>>(new Set());
  const rows = useMemo<Row[]>(() => (points ?? []).map((point) => ({
    threshold: point.threshold,
    precision: point.precision == null ? null : point.precision * 100,
    recall: point.recall == null ? null : point.recall * 100,
    f1: point.f1_score == null ? null : point.f1_score * 100,
    raw: point,
  })), [points]);
  const best = useMemo(() => rows.reduce<Row | undefined>((top, row) => row.f1 != null && (top?.f1 == null || row.f1 > top.f1) ? row : top, undefined), [rows]);
  const toggle = (key: Key) => setHidden((current) => {
    const next = new Set(current);
    if (next.has(key)) next.delete(key); else next.add(key);
    return next;
  });

  return <section className="panel line-panel" aria-labelledby="line-title">
    <div className="analysis-panel-head"><div><h2 id="line-title">Precision / Recall / F1</h2></div></div>
    <div className="chart-legend" role="group" aria-label="Show or hide lines">
      {SERIES.map((series) => <button key={series.key} type="button" aria-pressed={!hidden.has(series.key)} onClick={() => toggle(series.key)}>
        <i style={{ background: series.color }} className={series.dash ? 'legend-dashed' : undefined} />{series.name}</button>)}
      {best && <span className="legend-best"><i />Best F1 at {best.threshold}</span>}
    </div>
    {!points ? <div className="line-chart skeleton" aria-busy="true" /> : <div className="line-chart" role="img"
      aria-label={`Line chart of precision, recall and F1 against risk threshold. Current threshold ${threshold}. ${best ? `Highest F1 ${percent(best.raw.f1_score)} at threshold ${best.threshold}.` : ''}`}>
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={rows} margin={{ top: 22, right: 14, bottom: 2, left: -8 }} accessibilityLayer={false} style={{ cursor: 'crosshair' }}
          onClick={(state) => { const value = Number(state?.activeLabel); if (Number.isFinite(value)) onThreshold(value); }}>
          <CartesianGrid vertical={false} stroke={CHART.grid} />
          <XAxis dataKey="threshold" type="number" domain={[0, 100]} ticks={[0, 20, 40, 60, 80, 100]} tick={{ fill: CHART.tick, fontSize: 12 }} axisLine={{ stroke: CHART.axis }} tickLine={false} />
          <YAxis domain={[0, 100]} ticks={[0, 25, 50, 75, 100]} tickFormatter={(value: number) => `${value}%`} tick={{ fill: CHART.tick, fontSize: 12 }} axisLine={false} tickLine={false} width={44} />
          <Tooltip content={({ active, payload }) => <ChartTooltip active={active} payload={payload} />} cursor={{ stroke: '#5a5a5a', strokeWidth: 1 }} isAnimationActive={false} />
          <ReferenceLine x={defaultThreshold} stroke="#5a5a5a" strokeDasharray="3 4" label={{ value: 'Default', position: 'insideTopLeft', fill: CHART.tick, fontSize: 11 }} />
          <ReferenceLine x={threshold} stroke={CHART.shared} strokeWidth={1.5} label={{ value: String(threshold), position: 'top', fill: CHART.shared, fontSize: 12 }} />
          {SERIES.map((series) => <Line key={series.key} dataKey={series.key} name={series.name} type="monotone" stroke={series.color} strokeWidth={series.key === 'f1' ? 2.5 : 2}
            strokeDasharray={series.dash} strokeLinecap="round" dot={false} activeDot={{ r: 4, strokeWidth: 2, stroke: '#101010' }} connectNulls={false}
            hide={hidden.has(series.key)} isAnimationActive={false} />)}
          {best?.f1 != null && !hidden.has('f1') && <ReferenceDot x={best.threshold} y={best.f1} r={5} fill={CHART.f1} stroke="#101010" strokeWidth={2} />}
        </LineChart>
      </ResponsiveContainer>
    </div>}
  </section>;
}
