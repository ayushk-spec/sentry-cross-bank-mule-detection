import { X } from 'lucide-react';
import { useEffect, useState } from 'react';
import type { EvaluationMode, FalsePositiveBreakdown, PatternList, ReasonCount, SweepPoint } from '../../types/evaluation';
import { percent, reasonLabel } from '../../utils/evaluation';
import { number } from '../../utils/format';
import { Segmented } from '../ui/Controls';
import { FloatingTooltip, type Anchor } from '../ui/Tooltip';

type Cell = 'tp' | 'fn' | 'fp' | 'tn';
const CELLS: Record<Cell, { abbr: string; name: string; help: string; key: keyof Pick<SweepPoint, 'true_positives' | 'false_negatives' | 'false_positives' | 'true_negatives'>; denominator: string }> = {
  tp: { abbr: 'TP', name: 'True positive', help: 'Correctly detected mule accounts.', key: 'true_positives', denominator: 'of actual mules (recall)' },
  fn: { abbr: 'FN', name: 'False negative', help: 'Mule accounts missed by detection.', key: 'false_negatives', denominator: 'of actual mules' },
  fp: { abbr: 'FP', name: 'False positive', help: 'Legitimate accounts incorrectly flagged.', key: 'false_positives', denominator: 'of legitimate accounts (FPR)' },
  tn: { abbr: 'TN', name: 'True negative', help: 'Correctly classified legitimate accounts.', key: 'true_negatives', denominator: 'of legitimate accounts' },
};

/** Aggregate, evaluation-only breakdown of one cell. No individual labelled accounts are listed. */
function Breakdown({ cell, mode, patterns, falsePositives, settled, onClose }: {
  cell: Cell; mode: EvaluationMode; patterns?: PatternList; falsePositives?: FalsePositiveBreakdown; settled: number; onClose: () => void;
}) {
  const byPattern = cell === 'tp' || cell === 'fn';
  const rows: { key: string; label: string; value: number; total: number; reasons?: ReasonCount[] }[] = byPattern
    ? (patterns?.items ?? []).flatMap((item) => item[mode] ? [{ key: item.pattern, label: `${item.pattern} · ${item.pattern_name}`, value: cell === 'tp' ? item[mode]!.flagged : item[mode]!.missed, total: item.participating_accounts }] : [])
    : (falsePositives?.items ?? []).map((item) => ({ key: item.account_type, label: item.label, value: cell === 'fp' ? item[mode].incorrectly_flagged : item[mode].correctly_unflagged, total: item.legitimate_accounts,
      reasons: cell === 'fp' ? item[mode].top_reason_codes : [] }));
  const loading = byPattern ? !patterns : !falsePositives;
  const max = Math.max(1, ...rows.map((row) => row.value));
  return <div className="matrix-breakdown" role="region" aria-label={`${CELLS[cell].name} breakdown`}>
    <div className="matrix-breakdown-head"><strong>{CELLS[cell].name}s by {byPattern ? 'planted pattern' : 'account type'}</strong>
      <button type="button" className="icon-button" aria-label="Close breakdown" onClick={onClose}><X size={13} /></button></div>
    {loading ? <span className="skeleton impact-skeleton" /> : <ul>
      {rows.map((row) => <li key={row.key}>
        <span>{row.label}</span><i aria-hidden="true"><b style={{ width: `${row.value / max * 100}%` }} /></i>
        <strong>{number.format(row.value)}<small> / {number.format(row.total)}</small></strong>
        {row.reasons && row.reasons.length > 0 && <small className="breakdown-reasons">Most common reasons: {row.reasons.slice(0, 3).map((reason) => reasonLabel(reason.code)).join(', ')}</small>}
      </li>)}
    </ul>}
    <p>Threshold {settled}{byPattern ? '. Rows can overlap because accounts can belong to several patterns.' : '. Legitimate accounts only.'} Counts only, with individual labels hidden.</p>
  </div>;
}

export function ConfusionMatrix({ point, mode, patterns, falsePositives, settled, threshold }: {
  point?: SweepPoint; mode: EvaluationMode; patterns?: PatternList; falsePositives?: FalsePositiveBreakdown; settled: number; threshold: number;
}) {
  const [unit, setUnit] = useState<'count' | 'percent'>('count');
  const [hover, setHover] = useState<{ cell: Cell; anchor: Anchor }>();
  const [open, setOpen] = useState<Cell>();
  const total = point ? point.true_positives + point.false_negatives + point.false_positives + point.true_negatives : 0;
  const mules = point ? point.true_positives + point.false_negatives : 0;
  const legit = point ? point.false_positives + point.true_negatives : 0;
  const share = (value: number) => total ? value / total : null;

  useEffect(() => {
    if (!hover) return;
    const clear = () => setHover(undefined);
    window.addEventListener('scroll', clear, true);
    return () => window.removeEventListener('scroll', clear, true);
  }, [hover]);

  const renderCell = (cell: Cell) => {
    const spec = CELLS[cell];
    const value = point?.[spec.key] ?? 0;
    const rowTotal = cell === 'tp' || cell === 'fn' ? mules : legit;
    return <button type="button" key={cell} className={`matrix-cell-eval cell-${cell}`} aria-pressed={open === cell}
      aria-label={`${spec.name}: ${number.format(value)} accounts, ${percent(share(value))} of all evaluated. ${spec.help} Open breakdown.`}
      onPointerEnter={(event) => setHover({ cell, anchor: { x: event.clientX, y: event.clientY } })}
      onPointerMove={(event) => setHover({ cell, anchor: { x: event.clientX, y: event.clientY } })}
      onPointerLeave={() => setHover(undefined)}
      onFocus={(event) => { if (!event.currentTarget.matches(':focus-visible')) return; const rect = event.currentTarget.getBoundingClientRect(); setHover({ cell, anchor: { x: rect.left + 12, y: rect.bottom } }); }}
      onBlur={() => setHover(undefined)}
      onClick={() => { setHover(undefined); setOpen(open === cell ? undefined : cell); }}>
      <span className="cell-abbr">{spec.abbr}</span>
      <strong>{unit === 'count' ? number.format(value) : percent(share(value))}</strong>
      <span className="cell-name">{spec.help.replace(/\.$/, '')}</span>
      <small>{unit === 'count' ? `${percent(share(value))} of all` : `${number.format(value)} accounts`} · {percent(rowTotal ? value / rowTotal : null)} of row</small>
    </button>;
  };

  return <section className="panel matrix-panel" aria-labelledby="matrix-title">
    <div className="analysis-panel-head"><div><h2 id="matrix-title">Confusion Matrix</h2>
      <p>{point ? `${number.format(total)} evaluated accounts at threshold ${threshold}` : 'Loading'}</p></div>
      <Segmented label="Matrix values" value={unit} onChange={setUnit} options={[{ value: 'count', label: 'Count' }, { value: 'percent', label: 'Percentage' }]} />
    </div>
    {!point ? <div className="matrix-skeleton skeleton" aria-busy="true" /> : <div className="matrix-grid" role="group" aria-label="Confusion matrix: rows are actual class, columns are predicted class">
      <span className="matrix-corner" aria-hidden="true" />
      <span className="matrix-axis matrix-axis-top">Predicted</span>
      <span className="matrix-head" aria-hidden="true" />
      <span className="matrix-head">Mule</span><span className="matrix-head">Normal</span>
      <span className="matrix-row-head">Actual<br />Mule</span>{renderCell('tp')}{renderCell('fn')}
      <span className="matrix-row-head">Actual<br />Normal</span>{renderCell('fp')}{renderCell('tn')}
    </div>}
    {open && <Breakdown cell={open} mode={mode} patterns={patterns} falsePositives={falsePositives} settled={settled} onClose={() => setOpen(undefined)} />}
    {!open && point && <p className="analysis-panel-message">Select a cell for details. {number.format(mules)} mules · {number.format(legit)} legitimate accounts.</p>}
    {hover && point && <FloatingTooltip anchor={hover.anchor} className="comparison-tooltip chart-tooltip">
      <strong>{CELLS[hover.cell].name} ({CELLS[hover.cell].abbr})</strong>
      <span>{CELLS[hover.cell].help}</span>
      <dl><div><dt>Accounts</dt><dd>{number.format(point[CELLS[hover.cell].key])}</dd></div>
        <div><dt>Of all evaluated</dt><dd>{percent(share(point[CELLS[hover.cell].key]))}</dd></div>
        <div><dt>{CELLS[hover.cell].denominator}</dt><dd>{percent((hover.cell === 'tp' || hover.cell === 'fn' ? mules : legit) ? point[CELLS[hover.cell].key] / (hover.cell === 'tp' || hover.cell === 'fn' ? mules : legit) : null)}</dd></div></dl>
    </FloatingTooltip>}
  </section>;
}
