import { ArrowUpRight } from 'lucide-react';
import { useMemo } from 'react';
import { Link } from 'react-router';
import { Bar, BarChart, CartesianGrid, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis, type TooltipContentProps } from 'recharts';
import type { NameType, ValueType } from 'recharts/types/component/DefaultTooltipContent';
import type { SweepPoint, ViewComparison } from '../../types/evaluation';
import { benefit, CHART, ppDelta, signedInt } from '../../utils/evaluation';
import { number } from '../../utils/format';

type Row = { name: string; single: number | null; shared: number | null; unit: 'pct' | 'count'; higher: boolean; note?: string };

function fmt(value: number | null, unit: Row['unit']) {
  return value == null ? '—' : unit === 'pct' ? `${value.toFixed(1)}%` : number.format(value);
}

function ChartTooltip({ active, payload }: Pick<TooltipContentProps<ValueType, NameType>, 'active' | 'payload'>) {
  const row = payload?.[0]?.payload as Row | undefined;
  if (!active || !row) return null;
  const diff = row.single == null || row.shared == null ? null : row.shared - row.single;
  return <div className="comparison-tooltip chart-tooltip">
    <strong>{row.name}</strong>
    <dl><div><dt><i style={{ background: CHART.single }} />Single-bank</dt><dd>{fmt(row.single, row.unit)}</dd></div>
      <div><dt><i style={{ background: CHART.shared }} />Shared view</dt><dd>{fmt(row.shared, row.unit)}</dd></div>
      <div><dt>Difference</dt><dd>{diff == null ? '—' : row.unit === 'pct' ? ppDelta(diff) : signedInt(diff)}</dd></div></dl>
    <small>{row.higher ? 'Higher is better' : 'Lower is better'}</small>
  </div>;
}

function GroupedBars({ rows, unit, label }: { rows: Row[]; unit: Row['unit']; label: string }) {
  const max = Math.max(1, ...rows.flatMap((row) => [row.single ?? 0, row.shared ?? 0]));
  return <div className="impact-chart" style={{ height: rows.length * 58 + 36 }} role="img"
    aria-label={`${label}: ${rows.map((row) => `${row.name} single-bank ${fmt(row.single, unit)}, shared ${fmt(row.shared, unit)}`).join('; ')}`}>
    <ResponsiveContainer width="100%" height="100%">
      <BarChart data={rows} layout="vertical" barCategoryGap="22%" barGap={3} margin={{ top: 2, right: 52, bottom: 2, left: 4 }} accessibilityLayer={false}>
        <CartesianGrid horizontal={false} stroke={CHART.grid} />
        <XAxis type="number" domain={unit === 'pct' ? [0, 100] : [0, Math.ceil(max * 1.05)]} allowDecimals={false} tick={{ fill: CHART.tick, fontSize: 12 }}
          axisLine={{ stroke: CHART.axis }} tickLine={false} tickFormatter={(value: number) => unit === 'pct' ? `${value}%` : number.format(value)} />
        <YAxis type="category" dataKey="name" width={128} tick={{ fill: CHART.label, fontSize: 12 }} axisLine={false} tickLine={false} />
        <Tooltip cursor={{ fill: 'rgba(239, 249, 240, 0.05)' }} content={({ active, payload }) => <ChartTooltip active={active} payload={payload} />} isAnimationActive={false} />
        <Bar dataKey="single" name="Single-bank" fill={CHART.single} radius={[0, 5, 5, 0]} maxBarSize={13} animationDuration={500}>
          <LabelList dataKey="single" position="right" formatter={(value) => fmt(value as number | null, unit)} fill={CHART.tick} fontSize={12} />
        </Bar>
        <Bar dataKey="shared" name="Shared view" fill={CHART.shared} radius={[0, 5, 5, 0]} maxBarSize={13} animationDuration={500}>
          <LabelList dataKey="shared" position="right" formatter={(value) => fmt(value as number | null, unit)} fill={CHART.label} fontSize={12} />
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  </div>;
}

/** Single-bank baseline vs shared view on the same accounts. Rates come from the cached sweeps; rings from /comparison. */
export function ViewImpact({ single, shared, comparison, threshold, bankId, bankName }: {
  single?: SweepPoint; shared?: SweepPoint; comparison?: ViewComparison; threshold: number; bankId: string; bankName?: string;
}) {
  const rows = useMemo(() => {
    if (!single || !shared) return null;
    const pct = (value: number | null) => value == null ? null : value * 100;
    const rates: Row[] = [
      { name: 'Precision', single: pct(single.precision), shared: pct(shared.precision), unit: 'pct', higher: true },
      { name: 'Recall', single: pct(single.recall), shared: pct(shared.recall), unit: 'pct', higher: true },
      { name: 'F1 Score', single: pct(single.f1_score), shared: pct(shared.f1_score), unit: 'pct', higher: true },
      { name: 'False positive rate', single: pct(single.false_positive_rate), shared: pct(shared.false_positive_rate), unit: 'pct', higher: false },
    ];
    const ringSingle = comparison?.rings.single_bank.structurally_matched ?? null;
    const ringShared = comparison?.rings.shared.structurally_matched ?? null;
    const counts: Row[] = [
      { name: 'Mules detected', single: single.true_positives, shared: shared.true_positives, unit: 'count', higher: true },
      { name: 'Mules missed', single: single.false_negatives, shared: shared.false_negatives, unit: 'count', higher: false },
      { name: 'Verified rings', single: ringSingle, shared: ringShared, unit: 'count', higher: true, note: 'structurally matched to a planted ring' },
    ];
    return { rates, counts };
  }, [comparison, shared, single]);

  return <section className="panel impact-panel" aria-labelledby="impact-title">
    <div className="analysis-panel-head"><div><h2 id="impact-title">Cross-Bank Impact</h2>
      <p>Same {bankId ? `${bankName ?? bankId}-owned ` : ''}accounts · Threshold {threshold}</p></div>
      <div className="impact-legend"><span><i style={{ background: CHART.single }} />Single-bank</span><span><i style={{ background: CHART.shared }} />Shared view</span>
        <Link className="button button-outline" to={bankId ? `/comparison?bankId=${encodeURIComponent(bankId)}` : '/comparison'}>Open Comparison <ArrowUpRight size={14} /></Link></div>
    </div>
    {!rows ? <div className="impact-skeleton-row"><span className="skeleton" /><span className="skeleton" /></div> : <>
      <div className="impact-charts">
        <div><h3>Rates</h3><GroupedBars rows={rows.rates} unit="pct" label="Rates by view" /></div>
        <div><h3>Accounts and rings</h3><GroupedBars rows={rows.counts.filter((row) => row.single != null)} unit="count" label="Counts by view" /></div>
      </div>
      <div className="analysis-table-scroll">
        <table className="analysis-table evaluation-table impact-table">
          <thead><tr><th scope="col">Metric</th><th scope="col">Single-bank result</th><th scope="col">Shared result</th><th scope="col">Difference</th></tr></thead>
          <tbody>{[...rows.rates, ...rows.counts].map((row) => {
            const diff = row.single == null || row.shared == null ? null : row.shared - row.single;
            const tone = benefit(diff, row.higher);
            return <tr key={row.name}><th scope="row">{row.name}{row.note && <small>{row.note}</small>}</th>
              <td>{fmt(row.single, row.unit)}</td><td>{fmt(row.shared, row.unit)}</td>
              <td><span className={`eval-change eval-${tone}`}>{diff == null ? '—' : row.unit === 'pct' ? ppDelta(diff) : signedInt(diff)}</span>
                <small className="direction-hint">{row.higher ? 'higher is better' : 'lower is better'}</small></td></tr>;
          })}</tbody>
        </table>
      </div>
    </>}
  </section>;
}
