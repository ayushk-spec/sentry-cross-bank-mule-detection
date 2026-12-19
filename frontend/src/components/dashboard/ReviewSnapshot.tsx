import { ArrowRight } from 'lucide-react';
import { Link } from 'react-router';
import { useReviewSummary } from '../../hooks/useReview';
import type { ReviewStatus } from '../../types/review';
import { number } from '../../utils/format';

/** Human review progress for the current detection run. Hidden until the review API answers. */
export function ReviewSnapshot({ simulationId, enabled }: { simulationId: string; enabled: boolean }) {
  const summary = useReviewSummary({ simulationId }, enabled);
  const data = summary.data;
  if (!data) return null;
  const items: [ReviewStatus, string, number][] = [
    ['PENDING', 'Pending', data.pending], ['UNDER_REVIEW', 'Under review', data.under_review],
    ['DISMISSED', 'Dismissed', data.dismissed], ['ESCALATED', 'Escalated', data.escalated],
  ];
  const audit = (status?: ReviewStatus) => `/audit?${new URLSearchParams({ simulation: simulationId, ...(status ? { status } : {}) })}`;
  return <div className="evaluation-snapshot review-snapshot" aria-label="Human review progress">
    <dl>
      {items.map(([status, name, count]) => <div key={status} className={`review-snapshot-${status.toLowerCase()}`}>
        <dt><Link to={audit(status)}>{name}</Link></dt><dd>{number.format(count)}</dd>
      </div>)}
      <div><dt><Link to={audit()}>Reviewed</Link></dt><dd>{data.completion_percentage == null ? '—' : `${data.completion_percentage}%`}</dd></div>
    </dl>
    <p>Human review of {number.format(data.total_cases)} flagged cases. Decisions never change scores or evaluation. <Link to={audit()}>Audit log <ArrowRight size={12} aria-hidden="true" /></Link></p>
  </div>;
}
