import { ArrowLeftRight, ArrowUpRight, X } from 'lucide-react';
import { useEffect, useRef } from 'react';
import { Link } from 'react-router';
import { useDetectionAccount } from '../../hooks/useDetection';
import type { DetectionScope, HeatmapAccount } from '../../types/detection';
import { comparisonPath } from '../../utils/comparison';
import { label, riskTone, scoreText, titleForReason, transactionCount } from '../../utils/detection';
import { number } from '../../utils/format';
import { PRIORITY_LABELS, statusLabel } from '../../utils/review';
import { FloatingTooltip, type Anchor } from '../ui/Tooltip';

export interface AccountPreviewState { account: HeatmapAccount; anchor: Anchor; touch: boolean }

export function AccountPreview({ preview, scope, bank, onClose, onInvestigate }: {
  preview: AccountPreviewState; scope: DetectionScope; bank: string; onClose: () => void; onInvestigate: (account: HeatmapAccount) => void;
}) {
  const { account, anchor, touch } = preview;
  const detail = useDetectionAccount(scope, account.account_id);
  const dialog = useRef<HTMLDialogElement>(null);
  const data = detail.data;
  const transactions = data && transactionCount(data.feature_values);
  const reason = data?.reasons.find((item) => item.is_primary)?.title ?? titleForReason(account.primary_reason);
  const tone = riskTone(account.combined_score, scope.threshold, account.risk_level);

  useEffect(() => {
    const element = dialog.current;
    if (touch) element?.showModal();
    return () => element?.close();
  }, [touch]);

  const content = <div className={`account-preview risk-tone-${tone}`}>
    <div className="preview-account-top"><strong className="mono" id={touch ? 'mobile-preview-title' : undefined}>{account.account_id}</strong>
      <span><i />{label(account.risk_level)} risk</span></div>
    <span className="preview-bank">{bank}</span>
    <div className="preview-score-track"><i style={{ width: `${account.combined_score}%` }} /></div>
    <dl>
      <dt>Risk score</dt><dd>{scoreText(account.combined_score)}/100</dd>
      {data?.behaviour_score != null && <><dt>Behaviour score</dt><dd>{scoreText(data.behaviour_score)}/100</dd></>}
      {data?.graph_score != null && <><dt>Graph score</dt><dd>{scoreText(data.graph_score)}/100</dd></>}
      {transactions != null && <><dt>Transactions</dt><dd>{number.format(transactions)}</dd></>}
      {account.cluster_id && <><dt>Cluster</dt><dd>{account.cluster_id}</dd></>}
      {account.review_status && <><dt>Review status</dt><dd>{statusLabel(account.review_status)}</dd></>}
      {account.review_status && data?.review?.priority && <><dt>Priority</dt><dd>{PRIORITY_LABELS[data.review.priority]}</dd></>}
    </dl>
    {account.primary_reason && <p>{reason}</p>}
    {!touch && <span className="preview-hint">Click to investigate <ArrowUpRight size={12} /></span>}
  </div>;

  if (!touch) return <FloatingTooltip key={account.account_id} anchor={anchor} id="heatmap-account-preview" className="heatmap-hover-tooltip">{content}</FloatingTooltip>;
  return <dialog ref={dialog} className="mobile-account-preview" aria-labelledby="mobile-preview-title" onCancel={(event) => { event.preventDefault(); onClose(); }}
    onClick={(event) => { if (event.target === event.currentTarget) onClose(); }}>
    <div className="mobile-account-preview-inner">
      <button type="button" className="icon-button preview-close" aria-label="Close account preview" onClick={onClose}><X size={18} /></button>
      {content}
      <button type="button" className="button button-primary preview-investigate" onClick={() => onInvestigate(account)}>Investigate <ArrowUpRight size={15} /></button>
      <Link to={comparisonPath(account.account_id, scope.simulationId)} className="button button-outline preview-investigate"><ArrowLeftRight size={15} /> Compare views</Link>
    </div>
  </dialog>;
}
