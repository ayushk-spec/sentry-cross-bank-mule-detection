import { ArrowLeft, ArrowLeftRight, ChevronRight, CircleAlert, Network } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { Link, useLocation, useNavigate, useParams } from 'react-router';
import { BehaviouralFingerprint, DetectionReasons, RiskBreakdown } from '../components/detection/AccountEvidence';
import { DetectionState, ScopeControls } from '../components/detection/DetectionControls';
import { InvestigationNetwork } from '../components/detection/InvestigationNetwork';
import { TransactionHistory } from '../components/detection/TransactionHistory';
import { StatusBadge } from '../components/review/ReviewBadges';
import { CaseActivity, HumanReviewPanel, useReviewWorkspace } from '../components/review/HumanReview';
import { EmptyState, Toast } from '../components/ui/Controls';
import { useAnalysisScope, useInvestigation } from '../hooks/useDetection';
import { ApiError } from '../services/api';
import type { NetworkDepth } from '../types/detection';
import { comparisonPath } from '../utils/comparison';
import { accountPath, label, numeric, riskTone, scopeParams, scoreText } from '../utils/detection';

export default function AccountInvestigation() {
  const { accountId } = useParams();
  const workspace = useAnalysisScope();
  const { banks, scope, update, mode, bankId, params } = workspace;
  const location = useLocation();
  const navigate = useNavigate();
  const depth: NetworkDepth = params.get('hops') === '2' ? 2 : 1;
  const { detail, network, fingerprint } = useInvestigation(scope, accountId, depth);
  const account = detail.data;
  const review = useReviewWorkspace(account ? scope : undefined, accountId);
  const [notice, setNotice] = useState<string>();
  useEffect(() => {
    if (!notice) return;
    const timer = window.setTimeout(() => setNotice(undefined), 3_600);
    return () => window.clearTimeout(timer);
  }, [notice]);
  const reviewStatus = review.reviewCase?.status ?? account?.review?.status;
  const auditPath = review.reviewCase && scope ? `/audit?${new URLSearchParams({ tab: 'activity', case: review.reviewCase.case_id, simulation: scope.simulationId })}` : undefined;
  const bankNames = useMemo(() => new Map(banks.map(({ id, name }) => [id, name])), [banks]);
  const heatmap = typeof location.state?.heatmap === 'string' && /^\/heatmap(?:\?|$)/.test(location.state.heatmap)
    ? location.state.heatmap : scope ? `/heatmap?${scopeParams(scope)}` : '/heatmap';
  const comparison = typeof location.state?.comparison === 'string' && /^\/comparison(?:\?|$)/.test(location.state.comparison) ? location.state.comparison as string : undefined;
  const audit = typeof location.state?.audit === 'string' && /^\/audit(?:\?|$)/.test(location.state.audit) ? location.state.audit as string : undefined;
  const previous = typeof location.state?.previous?.id === 'string' && typeof location.state?.previous?.path === 'string'
    && location.state.previous.path.startsWith('/investigation/') ? location.state.previous as { id: string; path: string } : undefined;

  function openAccount(id: string) {
    if (!scope || id === accountId) return;
    void navigate(accountPath(id, scope), { state: { heatmap, comparison, audit, previous: { id: accountId, path: location.pathname + location.search } } });
  }

  const detailsError = detail.error;
  const notScored = detailsError instanceof ApiError && detailsError.code === 'account_not_scored';
  const tone = account ? riskTone(account.combined_score, account.threshold, account.risk_level) : undefined;

  return <div className="analysis-page investigation-page">
    <nav className="investigation-breadcrumb" aria-label="Breadcrumb">{comparison ? <Link to={comparison}>Cross-Bank Comparison</Link> : <Link to={heatmap}>Risk Heatmap</Link>}<ChevronRight size={13} aria-hidden="true" /><span className="mono" aria-current="page">{accountId}</span></nav>
    <header className="analysis-page-header">
      <div>
        <div className="analysis-heading"><h1 className="investigation-id">{accountId ?? 'Account investigation'}</h1><span className="synthetic-badge">Synthetic data</span></div>
        {account && <div className="analysis-meta account-summary-meta">
          <span>{bankNames.get(account.bank_id) ?? account.bank_id}</span><span>{label(account.account_type)}</span>
          <span className={`analysis-risk-pill risk-tone-${tone}`}><i />{label(account.risk_level)} risk · {scoreText(account.combined_score)}/100</span>
          <span>{account.flagged ? 'Flagged' : 'Below flagging threshold'}</span>{reviewStatus && <span className="review-meta-status">Review <StatusBadge status={reviewStatus} size="small" /></span>}{account.cluster_id && <span>Cluster <strong className="mono">{account.cluster_id}</strong></span>}
        </div>}
      </div>
      <ScopeControls mode={mode} bankId={bankId} banks={banks} onChange={(value, bank) => update({ mode: value === 'shared' ? undefined : value,
        bank: value === 'single_bank' ? bank ?? (bankId || account?.bank_id || banks[0]?.id) : undefined }, false)} />
    </header>
    <div className="investigation-back">
      {audit && <Link to={audit} className="button button-outline"><ArrowLeft size={15} /> Back to Audit Log</Link>}
      {comparison && <Link to={comparison} className="button button-outline"><ArrowLeft size={15} /> Back to Comparison</Link>}
      <Link to={heatmap} className={`button ${comparison || audit ? 'button-quiet' : 'button-outline'}`}>{!comparison && !audit && <ArrowLeft size={15} />} {comparison || audit ? 'Risk Heatmap' : 'Back to Heatmap'}</Link>
      {previous && <Link to={previous.path} state={{ heatmap, comparison }} className="button button-quiet">Previous account <span className="mono">{previous.id}</span></Link>}
      {scope && accountId && <Link to={comparisonPath(accountId, scope.simulationId)} className="button button-quiet"><ArrowLeftRight size={15} /> Compare views</Link>}
    </div>
    {!scope ? <DetectionState workspace={workspace} /> : !account ?
      <section className="panel analysis-empty"><EmptyState icon={detailsError ? CircleAlert : Network}
        title={notScored ? 'Account is outside this detection scope' : detailsError ? 'Investigation unavailable' : 'Loading account investigation'}
        action={detailsError && !notScored && <button type="button" className="button button-outline" onClick={() => void detail.refetch()}>Retry</button>}>
        {notScored ? 'Choose the account’s bank or use a scope with scored results.' : detailsError?.message ?? 'Retrieving the account’s engine results.'}
      </EmptyState></section> : <>
        <div className="investigation-primary">
          <InvestigationNetwork key={`${scope.runId}/${account.account_id}`} data={network.data} error={network.error} scope={scope} banks={bankNames} depth={depth}
            holdingHours={numeric(account.feature_values.holding_hours_median)}
            onDepth={(value) => update({ hops: value === 2 ? '2' : undefined })} onRetry={() => void network.refetch()}
            onOpen={(node) => { if (node.account_id && node.scored && !node.external) openAccount(node.account_id); }} />
          <div className="investigation-side">
            <RiskBreakdown key={`risk/${account.account_id}/${scope.runId}`} detail={account} />
            <HumanReviewPanel key={`review/${account.account_id}/${scope.runId}`} workspace={review} bankName={bankNames.get(account.bank_id) ?? account.bank_id} onNotify={setNotice} />
          </div>
        </div>
        <div className="investigation-evidence">
          <BehaviouralFingerprint data={fingerprint.data} error={fingerprint.error} onRetry={() => void fingerprint.refetch()} />
          <DetectionReasons detail={account} />
        </div>
        <CaseActivity workspace={review} auditPath={auditPath} />
        <TransactionHistory key={`${account.account_id}/${scope.runId}`} detail={account} scope={scope} banks={bankNames} onOpen={openAccount} />
      </>}
    {notice && <Toast>{notice}</Toast>}
  </div>;
}
