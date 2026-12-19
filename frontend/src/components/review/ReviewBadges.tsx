import { AnimatePresence, motion, useReducedMotion } from 'motion/react';
import type { ReviewPriority, ReviewStatus } from '../../types/review';
import { PRIORITY_LABELS, STATUS_META } from '../../utils/review';

/** Review status: deliberately separate from the risk colour, so a dismissed high-risk account keeps its risk tone. */
export function StatusBadge({ status, size = 'regular' }: { status: ReviewStatus; size?: 'regular' | 'small' }) {
  const meta = STATUS_META[status];
  const reduced = useReducedMotion();
  const Icon = meta.icon;
  return <span className="review-status-slot"><AnimatePresence mode="popLayout" initial={false}>
    <motion.span key={status} className={`review-status review-status-${meta.tone}${size === 'small' ? ' review-status-small' : ''}`}
      initial={reduced ? false : { opacity: 0, scale: 0.92 }} animate={{ opacity: 1, scale: 1 }} exit={reduced ? undefined : { opacity: 0, scale: 0.92 }}
      transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }}>
      <Icon size={size === 'small' ? 11 : 12} aria-hidden="true" />{meta.label}
    </motion.span>
  </AnimatePresence></span>;
}

export function PriorityBadge({ priority }: { priority: ReviewPriority | null | undefined }) {
  if (!priority) return <span className="review-muted">—</span>;
  return <span className={`review-priority review-priority-${priority.toLowerCase()}`}><i aria-hidden="true" />{PRIORITY_LABELS[priority]}</span>;
}

export function StatusTransition({ from, to }: { from: ReviewStatus | null; to: ReviewStatus | null }) {
  if (!to) return <span className="review-muted">—</span>;
  if (!from || from === to) return <StatusBadge status={to} size="small" />;
  return <span className="review-transition"><StatusBadge status={from} size="small" /><span aria-label="to">→</span><StatusBadge status={to} size="small" /></span>;
}
