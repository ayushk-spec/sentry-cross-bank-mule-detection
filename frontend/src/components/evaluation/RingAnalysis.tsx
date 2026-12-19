import { CircleAlert } from 'lucide-react';
import type { EvaluationMode, RingEvaluation, RingSummary } from '../../types/evaluation';
import { benefit, percent, signedInt, VIEW_LABELS } from '../../utils/evaluation';
import { number } from '../../utils/format';
import { EmptyState } from '../ui/Controls';
import { Tooltip } from '../ui/Tooltip';

const COVERAGE = [
  { key: 'fully_flagged', label: 'Fully flagged', tone: 'full', help: 'All participating mule accounts were flagged.' },
  { key: 'partially_flagged', label: 'Partially flagged', tone: 'partial', help: 'Some participating mule accounts were flagged.' },
  { key: 'missed', label: 'Missed', tone: 'missed', help: 'No participating mule accounts were flagged.' },
] as const;
const STATUS_TONE = { FULLY_FLAGGED: 'full', PARTIALLY_FLAGGED: 'partial', MISSED: 'missed', NO_ELIGIBLE_MEMBERS: 'none' } as const;

function Segments({ summary, label }: { summary: RingSummary; label: string }) {
  const total = Math.max(1, summary.planted_rings - summary.no_eligible_members);
  return <div className="ring-row">
    <span className="ring-row-label">{label}</span>
    <div className="ring-segments" role="img" aria-label={`${label}: ${COVERAGE.map((item) => `${summary[item.key]} ${item.label.toLowerCase()}`).join(', ')}`}>
      {COVERAGE.map((item) => summary[item.key] > 0 && <span key={item.key} className={`ring-seg ring-${item.tone}`} style={{ flexGrow: summary[item.key] / total }}>
        {summary[item.key]}</span>)}
    </div>
    <span className="ring-row-structural" title="Structurally identified rings">{number.format(summary.structurally_matched)}<small> structural</small></span>
  </div>;
}

export function RingAnalysis({ data, error, mode, onRetry }: { data?: RingEvaluation; error?: Error | null; mode: EvaluationMode; onRetry: () => void }) {
  const summary = data?.summary[mode];
  const other = data?.summary[mode === 'shared' ? 'single_bank' : 'shared'];
  const tiles = summary && other ? [
    { label: 'Planted rings', value: summary.planted_rings, help: 'Rings planted by the synthetic generator (ground truth).', higher: null },
    ...COVERAGE.map((item) => ({ label: item.label, value: summary[item.key], help: item.help, higher: item.key === 'missed' ? false : item.key === 'fully_flagged' ? true : null, diff: summary[item.key] - other[item.key], tone: item.tone })),
    { label: 'Structurally identified', value: summary.structurally_matched, higher: true, diff: summary.structurally_matched - other.structurally_matched, tone: 'structural',
      help: 'A detected suspicious cluster matched a planted ring under the backend’s one-to-one Jaccard ≥ 0.5 matching. It can overlap any coverage category and does not depend on the threshold.' },
  ] : [];

  return <section className="panel ring-panel" aria-labelledby="ring-title">
    <div className="analysis-panel-head"><div><h2 id="ring-title">Mule Ring Detection</h2>
      <p>Flagged members and matched clusters for planted rings · {VIEW_LABELS[mode]}</p></div></div>
    {error ? <EmptyState icon={CircleAlert} title="Ring results unavailable" action={<button type="button" className="button button-outline" onClick={onRetry}>Retry</button>}>{error.message}</EmptyState>
      : !data || !summary ? <div className="table-skeleton" aria-busy="true">{Array.from({ length: 3 }, (_, index) => <span key={index} className="skeleton" />)}</div> : <>
        <div className="ring-tiles">{tiles.map((tile) => <div key={tile.label} className={`ring-tile ${'tone' in tile ? `ring-tile-${tile.tone}` : ''}`}>
          <span>{tile.label}<Tooltip label={`About ${tile.label}`} content={tile.help}><span aria-hidden="true">?</span></Tooltip></span>
          <strong>{number.format(tile.value)}</strong>
          {'diff' in tile && <small><span className={`eval-change eval-${benefit(tile.diff, tile.higher)}`}>{signedInt(tile.diff)}</span> vs {VIEW_LABELS[mode === 'shared' ? 'single_bank' : 'shared'].toLowerCase()}</small>}
        </div>)}</div>
        <div className="ring-compare">
          <div className="ring-legend">{COVERAGE.map((item) => <span key={item.key}><i className={`ring-${item.tone}`} />{item.label}</span>)}</div>
          <Segments summary={data.summary.single_bank} label="Single-bank" />
          <Segments summary={data.summary.shared} label="Shared view" />
        </div>
        <div className="ring-grid" role="list" aria-label={`Planted rings, ${VIEW_LABELS[mode].toLowerCase()}`}>
          {data.items.map((ring) => {
            const view = ring[mode];
            return <span role="listitem" key={ring.planted_ring} className={`ring-chip ring-${STATUS_TONE[view.status]}${view.structurally_matched ? ' ring-matched' : ''}`}
              title={`${ring.planted_ring}: ${view.flagged_members} of ${view.eligible_members} members flagged (${percent(view.coverage)}) across ${ring.bank_count} bank${ring.bank_count === 1 ? '' : 's'}${view.structurally_matched ? `; structurally matched to ${view.matched_cluster}` : ''}`}>
              {ring.planted_ring}<small>{view.flagged_members}/{view.eligible_members}</small></span>;
          })}
        </div>
        <p className="analysis-panel-message">Outlined rings matched a detected cluster.</p>
      </>}
  </section>;
}
