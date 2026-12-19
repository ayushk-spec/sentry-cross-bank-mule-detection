import { ArrowDownUp, CircleAlert, X } from 'lucide-react';
import { useMemo, useState } from 'react';
import type { BankEvaluation, BankEvaluationList, EvaluationMode } from '../../types/evaluation';
import { benefit, percent, ppDelta } from '../../utils/evaluation';
import { number } from '../../utils/format';
import { EmptyState } from '../ui/Controls';

type Sort = 'name' | 'evaluated' | 'mules' | 'detected' | 'fp' | 'precision' | 'recall' | 'f1';
const value = (item: BankEvaluation, mode: EvaluationMode, sort: Sort): number | string => {
  const view = item[mode];
  switch (sort) {
    case 'name': return item.bank_name;
    case 'evaluated': return item.eligible_accounts;
    case 'mules': return item.actual_mules;
    case 'detected': return view.confusion_matrix.true_positives;
    case 'fp': return view.confusion_matrix.false_positives;
    case 'precision': return view.metrics.precision ?? -1;
    case 'recall': return view.metrics.recall ?? -1;
    case 'f1': return view.metrics.f1_score ?? -1;
  }
};

function Pair({ item, mode, metric, change }: { item: BankEvaluation; mode: EvaluationMode; metric: 'precision' | 'recall' | 'f1_score'; change: number | null }) {
  const reason = item[mode].undefined_metrics[metric];
  return <td><span title={reason}>{percent(item[mode].metrics[metric])}</span>
    <small className="bank-pair">{percent(item.single_bank.metrics[metric])} → {percent(item.shared.metrics[metric])}{' '}
      <span className={`eval-change eval-${benefit(change, true)}`}>{ppDelta(change)}</span></small></td>;
}

export function BankTable({ data, error, mode, bankId, onBank, onRetry }: {
  data?: BankEvaluationList; error?: Error | null; mode: EvaluationMode; bankId: string; onBank: (bankId: string) => void; onRetry: () => void;
}) {
  const [sort, setSort] = useState<Sort>('name');
  const [descending, setDescending] = useState(false);
  const rows = useMemo(() => [...(data?.items ?? [])].sort((a, b) => {
    const left = value(a, mode, sort); const right = value(b, mode, sort);
    const order = typeof left === 'string' ? left.localeCompare(String(right)) : left - (right as number);
    return descending ? -order : order;
  }), [data, descending, mode, sort]);
  const head = (key: Sort, label: string) => <th scope="col" aria-sort={sort === key ? (descending ? 'descending' : 'ascending') : undefined}>
    <button type="button" onClick={() => { if (sort === key) setDescending(!descending); else { setSort(key); setDescending(key !== 'name'); } }}>
      {label}<ArrowDownUp size={11} aria-hidden="true" className={sort === key ? 'sort-active' : undefined} /></button></th>;

  return <section className="panel bank-eval-panel" aria-labelledby="bank-eval-title">
    <div className="analysis-panel-head"><div><h2 id="bank-eval-title">Results by bank</h2>
      <p>{mode === 'shared' ? 'Shared View' : 'Single-Bank'} · Threshold {data?.threshold ?? '…'} · Select a bank to filter. Arrows show Single-Bank → Shared View.</p></div>
      {bankId && <button type="button" className="button button-outline" onClick={() => onBank('')}><X size={13} aria-hidden="true" /> Show all banks</button>}</div>
    {error ? <EmptyState icon={CircleAlert} title="Bank results unavailable" action={<button type="button" className="button button-outline" onClick={onRetry}>Retry</button>}>{error.message}</EmptyState>
      : !data ? <div className="table-skeleton" aria-busy="true">{Array.from({ length: 5 }, (_, index) => <span key={index} className="skeleton" />)}</div> : <>
        <div className="analysis-table-scroll"><table className="analysis-table bank-eval-table">
          <thead><tr>{head('name', 'Bank')}{head('evaluated', 'Evaluated')}{head('mules', 'Actual mules')}{head('detected', 'Detected')}{head('fp', 'False positives')}
            {head('precision', 'Precision')}{head('recall', 'Recall')}{head('f1', 'F1 Score')}</tr></thead>
          <tbody>{rows.map((item) => {
            const view = item[mode];
            return <tr key={item.bank_id} className={bankId === item.bank_id ? 'row-selected' : undefined}>
              <td><button type="button" className="analysis-link" aria-pressed={bankId === item.bank_id} onClick={() => onBank(bankId === item.bank_id ? '' : item.bank_id)}>{item.bank_name}</button></td>
              <td>{number.format(item.eligible_accounts)}</td><td>{number.format(item.actual_mules)}</td>
              <td>{number.format(view.confusion_matrix.true_positives)} <small className="bank-pair">{item.single_bank.confusion_matrix.true_positives} → {item.shared.confusion_matrix.true_positives}</small></td>
              <td>{number.format(view.confusion_matrix.false_positives)} <small className="bank-pair">{item.single_bank.confusion_matrix.false_positives} → {item.shared.confusion_matrix.false_positives}</small></td>
              <Pair item={item} mode={mode} metric="precision" change={item.precision_change_pp} />
              <Pair item={item} mode={mode} metric="recall" change={item.recall_change_pp} />
              <Pair item={item} mode={mode} metric="f1_score" change={item.f1_score_change_pp} />
            </tr>;
          })}</tbody>
        </table></div>
      </>}
  </section>;
}
