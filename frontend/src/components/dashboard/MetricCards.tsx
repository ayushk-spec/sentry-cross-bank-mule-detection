import { Activity, Crosshair, Network, ScanSearch, UsersRound } from 'lucide-react';
import { lazy, Suspense } from 'react';
import type { ActivityPoint, Stats } from '../../types/fin06';
import { formatPercent, number } from '../../utils/format';

const ActivitySparkline = lazy(() => import('./ActivitySparkline'));

export function MetricCards({ data, activity, loading, single, missing }: {
  data?: Stats; activity?: ActivityPoint[]; loading: boolean; single: boolean; missing: string;
}) {
  const cards = [
    { label: 'Transactions processed', icon: Activity, value: data?.transactions, note: single ? 'Visible to this bank' : 'Across all banks' },
    { label: 'Total accounts', icon: UsersRound, value: data?.accounts, note: single ? 'Accounts at this bank' : 'Across participating banks' },
    { label: 'Flagged accounts', icon: ScanSearch, value: data?.flagged, note: 'Flagged by detection', pending: 'Detection pending' },
    { label: 'Rings detected', icon: Network, value: data?.rings, note: 'Identified by detection', pending: 'Detection pending' },
    { label: 'Precision / Recall', icon: Crosshair,
      value: data?.precision == null && data?.recall == null ? null : `${data?.precision == null ? '—' : formatPercent(data.precision)} / ${data.recall == null ? '—' : formatPercent(data.recall)}`,
      note: 'Evaluation results', pending: 'Evaluation pending' },
  ];

  return <section className="metric-grid" aria-label="Simulation metrics" aria-busy={loading}>
    {cards.map(({ label, icon: Icon, value, note, pending }, index) => (
      <article className="metric-card" key={label}>
        <div className="metric-top"><span>{label}</span><Icon size={16} strokeWidth={1.65} aria-hidden="true" /></div>
        <div className="metric-middle">
          {loading ? <span className="skeleton metric-skeleton" /> : <strong className={`metric-value ${value == null ? 'metric-unavailable' : ''} ${index === 4 ? 'metric-pair' : ''}`}>
            {value == null ? '—' : typeof value === 'number' ? number.format(value) : value}
          </strong>}
          {index === 0 && activity && activity.length > 1 && <Suspense><ActivitySparkline activity={activity} /></Suspense>}
        </div>
        <p>{loading ? 'Loading metrics' : value == null ? (data ? pending ?? missing : missing) : note}</p>
      </article>
    ))}
  </section>;
}
