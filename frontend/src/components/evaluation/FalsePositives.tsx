import { CircleAlert } from 'lucide-react';
import { useMemo, useState } from 'react';
import { Bar, BarChart, CartesianGrid, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis, type TooltipContentProps } from 'recharts';
import type { NameType, ValueType } from 'recharts/types/component/DefaultTooltipContent';
import type { FalsePositiveBreakdown, FalsePositiveGroup } from '../../types/evaluation';
import { CHART, percent, reasonLabel } from '../../utils/evaluation';
import { number } from '../../utils/format';
import { EmptyState, Segmented } from '../ui/Controls';

type Unit = 'rate' | 'count';
type Row = { name: string; single: number; shared: number; raw: FalsePositiveGroup };

function ChartTooltip({ active, payload }: Pick<TooltipContentProps<ValueType, NameType>, 'active' | 'payload'>) {
  const row = payload?.[0]?.payload as Row | undefined;
  if (!active || !row) return null;
  const { raw } = row;
  const reasons = raw.shared.top_reason_codes.length ? raw.shared.top_reason_codes : raw.single_bank.top_reason_codes;
  return <div className="comparison-tooltip chart-tooltip">
    <strong>{raw.label}</strong><span>{number.format(raw.legitimate_accounts)} legitimate accounts</span>
    <dl><div><dt><i style={{ background: CHART.single }} />Single-bank flagged</dt><dd>{number.format(raw.single_bank.incorrectly_flagged)} · {percent(raw.single_bank.false_positive_rate)}</dd></div>
      <div><dt><i style={{ background: CHART.shared }} />Shared flagged</dt><dd>{number.format(raw.shared.incorrectly_flagged)} · {percent(raw.shared.false_positive_rate)}</dd></div>
      <div><dt>Median risk score</dt><dd>{raw.shared.median_risk_score ?? '—'}</dd></div></dl>
    {reasons.length > 0 ? <small>Most common reasons: {reasons.slice(0, 3).map((reason) => `${reasonLabel(reason.code)} (${reason.false_positives})`).join(', ')}</small>
      : <small>No incorrect flags in this group at this threshold.</small>}
  </div>;
}

export function FalsePositives({ data, error, loading, onRetry }: { data?: FalsePositiveBreakdown; error?: Error | null; loading: boolean; onRetry: () => void }) {
  const [unit, setUnit] = useState<Unit>('rate');
  const rows = useMemo<Row[]>(() => (data?.items ?? []).map((item) => ({
    name: item.label.replace(' accounts', '').replace('Ordinary users', 'Ordinary'),
    single: unit === 'rate' ? (item.single_bank.false_positive_rate ?? 0) * 100 : item.single_bank.incorrectly_flagged,
    shared: unit === 'rate' ? (item.shared.false_positive_rate ?? 0) * 100 : item.shared.incorrectly_flagged,
    raw: item,
  })), [data, unit]);
  const none = rows.length > 0 && rows.every((row) => row.raw.single_bank.incorrectly_flagged === 0 && row.raw.shared.incorrectly_flagged === 0);
  const show = (value: number) => unit === 'rate' ? `${value.toFixed(1)}%` : number.format(value);

  return <section className="panel fp-panel" aria-labelledby="fp-title" aria-busy={loading}>
    <div className="analysis-panel-head"><div><h2 id="fp-title">False Positives by Account Type</h2>
      <p>Legitimate accounts flagged in error.{data ? ` Threshold ${data.threshold}.` : ''}</p></div>
      <Segmented<Unit> label="False positive values" value={unit} onChange={setUnit} options={[{ value: 'rate', label: 'FP rate' }, { value: 'count', label: 'Count' }]} />
    </div>
    {error ? <EmptyState icon={CircleAlert} title="False positives unavailable" action={<button type="button" className="button button-outline" onClick={onRetry}>Retry</button>}>{error.message}</EmptyState>
      : !data ? <div className="fp-chart skeleton" /> : <>
        <div className="fp-chart" role="img" aria-label={`False positives by account type, ${unit === 'rate' ? 'rate' : 'count'}: ${rows.map((row) => `${row.name} single ${show(row.single)}, shared ${show(row.shared)}`).join('; ')}`}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={rows} layout="vertical" barCategoryGap="24%" barGap={3} margin={{ top: 2, right: 46, bottom: 2, left: 4 }} accessibilityLayer={false}>
              <CartesianGrid horizontal={false} stroke={CHART.grid} />
              <XAxis type="number" allowDecimals={unit === 'rate'} domain={[0, (max: number) => Math.max(unit === 'rate' ? 5 : 4, Math.ceil(max * 1.1))]} tick={{ fill: CHART.tick, fontSize: 12 }}
                axisLine={{ stroke: CHART.axis }} tickLine={false} tickFormatter={(value: number) => unit === 'rate' ? `${value}%` : number.format(value)} />
              <YAxis type="category" dataKey="name" width={84} tick={{ fill: CHART.label, fontSize: 12 }} axisLine={false} tickLine={false} />
              <Tooltip cursor={{ fill: 'rgba(239, 249, 240, 0.05)' }} content={({ active, payload }) => <ChartTooltip active={active} payload={payload} />} isAnimationActive={false} />
              <Bar dataKey="single" name="Single-bank" fill={CHART.single} radius={[0, 5, 5, 0]} maxBarSize={12} animationDuration={500} minPointSize={2}>
                <LabelList dataKey="single" position="right" formatter={(value) => show(Number(value))} fill={CHART.tick} fontSize={11.5} /></Bar>
              <Bar dataKey="shared" name="Shared view" fill={CHART.shared} radius={[0, 5, 5, 0]} maxBarSize={12} animationDuration={500} minPointSize={2}>
                <LabelList dataKey="shared" position="right" formatter={(value) => show(Number(value))} fill={CHART.label} fontSize={11.5} /></Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
        <div className="analysis-table-scroll"><table className="analysis-table compact-table">
          <thead><tr><th scope="col">Type</th><th scope="col">Legitimate</th><th scope="col">Single-bank FP</th><th scope="col">Shared FP</th></tr></thead>
          <tbody>{data.items.map((item) => <tr key={item.account_type}><th scope="row">{item.label}</th><td>{number.format(item.legitimate_accounts)}</td>
            <td>{number.format(item.single_bank.incorrectly_flagged)} <small>({percent(item.single_bank.false_positive_rate)})</small></td>
            <td>{number.format(item.shared.incorrectly_flagged)} <small>({percent(item.shared.false_positive_rate)})</small></td></tr>)}</tbody>
        </table></div>
        {none && <p className="analysis-panel-message">No false positives at this threshold.</p>}
      </>}
  </section>;
}
