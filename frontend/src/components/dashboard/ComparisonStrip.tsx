import { ArrowRight, GitCompareArrows } from 'lucide-react';
import { Link } from 'react-router';
import type { Evaluation } from '../../types/fin06';
import { formatPercent } from '../../utils/format';

export function ComparisonStrip({ evaluation }: { evaluation?: Evaluation | null }) {
  const comparison = [{ name: 'Single-bank recall', value: evaluation?.single }, { name: 'Shared-view recall', value: evaluation?.shared }];
  const delta = evaluation ? evaluation.shared - evaluation.single : undefined;
  return <section className="panel comparison" aria-labelledby="comparison-title">
    <div className="comparison-intro"><span className="section-icon"><GitCompareArrows size={18} strokeWidth={1.75} /></span>
      <div><h2 id="comparison-title">Cross-bank comparison</h2><p>{evaluation ? 'Detection recall by visibility' : 'Awaiting evaluation results'}</p></div>
    </div>
    <div className="comparison-bars">
      {comparison.map(({ name, value }) => <div className="recall-row" key={name}>
        <span>{name}</span><i aria-hidden="true">{value != null && <b style={{ width: `${Math.max(0, Math.min(100, value))}%` }} />}</i>
        <strong>{value == null ? '—' : formatPercent(value)}</strong>
      </div>)}
    </div>
    <div className="comparison-delta"><strong>{delta == null ? '—' : `${delta >= 0 ? '+' : ''}${delta.toFixed(1)} pp`}</strong><span>Recall improvement</span></div>
    <Link className="button button-outline compare-button" to="/comparison">Compare views <ArrowRight size={15} /></Link>
  </section>;
}
