import { memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type KeyboardEvent as ReactKeyboardEvent, type MouseEvent } from 'react';
import type { DetectionScope, HeatmapAccount } from '../../types/detection';
import { riskCellLabel, riskTone } from '../../utils/detection';
import { AccountPreview, type AccountPreviewState } from './AccountPreview';

export type Density = 'compact' | 'standard' | 'large';
export const HEATMAP_SCROLL = 'fin06:heatmap-scroll:';
type ScrollState = { page: number; grid: number; selected: string };
type Row = { top: number; start: number; title?: string; accounts: HeatmapAccount[] };

export function savedHeatmap(location: string): ScrollState | undefined {
  try { return JSON.parse(sessionStorage.getItem(HEATMAP_SCROLL + location) ?? 'null') ?? undefined; }
  catch { return undefined; }
}

function rowLayout(accounts: HeatmapAccount[], columns: number, stride: number, bankNames: Map<string, string>, group: boolean) {
  const rows: Row[] = [];
  let top = 0;
  let start = 0;
  const groups = new Map<string, HeatmapAccount[]>();
  if (group) for (const account of accounts) {
    const list = groups.get(account.bank_id) ?? [];
    list.push(account);
    groups.set(account.bank_id, list);
  }
  const blocks = group ? [...groups.entries()].sort(([a], [b]) => a.localeCompare(b)) : [['', accounts] as const];
  for (const [bank, list] of blocks) {
    if (group) {
      rows.push({ top, start, title: `${bankNames.get(bank) ?? bank} · ${list.length.toLocaleString('en-IN')} accounts`, accounts: [] });
      top += 27;
    }
    for (let offset = 0; offset < list.length; offset += columns) {
      rows.push({ top, start: start + offset, accounts: list.slice(offset, offset + columns) });
      top += stride;
    }
    if (group) top += 7;
    start += list.length;
  }
  return { rows, height: top };
}

function cellFill(account: HeatmapAccount, threshold: number) {
  const tone = riskTone(account.combined_score, threshold, account.risk_level);
  const lower = tone === 'normal' ? 0 : tone === 'watch' ? 25 : threshold;
  const upper = tone === 'normal' ? Math.min(25, threshold) : tone === 'watch' ? threshold : 100;
  const progress = Math.max(0, Math.min(1, (account.combined_score - lower) / Math.max(1, upper - lower)));
  return { tone, ink: `${Math.round(51 + 49 * progress)}%` };
}

const WindowedMatrix = memo(function WindowedMatrix({ accounts, banks, threshold, density, group, location, onPreview, onOpen }: {
  accounts: HeatmapAccount[]; banks: Map<string, string>; threshold: number; density: Density; group: boolean; location: string;
  onPreview: (preview?: AccountPreviewState) => void; onOpen: (account: HeatmapAccount, gridScroll?: number) => void;
}) {
  const scroller = useRef<HTMLDivElement>(null);
  const [metrics, setMetrics] = useState({ width: 0, height: 420, touch: false });
  const [scroll, setScroll] = useState(0);
  const [focus, setFocus] = useState(0);
  const touchTap = useRef(false);
  const restored = useRef(false);
  const pendingFocus = useRef<number>(undefined);
  const state = useMemo(() => savedHeatmap(location), [location]);
  const scale = { compact: 14, standard: 18, large: 22 } as const;
  const cell = metrics.touch ? Math.max(22, scale[density] + 3) : scale[density];
  const stride = cell + 4;
  const columns = Math.max(1, Math.floor((metrics.width + 4) / stride));
  const layout = useMemo(() => rowLayout(accounts, columns, stride, banks, group), [accounts, banks, columns, group, stride]);
  const rows = metrics.width ? layout.rows.filter((row) => row.top + stride >= scroll - 78 && row.top <= scroll + metrics.height + 78) : [];
  const inWindow = rows.some((row) => focus >= row.start && focus < row.start + row.accounts.length);
  const tabIndex = inWindow ? focus : rows.find((row) => row.accounts.length)?.start;

  useEffect(() => {
    const element = scroller.current;
    if (!element) return;
    const touch = window.matchMedia('(pointer: coarse)');
    const measure = () => setMetrics({ width: element.clientWidth - 24, height: element.clientHeight, touch: touch.matches });
    const resize = new ResizeObserver(measure);
    resize.observe(element);
    touch.addEventListener('change', measure);
    return () => { resize.disconnect(); touch.removeEventListener('change', measure); };
  }, []);

  useLayoutEffect(() => {
    if (!metrics.width || restored.current || !scroller.current) return;
    restored.current = true;
    scroller.current.scrollTop = state?.grid ?? 0;
    setScroll(scroller.current.scrollTop);
  }, [metrics.width, state]);

  useLayoutEffect(() => {
    if (pendingFocus.current == null) return;
    const target = scroller.current?.querySelector<HTMLButtonElement>(`button[data-position="${pendingFocus.current}"]`);
    if (target) { pendingFocus.current = undefined; target.focus({ preventScroll: true }); }
  }, [focus, scroll]);

  function move(event: ReactKeyboardEvent<HTMLButtonElement>, index: number) {
    if (event.key === 'Escape') { onPreview(); return; }
    const next = { ArrowRight: index + 1, ArrowLeft: index - 1, ArrowDown: index + columns, ArrowUp: index - columns,
      Home: 0, End: accounts.length - 1 }[event.key];
    if (next == null) return;
    event.preventDefault();
    const target = Math.max(0, Math.min(next, accounts.length - 1));
    const row = layout.rows.find((item) => target >= item.start && target < item.start + item.accounts.length);
    const element = scroller.current;
    if (!row || !element || target === index) return;
    if (row.top < element.scrollTop + 8) element.scrollTop = Math.max(0, row.top - 8);
    else if (row.top + stride + 12 > element.scrollTop + element.clientHeight) element.scrollTop = row.top + stride + 12 - element.clientHeight;
    pendingFocus.current = target;
    setFocus(target);
    setScroll(element.scrollTop);
  }

  function select(event: MouseEvent<HTMLButtonElement>, account: HeatmapAccount) {
    const mobile = touchTap.current || window.matchMedia('(pointer: coarse)').matches;
    if (!mobile || event.detail === 0) { onOpen(account, scroller.current?.scrollTop ?? 0); return; }
    const box = event.currentTarget.getBoundingClientRect();
    onPreview({ account, touch: true, anchor: { x: box.left, y: box.bottom } });
  }

  return <div ref={scroller} className="heat-scroll" style={{ '--grid-height': `${layout.height + 24}px`, '--heat-cell': `${cell}px` } as CSSProperties}
    aria-label="Account risk blocks. Use arrow keys to move and Enter to investigate." role="group"
    onScroll={(event) => { setScroll(event.currentTarget.scrollTop); onPreview(); }}>
    <div className="heat-window" style={{ height: layout.height }}>
      {rows.map((row) => row.title ? <div key={row.title} className="heat-bank-label" style={{ top: row.top }}>{row.title}</div> :
        <div className="heat-window-row" style={{ top: row.top }} key={row.start}>
          {row.accounts.map((account, index) => {
            const position = row.start + index;
            const { tone, ink } = cellFill(account, threshold);
            const bank = banks.get(account.bank_id) ?? account.bank_id;
            return <button type="button" key={account.account_id} className={`matrix-cell risk-tone-${tone}${state?.selected === account.account_id ? ' matrix-selected' : ''}`}
              style={{ '--heat-ink': ink } as CSSProperties} data-position={position} tabIndex={position === tabIndex ? 0 : -1}
              aria-label={riskCellLabel(account, bank)} aria-describedby="heatmap-account-preview"
              onFocus={(event) => {
                setFocus(position);
                if (!event.currentTarget.matches(':focus-visible')) return;
                const box = event.currentTarget.getBoundingClientRect();
                onPreview({ account, touch: false, anchor: { x: box.left, y: box.bottom } });
              }} onBlur={() => onPreview()} onPointerDown={(event) => { touchTap.current = event.pointerType === 'touch'; }}
              onPointerEnter={(event) => { if (event.pointerType !== 'touch') onPreview({ account, touch: false, anchor: { x: event.clientX, y: event.clientY } }); }}
              onPointerLeave={() => onPreview()} onKeyDown={(event) => move(event, position)} onClick={(event) => select(event, account)} />;
          })}
        </div>)}
    </div>
  </div>;
});

export function HeatmapGrid({ accounts, banks, scope, density, group, location, onOpen }: {
  accounts: HeatmapAccount[]; banks: Map<string, string>; scope: DetectionScope; density: Density; group: boolean; location: string;
  onOpen: (account: HeatmapAccount, gridScroll?: number) => void;
}) {
  const [preview, setPreview] = useState<AccountPreviewState>();
  const timer = useRef<number>(undefined);
  const container = useRef<HTMLDivElement>(null);
  const onPreview = useCallback((next?: AccountPreviewState) => {
    window.clearTimeout(timer.current);
    if (!next) { setPreview((current) => current?.touch ? current : undefined); return; }
    if (next.touch) { setPreview(next); return; }
    timer.current = window.setTimeout(() => setPreview((current) => current?.touch ? current : next), 70);
  }, []);
  const close = useCallback(() => { window.clearTimeout(timer.current); setPreview(undefined); }, []);

  useEffect(() => {
    const dismiss = (event: KeyboardEvent) => { if (event.key === 'Escape') close(); };
    window.addEventListener('keydown', dismiss);
    return () => { window.clearTimeout(timer.current); window.removeEventListener('keydown', dismiss); };
  }, [close]);

  return <div ref={container}>
    <WindowedMatrix accounts={accounts} banks={banks} threshold={scope.threshold} density={density} group={group} location={location} onPreview={onPreview} onOpen={onOpen} />
    {preview && <AccountPreview preview={preview} scope={scope} bank={banks.get(preview.account.bank_id) ?? preview.account.bank_id}
      onClose={close} onInvestigate={(account) => onOpen(account, container.current?.querySelector('.heat-scroll')?.scrollTop ?? 0)} />}
  </div>;
}
