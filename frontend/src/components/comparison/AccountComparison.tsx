import { ArrowRight, ArrowUpRight, ChevronDown, CircleAlert, GitCompareArrows } from 'lucide-react';
import type { CSSProperties, ReactNode } from 'react';
import type { ComparisonDetail, ComparisonNetwork, ViewDetail } from '../../types/comparison';
import type { AccountDetection } from '../../types/detection';
import { accountTypeLabel, changeDirection, count, levelLabel, nodeTone, points, signed, STATUS_LABELS, statusClass } from '../../utils/comparison';
import { label, numeric, scoreText, titleForReason } from '../../utils/detection';
import { number } from '../../utils/format';
import { EmptyState } from '../ui/Controls';

function Delta({ value, unit = 'pts' }: { value: number | null | undefined; unit?: string }) {
  return <span className={`delta delta-${changeDirection(value)}`}>{value == null ? '—' : `${signed(value)}${unit ? ` ${unit}` : ''}`}</span>;
}

function ScoreBar({ value, tone }: { value: number | null; tone: string }) {
  return <span className={`score-bar risk-tone-${tone}`}><i><b style={{ '--score': `${Math.max(0, Math.min(100, value ?? 0))}%` } as CSSProperties} /></i><strong>{scoreText(value)}</strong></span>;
}

function Row({ name, single, shared, change, note }: { name: string; single: ReactNode; shared: ReactNode; change: ReactNode; note?: string }) {
  return <tr><th scope="row">{name}{note && <small>{note}</small>}</th><td>{single}</td><td>{shared}</td><td>{change}</td></tr>;
}

function feature(detail: AccountDetection | undefined, key: string) {
  return detail ? numeric(detail.feature_values[key]) : undefined;
}

function featureDelta(single: number | null | undefined, shared: number | null | undefined) {
  return single == null || shared == null ? null : shared - single;
}

function clusterText(view: ViewDetail) {
  if (!view.cluster) return 'Not in a detected community';
  const { cluster_id, community_size, is_suspicious, is_member } = view.cluster;
  return `${cluster_id} · ${community_size == null ? '—' : number.format(community_size)} accounts · ${is_suspicious ? 'suspicious cluster' : 'not suspicious'}${is_member ? '' : ' · below member score'}`;
}

const formatValue = (value: number | null) => value == null ? '—' : Math.abs(value) < 0.01 && value !== 0 ? value.toPrecision(2) : number.format(Math.round(value * 100) / 100);

export function AccountComparison({ detail, error, loading, network, single, shared, threshold, banks, onInvestigate, onRetry }: {
  detail?: ComparisonDetail; error?: Error | null; loading: boolean; network?: ComparisonNetwork; single?: AccountDetection; shared?: AccountDetection;
  threshold: number; banks: Map<string, string>; onInvestigate: (accountId: string) => void; onRetry: () => void;
}) {
  if (!detail) return <section className="panel account-comparison analysis-empty" aria-busy={loading}>
    <EmptyState icon={error ? CircleAlert : GitCompareArrows} title={error ? 'Account comparison unavailable' : loading ? 'Loading account comparison' : 'Select an account'}
      action={error && <button type="button" className="button button-outline" onClick={onRetry}>Retry</button>}>
      {error?.message ?? (loading ? 'Retrieving both views of the selected account.' : 'Choose an account in the table or the network to compare its two views.')}
    </EmptyState>
  </section>;

  const before = detail.single_bank;
  const after = detail.shared;
  const beforeTone = nodeTone(before.combined_score, threshold, before.risk_level);
  const afterTone = nodeTone(after.combined_score, threshold, after.risk_level);
  const counterparties = [feature(single, 'unique_neighbours'), feature(shared, 'unique_neighbours')] as const;
  const connectedBanks = [feature(single, 'connected_banks'), feature(shared, 'connected_banks')] as const;
  const relationships = network?.account_id === detail.account_id ? [network.single_bank_graph.full_neighbourhood.edges, network.shared_graph.full_neighbourhood.edges] as const : undefined;
  const pending = (value: number | null | undefined) => value === undefined ? '…' : count(value);
  const changes = [...detail.explanation.feature_changes].sort((a, b) => Math.abs(b.delta ?? 0) - Math.abs(a.delta ?? 0));

  return <div className="comparison-pair">
  <section className="panel account-comparison" aria-labelledby="account-comparison-title">
    <div className="analysis-panel-head account-comparison-head">
      <div>
        <h2 id="account-comparison-title">Account Comparison</h2>
        <div className="analysis-meta">
          <strong className="mono account-id">{detail.account_id}</strong>
          <span>{banks.get(detail.bank_id) ?? detail.bank_id}</span><span>{accountTypeLabel(detail.account_type)}</span>
          <span className={`status-chip ${statusClass(detail.comparison_status)}`}>{STATUS_LABELS[detail.comparison_status]}</span>
        </div>
      </div>
      <div className="risk-transition" aria-label="Risk category change">
        <span className={`analysis-risk-pill risk-tone-${beforeTone}`}><i />{levelLabel(before.risk_level)} · {scoreText(before.combined_score)}</span>
        <ArrowRight size={15} aria-hidden="true" />
        <span className={`analysis-risk-pill risk-tone-${afterTone}`}><i />{levelLabel(after.risk_level)} · {scoreText(after.combined_score)}</span>
        <button type="button" className="button button-primary" onClick={() => onInvestigate(detail.account_id)}>Open Investigation <ArrowUpRight size={14} /></button>
      </div>
    </div>
      <div className="analysis-table-scroll">
        <table className="engine-table">
          <thead><tr><th scope="col">Metric</th><th scope="col">Single-Bank View</th><th scope="col">Shared View</th><th scope="col">Difference</th></tr></thead>
          <tbody>
            <Row name="Behavioural engine score" single={<ScoreBar value={before.behaviour_score} tone="neutral" />} shared={<ScoreBar value={after.behaviour_score} tone="neutral" />} change={<Delta value={detail.behaviour_delta} />} />
            <Row name="Graph engine score" single={<ScoreBar value={before.graph_score} tone="neutral" />} shared={<ScoreBar value={after.graph_score} tone="neutral" />} change={<Delta value={detail.graph_delta} />} />
            <Row name="Combined risk score" single={<ScoreBar value={before.combined_score} tone={beforeTone} />} shared={<ScoreBar value={after.combined_score} tone={afterTone} />} change={<Delta value={detail.risk_delta} />} />
            <Row name="Visible counterparties" single={pending(counterparties[0])} shared={pending(counterparties[1])} change={<Delta value={featureDelta(counterparties[0], counterparties[1])} unit="" />} />
            <Row name="Connected banks" single={pending(connectedBanks[0])} shared={pending(connectedBanks[1])} change={<Delta value={featureDelta(connectedBanks[0], connectedBanks[1])} unit="" />} />
            <Row name="Accounts within 2 hops" single={count(detail.connections.single_bank_reach_2hop)} shared={count(detail.connections.shared_reach_2hop)} change={<Delta value={detail.connections.additional_reach_2hop} unit="" />} />
            {relationships && <Row name="Visible connections" note={`within ${network!.depth} ${network!.depth === 1 ? 'hop' : 'hops'}`} single={count(relationships[0])} shared={count(relationships[1])}
              change={<Delta value={relationships[1] - relationships[0]} unit="" />} />}
            <Row name="Cluster membership" note="IDs are local to each run" single={clusterText(before)} shared={clusterText(after)} change="—" />
          </tbody>
        </table>
      </div>
  </section>
  <section className="panel score-explanation" aria-labelledby="score-change-title">
        <h2 id="score-change-title">Why the score changed</h2>
        <p className="explanation-summary">{detail.explanation.summary}</p>
        {(detail.new_reason_codes.length > 0 || detail.removed_reason_codes.length > 0) && <div className="reason-changes">
          {detail.new_reason_codes.length > 0 && <div><span>Newly triggered</span>{detail.new_reason_codes.map((code) => <b key={code} className="reason-chip added" title={titleForReason(code)}>{code}</b>)}</div>}
          {detail.removed_reason_codes.length > 0 && <div><span>Removed</span>{detail.removed_reason_codes.map((code) => <b key={code} className="reason-chip removed" title={titleForReason(code)}>{code}</b>)}</div>}
        </div>}
        <ul className="explanation-codes">{detail.explanation.codes.map((item) => <li key={item.code}><strong>{item.title}</strong><span>{item.detail}</span></li>)}</ul>
        {changes.length > 0 && <details className="engine-detail feature-changes">
          <summary><span>Feature changes ({changes.length})</span><ChevronDown size={15} /></summary>
          <dl className="analysis-facts">{changes.map((change) => <div key={change.feature}>
            <dt>{label(change.feature)} <small>{change.group}</small></dt>
            <dd>{formatValue(change.single_bank)} → {formatValue(change.shared)}</dd>
          </div>)}</dl>
        </details>}
        {after.reasons.length > 0 && <details className="engine-detail feature-changes">
          <summary><span>Shared-view reason codes ({after.reasons.length})</span><ChevronDown size={15} /></summary>
          <dl className="analysis-facts">{after.reasons.map((reason) => <div key={reason.code}>
            <dt><span className="mono">{reason.code}</span> {reason.title}</dt><dd>{reason.contribution > 0 ? points(reason.contribution) : 'Context'}</dd>
          </div>)}</dl>
        </details>}
  </section>
  </div>;
}
