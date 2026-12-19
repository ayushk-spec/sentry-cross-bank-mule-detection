import { BarChart3, CircleAlert } from 'lucide-react';
import { useMemo, useState } from 'react';
import { Bar, BarChart, CartesianGrid, Cell, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis, type TooltipContentProps } from 'recharts';
import type { NameType, ValueType } from 'recharts/types/component/DefaultTooltipContent';
import { useBankComparison } from '../../hooks/useComparison';
import type { BankComparison as BankRow, ComparisonContext } from '../../types/comparison';
import { signed } from '../../utils/comparison';
import { number } from '../../utils/format';
import { EmptyState, Segmented } from '../ui/Controls';

type Mode = 'count' | 'percent';
/** Categorical slots validated for the dark panel surface (#101010): adjacent CVD ΔE ≥ 15, contrast ≥ 3:1. */
const SERIES = [
  { key: 'single_bank_flagged', name: 'Independently flagged', color: '#338ced' },
  { key: 'shared_flagged', name: 'Shared-view flagged', color: '#00a888' },
  { key: 'newly_flagged', name: 'Newly flagged', color: '#9887ef' },
  { key: 'no_longer_flagged', name: 'No longer flagged', color: '#e76624' },
] as const;
type SeriesKey = typeof SERIES[number]['key'];
type Row = { bankId: string; name: string; compared: number; raw: BankRow } & Record<SeriesKey, number>;

const share = (value: number, total: number) => total ? value / total * 100 : 0;
const shown = (value: number, mode: Mode) => mode === 'count' ? number.format(value) : `${value.toFixed(value && value < 1 ? 2 : 1)}%`;

function ChartTooltip({ active, payload, mode }: Pick<TooltipContentProps<ValueType, NameType>, 'active' | 'payload'> & { mode: Mode }) {
  const row = payload?.[0]?.payload as Row | undefined;
  if (!active || !row) return null;
  return <div className="comparison-tooltip chart-tooltip">
    <strong>{row.name}</strong><span>{number.format(row.compared)} compared accounts</span>
    <dl>{SERIES.map((series) => <div key={series.key}><dt><i style={{ background: series.color }} />{series.name}</dt>
      <dd>{number.format(row.raw[series.key])}{mode === 'percent' ? ` · ${shown(row[series.key], 'percent')}` : ''}</dd></div>)}
      <div><dt>Average risk change</dt><dd>{row.raw.average_risk_delta == null ? '—' : `${signed(row.raw.average_risk_delta)} pts`}</dd></div></dl>
    <small>Select to filter the page by this bank</small>
  </div>;
}

export function BankComparison({ context, bankId, onBank }: { context: ComparisonContext; bankId: string; onBank: (bankId: string) => void }) {
  const [mode, setMode] = useState<Mode>('count');
  const result = useBankComparison(context);
  const rows = useMemo<Row[]>(() => (result.data?.items ?? []).map((item) => {
    const values = Object.fromEntries(SERIES.map(({ key }) => [key, mode === 'count' ? item[key] : share(item[key], item.compared_accounts)])) as Record<SeriesKey, number>;
    return { bankId: item.bank_id, name: item.bank_name, compared: item.compared_accounts, raw: item, ...values };
  }), [mode, result.data]);

  return <section className="panel bank-comparison" aria-labelledby="bank-comparison-title">
    <div className="analysis-panel-head"><div><h2 id="bank-comparison-title">Bank comparison</h2>
      <p>{mode === 'count' ? 'Account counts by bank and flag status.' : 'Percent of compared accounts at each bank.'}</p></div>
      <Segmented<Mode> label="Chart values" value={mode} onChange={setMode} options={[{ value: 'count', label: 'Account count' }, { value: 'percent', label: 'Flagged percentage' }]} />
    </div>
    {result.error ? <EmptyState icon={CircleAlert} title="Bank comparison unavailable" action={<button type="button" className="button button-outline" onClick={() => void result.refetch()}>Retry</button>}>{result.error.message}</EmptyState>
      : !result.data ? <div className="bank-chart skeleton" aria-busy="true" />
        : rows.length === 0 ? <EmptyState icon={BarChart3} title="No banks to compare">The comparison has no compatible bank runs.</EmptyState> : <>
          <div className="bank-chart" role="img" aria-label={`Grouped bar chart of ${SERIES.map((series) => series.name.toLowerCase()).join(', ')} accounts for ${rows.length} banks. The table below lists the same values.`}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={rows} layout="vertical" barCategoryGap="14%" barGap={2} margin={{ top: 4, right: 18, bottom: 4, left: 4 }} accessibilityLayer={false}
                onClick={(state) => { const index = Number(state?.activeTooltipIndex); if (Number.isInteger(index) && rows[index]) onBank(rows[index].bankId === bankId ? '' : rows[index].bankId); }}>
                <CartesianGrid horizontal={false} stroke="#272727" />
                <XAxis type="number" allowDecimals={mode === 'percent'} tick={{ fill: '#a4a4a4', fontSize: 12 }} axisLine={{ stroke: '#3a3a3a' }} tickLine={false}
                  tickFormatter={(value: number) => mode === 'count' ? number.format(value) : `${value}%`} />
                <YAxis type="category" dataKey="name" width={112} tick={{ fill: '#d6d6d6', fontSize: 12 }} axisLine={false} tickLine={false} />
                <Tooltip cursor={{ fill: 'rgba(239, 249, 240, 0.05)' }} content={({ active, payload }) => <ChartTooltip active={active} payload={payload} mode={mode} />} isAnimationActive={false} />
                <Legend verticalAlign="top" align="left" height={30} iconType="circle" iconSize={8} itemSorter={(item) => SERIES.findIndex((series) => series.key === item.dataKey)} wrapperStyle={{ fontSize: 12, color: '#d6d6d6' }} />
                {SERIES.map((series) => <Bar key={series.key} dataKey={series.key} name={series.name} fill={series.color} radius={[0, 4, 4, 0]} maxBarSize={14} cursor="pointer">
                  {rows.map((row) => <Cell key={row.bankId} fillOpacity={!bankId || bankId === row.bankId ? 1 : 0.32} />)}
                </Bar>)}
              </BarChart>
            </ResponsiveContainer>
          </div>
          <details className="engine-detail bank-table">
            <summary><span>Show values as a table</span></summary>
            <div className="analysis-table-scroll"><table className="analysis-table">
              <thead><tr><th scope="col">Bank</th><th scope="col">Compared</th>{SERIES.map((series) => <th key={series.key} scope="col">{series.name}</th>)}<th scope="col">Average risk change</th></tr></thead>
              <tbody>{rows.map((row) => <tr key={row.bankId}>
                <td><button type="button" className="analysis-link" aria-pressed={bankId === row.bankId} onClick={() => onBank(bankId === row.bankId ? '' : row.bankId)}>{row.name}</button></td>
                <td>{number.format(row.compared)}</td>
                {SERIES.map((series) => <td key={series.key}>{number.format(row.raw[series.key])} <small>({shown(share(row.raw[series.key], row.compared), 'percent')})</small></td>)}
                <td>{row.raw.average_risk_delta == null ? '—' : `${signed(row.raw.average_risk_delta)} pts`}</td>
              </tr>)}</tbody>
            </table></div>
          </details>
        </>}
  </section>;
}
