import { ArrowUpRight, FlaskConical } from 'lucide-react';
import { Link } from 'react-router';
import { useComparisonEvaluation } from '../../hooks/useComparison';
import { ApiError } from '../../services/api';
import type { ComparisonContext } from '../../types/comparison';
import { changeDirection, percentagePoints, ratioPercent, signedCount } from '../../utils/comparison';
import { scoreText } from '../../utils/detection';
import { number } from '../../utils/format';

const auc = (value: number) => `${value > 0 ? '+' : value < 0 ? '−' : ''}${Math.abs(value).toFixed(3)}`;

function Change({ value, unit }: { value: number | null | undefined; unit: 'pp' | 'count' }) {
  if (value == null) return <span className="delta delta-flat">—</span>;
  return <span className={`delta delta-${changeDirection(value)} delta-neutral`}>{unit === 'pp' ? percentagePoints(value) : signedCount(value)}</span>;
}

export function EvaluationStrip({ context, bankId, banks }: { context: ComparisonContext; bankId: string; banks: Map<string, string> }) {
  const result = useComparisonEvaluation(context, bankId);
  const data = result.data;
  const unavailable = result.error instanceof ApiError && result.error.status === 409;

  return <section className="panel evaluation-strip" aria-labelledby="evaluation-strip-title">
    <div className="analysis-panel-head">
      <div><h2 id="evaluation-strip-title">Evaluation results</h2>
        <p>{data ? `${number.format(data.population.evaluated_accounts)} evaluated accounts${bankId ? ` at ${banks.get(bankId) ?? bankId}` : ''} · ${number.format(data.population.actual_mules)} planted mule accounts · threshold ${scoreText(data.threshold)}`
          : 'Flags checked against synthetic labels.'}</p></div>
      <Link className="button button-outline" to="/evaluation">View Full Evaluation <ArrowUpRight size={14} /></Link>
    </div>
    {result.error ? <p className="analysis-panel-message"><FlaskConical size={15} aria-hidden="true" /> {unavailable ? `Evaluation pending: ${result.error.message}` : `Evaluation unavailable: ${result.error.message}`}
      {!unavailable && <button type="button" className="button button-quiet" onClick={() => void result.refetch()}>Retry</button>}</p>
      : !data ? <div className="table-skeleton" aria-busy="true">{Array.from({ length: 3 }, (_, index) => <span key={index} className="skeleton" />)}</div> : <>
        <div className="evaluation-callouts">
          <div><span>Net flags</span><strong>{signedCount(data.differences.flagged_change)}</strong><small>Shared minus Single-Bank</small></div>
          <div><span>Additional mules detected</span><strong>{signedCount(data.differences.additional_mules_detected)}</strong><small>Flagged only in Shared View</small></div>
          <div><span>New false positives</span><strong>{signedCount(data.differences.new_false_positives)}</strong><small>Legitimate accounts flagged only in Shared View</small></div>
          <div><span>Mules missed after sharing</span><strong>{number.format(data.differences.previously_detected_mules_missed)}</strong><small>Flagged only in Single-Bank View</small></div>
        </div>
        <div className="analysis-table-scroll">
          <table className="analysis-table evaluation-table">
            <thead><tr><th scope="col">Metric</th><th scope="col">Single-bank</th><th scope="col">Shared</th><th scope="col">Difference</th></tr></thead>
            <tbody>
              <tr><th scope="row">Precision</th><td>{ratioPercent(data.single_bank.metrics.precision)}</td><td>{ratioPercent(data.shared.metrics.precision)}</td><td><Change value={data.differences.precision_change_pp} unit="pp" /></td></tr>
              <tr><th scope="row">Recall</th><td>{ratioPercent(data.single_bank.metrics.recall)}</td><td>{ratioPercent(data.shared.metrics.recall)}</td><td><Change value={data.differences.recall_change_pp} unit="pp" /></td></tr>
              <tr><th scope="row">F1 score</th><td>{ratioPercent(data.single_bank.metrics.f1_score)}</td><td>{ratioPercent(data.shared.metrics.f1_score)}</td><td><Change value={data.differences.f1_score_change_pp} unit="pp" /></td></tr>
              <tr><th scope="row">False positives</th><td>{number.format(data.single_bank.confusion_matrix.false_positives)}</td><td>{number.format(data.shared.confusion_matrix.false_positives)}</td>
                <td><Change value={data.shared.confusion_matrix.false_positives - data.single_bank.confusion_matrix.false_positives} unit="count" /></td></tr>
              <tr><th scope="row">Actual mules detected</th><td>{number.format(data.single_bank.confusion_matrix.true_positives)}</td><td>{number.format(data.shared.confusion_matrix.true_positives)}</td>
                <td><Change value={data.shared.confusion_matrix.true_positives - data.single_bank.confusion_matrix.true_positives} unit="count" /></td></tr>
              <tr><th scope="row">Actual mules missed</th><td>{number.format(data.single_bank.confusion_matrix.false_negatives)}</td><td>{number.format(data.shared.confusion_matrix.false_negatives)}</td>
                <td><Change value={data.shared.confusion_matrix.false_negatives - data.single_bank.confusion_matrix.false_negatives} unit="count" /></td></tr>
              <tr><th scope="row">Verified rings<small>structurally matched to a planted ring</small></th><td>{number.format(data.rings.single_bank.structurally_matched)}</td><td>{number.format(data.rings.shared.structurally_matched)}</td>
                <td><Change value={data.rings.shared.structurally_matched - data.rings.single_bank.structurally_matched} unit="count" /></td></tr>
              {data.single_bank.ranking?.roc_auc != null && data.shared.ranking?.roc_auc != null && <tr><th scope="row">ROC-AUC<small>threshold-free ranking quality</small></th>
                <td>{data.single_bank.ranking.roc_auc.toFixed(3)}</td><td>{data.shared.ranking.roc_auc.toFixed(3)}</td><td><span className="delta delta-flat">{auc(data.shared.ranking.roc_auc - data.single_bank.ranking.roc_auc)}</span></td></tr>}
            </tbody>
          </table>
        </div>
      </>}
  </section>;
}
