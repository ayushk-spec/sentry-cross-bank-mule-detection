import { ChevronDown } from 'lucide-react';
import type { CSSProperties } from 'react';
import type { AccountDetection, Fingerprint } from '../../types/detection';
import { label, numeric, riskTone, scoreText } from '../../utils/detection';
import { formatPercent, formatRupees, formatSimulationTime, number } from '../../utils/format';

type Formatter = (value: number) => string;
const raw: Formatter = (value) => number.format(value);
const hours: Formatter = (value) => `${raw(value)} h`;
const ratio: Formatter = (value) => formatPercent(value * 100);
const precise = new Intl.NumberFormat('en-IN', { maximumSignificantDigits: 5 });
const calendarDate = new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: 'short', timeZone: 'UTC' });
const dateLabel = (value: string) => calendarDate.format(new Date(`${value.slice(0, 10)}T00:00:00Z`));

type Metric = [key: string, name: string, format?: Formatter];

const BEHAVIOUR: Metric[] = [
  ['anomaly_score', 'Isolation Forest anomaly'], ['tx_per_day', 'Transactions per day'], ['holding_hours_median', 'Median holding time', hours],
  ['retention_ratio', 'Retained share of inflows', ratio], ['burst_ratio', 'Peak activity ratio', (value) => `${raw(value)}×`], ['connected_banks', 'Connected banks'],
];
const GRAPH: Metric[] = [
  ['in_degree', 'In-degree'], ['out_degree', 'Out-degree'], ['unique_neighbours', 'Unique counterparties'],
  ['cross_bank_edges', 'Cross-bank connections'], ['community_size', 'Community size'], ['pagerank', 'PageRank', (value) => precise.format(value)],
];
const FINGERPRINT: Metric[] = [
  ['daily_transactions', 'Daily transaction frequency'], ['average_amount', 'Average transaction value', formatRupees],
  ['daily_unique_counterparties', 'Daily unique counterparties'], ['median_holding_hours', 'Median holding time', hours],
  ['retention_ratio', 'Fund retention ratio', ratio], ['connected_banks', 'Connected banks'], ['activity_variability', 'Activity variability'],
];
const BEHAVIOUR_INDICATORS = ['anomaly', 'pass_through', 'activity_surge', 'dormant_reactivation', 'velocity', 'shared_device', 'location_spread'];
const GRAPH_INDICATORS = ['gat', 'rbf', 'cal', 'cbl', 'context'];
const indicatorTitle = (key: string) => ['gat', 'rbf', 'cal', 'cbl'].includes(key) ? key.toUpperCase() : label(key);

function Engine({ title, score, evidence, fields, indicators, components }: {
  title: string; score: number | null; evidence: Record<string, unknown>; fields: Metric[]; indicators: string[]; components: Record<string, unknown>;
}) {
  return <details className="engine-detail">
    <summary><div className="engine-summary"><div><strong>{title}</strong><span>{score == null ? 'Unavailable' : `${scoreText(score)}/100`}</span></div>
      {score != null && <span className="engine-progress"><i style={{ width: `${score}%` }} /></span>}</div><ChevronDown size={16} /></summary>
    <dl className="analysis-facts">
      {fields.map(([key, name, format = raw]) => {
        const value = numeric(evidence[key]);
        return <div key={key}><dt>{name}</dt><dd>{value == null ? '—' : format(value)}</dd></div>;
      })}
    </dl>
    <dl className="analysis-facts engine-indicators">
      {indicators.flatMap((key) => {
        const points = numeric(components[`contrib_${key}`]);
        return points != null && points > 0 ? [<div key={key}><dt>{indicatorTitle(key)}</dt><dd>{raw(points)} pts</dd></div>] : [];
      })}
    </dl>
  </details>;
}

export function RiskBreakdown({ detail }: { detail: AccountDetection }) {
  const { combined_score, threshold, risk_level } = detail;
  const tone = riskTone(combined_score, threshold, risk_level);
  return <section className="panel risk-breakdown" aria-labelledby="risk-breakdown-title">
    <div className="analysis-panel-head"><div><h2 id="risk-breakdown-title">Risk breakdown</h2><p>Combined score and engine signals</p></div></div>
    <div className={`risk-dial risk-tone-${tone}`} style={{ '--risk-progress': `${combined_score}%` } as CSSProperties}>
      <div className="risk-dial-centre"><strong>{scoreText(combined_score)}</strong><span>out of 100</span></div>
    </div>
    <div className="risk-dial-caption"><span className={`analysis-risk-pill risk-tone-${tone}`}><i />{label(risk_level)} risk</span><span>Flag at {scoreText(threshold)}</span></div>
    <Engine title="Behavioural engine" score={detail.behaviour_score} fields={BEHAVIOUR} indicators={BEHAVIOUR_INDICATORS}
      evidence={{ ...detail.feature_values, anomaly_score: detail.anomaly_score }} components={detail.component_scores} />
    <Engine title="Graph engine" score={detail.graph_score} fields={GRAPH} indicators={GRAPH_INDICATORS} evidence={detail.feature_values} components={detail.component_scores} />
    <p className="risk-review-note">{detail.evidence_complete ? 'Risk scores are indicators for human review.' : 'Engine evidence is incomplete. Review the available signals.'}</p>
  </section>;
}

function displayChange(before: number | null, after: number | null, sufficient: boolean) {
  if (!sufficient || before == null || after == null) return '—';
  if (before === 0) return after > 0 ? 'New activity' : '—';
  const change = (after - before) / Math.abs(before) * 100;
  return `${change > 0 ? '+' : ''}${formatPercent(change)}`;
}

export function BehaviouralFingerprint({ data, error, onRetry }: { data?: Fingerprint; error?: Error | null; onRetry: () => void }) {
  const windows = data?.windows;
  return <section className="panel fingerprint-panel" aria-labelledby="fingerprint-title">
    <div className="analysis-panel-head"><div><h2 id="fingerprint-title">Behavioural fingerprint</h2><p>Historical and recent activity in this visibility scope</p></div></div>
    {error || !data || !windows ? <div className="analysis-panel-message" role={error ? 'alert' : 'status'}>
      {error ? error.message : 'Loading behavioural fingerprint…'} {error && <button className="button button-outline" type="button" onClick={onRetry}>Retry</button>}
    </div> : <>
      <div className="fingerprint-windows"><span title={`${formatSimulationTime(windows.baseline_start)} to ${formatSimulationTime(windows.recent_start)}`}><i />Historical · {windows.baseline_days} days · {dateLabel(windows.baseline_start)}–{dateLabel(windows.recent_start)}</span>
        <span title={`${formatSimulationTime(windows.recent_start)} to ${formatSimulationTime(windows.as_of)}`}><i />Recent · {windows.recent_days} days · {dateLabel(windows.recent_start)}–{dateLabel(windows.as_of)}</span></div>
      {!data.history_sufficient && <p className="analysis-panel-message">There is insufficient historical activity for a percentage comparison.</p>}
      <dl className="fingerprint-list">{FINGERPRINT.map(([key, name, format = raw]) => {
        const before = key === 'average_amount' && data.amount_unit !== 'paise' ? null : numeric(data.historical[key]);
        const after = key === 'average_amount' && data.amount_unit !== 'paise' ? null : numeric(data.recent[key]);
        const max = Math.max(before ?? 0, after ?? 0, 0.0001);
        return <div className="fingerprint-metric" key={key}>
          <dt>{name}</dt><dd className="fingerprint-change">{displayChange(before, after, data.history_sufficient)}</dd>
          <dd className="fingerprint-series" aria-label="Historical value"><i><b style={{ width: `${Math.max(0, (before ?? 0) / max * 100)}%` }} /></i><strong>{before == null ? '—' : format(before)}</strong></dd>
          <dd className="fingerprint-series recent" aria-label="Recent value"><i><b style={{ width: `${Math.max(0, (after ?? 0) / max * 100)}%` }} /></i><strong>{after == null ? '—' : format(after)}</strong></dd>
        </div>;
      })}</dl>
    </>}
  </section>;
}

function evidenceText(name: string, value: unknown): string {
  if (value == null) return '—';
  if (typeof value === 'number') {
    if (/(total_amount|outgoing_value|incoming_value|transaction_volume|value_forwarded|value_between)/.test(name)) return formatRupees(value);
    if (/(?:_share|retention_ratio)$/.test(name)) return ratio(value);
    return raw(value);
  }
  if (typeof value === 'string') return value;
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  if (Array.isArray(value) && value.every((item) => typeof item === 'number' || typeof item === 'string')) return value.join(', ') || '—';
  return JSON.stringify(value);
}

export function DetectionReasons({ detail }: { detail: AccountDetection }) {
  return <section className="panel detection-reasons" aria-labelledby="reasons-title">
    <div className="analysis-panel-head"><div><h2 id="reasons-title">{detail.flagged ? 'Why was this account flagged?' : 'Account risk analysis'}</h2>
      <p>{detail.reasons.length} {detail.reasons.length === 1 ? 'reason' : 'reasons'} returned by detection</p></div></div>
    {!detail.reasons.length && <p className="analysis-panel-message">The detection engines did not return reason codes for this account.</p>}
    <div className="reasons-list">{detail.reasons.map((reason) => <details key={reason.code} className="reason-detail">
      <summary><span className="reason-code mono">{reason.code}</span><span><strong>{reason.title}</strong><small>{label(reason.source)} · {label(reason.severity)} severity</small></span>
        <span className="reason-points">{reason.contribution > 0 ? `+${scoreText(reason.contribution)} pts` : 'Context'}</span><ChevronDown size={15} /></summary>
      <p>{reason.description}</p>
      <dl className="analysis-facts">{Object.entries(reason.evidence).map(([key, value]) =>
        <div key={key}><dt>{label(key)}</dt><dd>{evidenceText(key, value)}</dd></div>)}</dl>
    </details>)}</div>
  </section>;
}
