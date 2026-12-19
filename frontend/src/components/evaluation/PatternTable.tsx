import { ArrowDownUp, CircleAlert } from 'lucide-react';
import { useMemo, useState } from 'react';
import type { EvaluationMode, PatternList } from '../../types/evaluation';
import { benefit, percent, ppDelta } from '../../utils/evaluation';
import { number, PATTERN_DESCRIPTIONS } from '../../utils/format';
import type { Pattern } from '../../types/fin06';
import { EmptyState } from '../ui/Controls';
import { Tooltip } from '../ui/Tooltip';

type Sort = 'recall' | 'change' | 'size';

function Progress({ value }: { value: number | null }) {
  return <span className="pattern-bar"><i aria-hidden="true"><b style={{ width: `${(value ?? 0) * 100}%` }} /></i><span>{percent(value)}</span></span>;
}

export function PatternTable({ data, error, mode, onRetry }: { data?: PatternList; error?: Error | null; mode: EvaluationMode; onRetry: () => void }) {
  const [sort, setSort] = useState<Sort>('recall');
  const [descending, setDescending] = useState(true);
  const items = useMemo(() => {
    const list = [...(data?.items ?? [])].filter((item) => item.available);
    const key = (item: typeof list[number]) => sort === 'size' ? item.participating_accounts
      : sort === 'change' ? item.recall_change_pp ?? -Infinity : item[mode]?.recall ?? -Infinity;
    return list.sort((a, b) => (descending ? key(b) - key(a) : key(a) - key(b)) || a.pattern.localeCompare(b.pattern));
  }, [data, descending, mode, sort]);
  const header = (key: Sort, label: string) => <button type="button" onClick={() => { if (sort === key) setDescending(!descending); else { setSort(key); setDescending(true); } }}
    aria-label={`Sort by ${label}`}>{label}<ArrowDownUp size={11} aria-hidden="true" className={sort === key ? 'sort-active' : undefined} /></button>;

  return <section className="panel pattern-panel" aria-labelledby="pattern-title">
    <div className="analysis-panel-head"><div><h2 id="pattern-title">Detection by pattern</h2>
      <p>Flagged participants · Threshold {data?.threshold ?? '…'}</p></div></div>
    {error ? <EmptyState icon={CircleAlert} title="Pattern results unavailable" action={<button type="button" className="button button-outline" onClick={onRetry}>Retry</button>}>{error.message}</EmptyState>
      : !data ? <div className="table-skeleton" aria-busy="true">{Array.from({ length: 6 }, (_, index) => <span key={index} className="skeleton" />)}</div> : <>
        <div className="analysis-table-scroll"><table className="analysis-table pattern-table">
          <thead><tr>
            <th scope="col">Pattern</th>
            <th scope="col" aria-sort={sort === 'size' ? (descending ? 'descending' : 'ascending') : undefined}>{header('size', 'Actual')}</th>
            <th scope="col">Detected</th><th scope="col">Missed</th>
            <th scope="col" aria-sort={sort === 'recall' ? (descending ? 'descending' : 'ascending') : undefined}>{header('recall', 'Recall')}</th>
            <th scope="col">Single-bank</th><th scope="col">Shared</th>
            <th scope="col" aria-sort={sort === 'change' ? (descending ? 'descending' : 'ascending') : undefined}>{header('change', 'Difference')}</th>
            <th scope="col">Pattern named<Tooltip label="About pattern naming" content="Share of flagged participants whose reason codes name this exact pattern. Detecting an account is not the same as identifying its pattern."><span aria-hidden="true">?</span></Tooltip></th>
          </tr></thead>
          <tbody>{items.map((item) => {
            const view = item[mode];
            return <tr key={item.pattern}>
              <th scope="row"><Tooltip label={`${item.pattern}: ${item.pattern_name}`} content={<><strong>{item.pattern_name}</strong><br />{PATTERN_DESCRIPTIONS[item.pattern as Pattern] ?? ''}</>}>
                <span className="pattern-code">{item.pattern}</span></Tooltip>{item.accounts_also_in_other_patterns > 0 && <small>{item.accounts_also_in_other_patterns} also in other patterns</small>}</th>
              <td>{number.format(item.participating_accounts)}</td>
              <td>{view ? number.format(view.flagged) : '—'}</td><td>{view ? number.format(view.missed) : '—'}</td>
              <td><Progress value={view?.recall ?? null} /></td>
              <td>{percent(item.single_bank?.recall)}</td><td>{percent(item.shared?.recall)}</td>
              <td><span className={`eval-change eval-${benefit(item.recall_change_pp, true)}`}>{ppDelta(item.recall_change_pp)}</span></td>
              <td>{view?.flagged ? `${number.format(view.flagged_with_pattern_reason)} of ${number.format(view.flagged)}` : '—'}</td>
            </tr>;
          })}</tbody>
        </table></div>
      </>}
  </section>;
}
