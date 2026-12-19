import { Maximize2, Minimize2, Network } from 'lucide-react';
import { lazy, Suspense, useEffect, useRef, useState } from 'react';
import type { DetectionNetwork, DetectionNode, DetectionScope, NetworkDepth } from '../../types/detection';
import { formatRupees, number } from '../../utils/format';
import { EmptyState, Segmented } from '../ui/Controls';
import { useSpherePlayback } from '../ui/WireframeSphere';

const Canvas = lazy(() => import('../graph/InvestigationCanvas'));

export function InvestigationNetwork({ data, error, scope, banks, depth, holdingHours, onDepth, onRetry, onOpen }: {
  data?: DetectionNetwork; error?: Error | null; scope: DetectionScope; banks: Map<string, string>; depth: NetworkDepth;
  holdingHours: number | null;
  onDepth: (depth: NetworkDepth) => void; onRetry: () => void; onOpen: (node: DetectionNode) => void;
}) {
  const panel = useRef<HTMLElement>(null);
  const [crossBank, setCrossBank] = useState(true);
  const [labels, setLabels] = useState(true);
  const [amounts, setAmounts] = useState(false);
  const [fullscreen, setFullscreen] = useState(false);
  const [playing, setPlaying] = useSpherePlayback();
  let incoming = 0;
  let outgoing = 0;
  if (data) {
    for (const edge of data.edges) {
      if (!crossBank && edge.cross_bank) continue;
      if (edge.target === data.center) incoming += edge.total_amount;
      if (edge.source === data.center) outgoing += edge.total_amount;
    }
  }

  useEffect(() => {
    if (!fullscreen) return;
    const stop = () => { if (!document.fullscreenElement) setFullscreen(false); };
    const escape = (event: KeyboardEvent) => { if (event.key === 'Escape' && !document.fullscreenElement) setFullscreen(false); };
    document.addEventListener('fullscreenchange', stop);
    window.addEventListener('keydown', escape);
    return () => { document.removeEventListener('fullscreenchange', stop); window.removeEventListener('keydown', escape); };
  }, [fullscreen]);

  async function toggleFullscreen() {
    if (fullscreen) {
      if (document.fullscreenElement === panel.current) await document.exitFullscreen();
      setFullscreen(false);
      return;
    }
    setFullscreen(true);
    try { await panel.current?.requestFullscreen?.(); }
    catch { /* The viewport overlay also works where browser fullscreen is unavailable. */ }
  }

  return <section ref={panel} className={`panel investigation-network${fullscreen ? ' investigation-fullscreen' : ''}`} aria-labelledby="network-title">
    <div className="analysis-panel-head"><div><h2 id="network-title">Transaction network</h2>
      <p>{data ? `${number.format(data.nodes.length)} accounts · ${number.format(data.edges.length)} directed links${data.truncated ? ' · Capped view' : ''}` : 'Visible transfers around this account'}</p></div>
      <button type="button" className="icon-button" aria-label={fullscreen ? 'Exit fullscreen graph' : 'Fullscreen graph'} title={fullscreen ? 'Exit fullscreen' : 'Fullscreen graph'} onClick={() => void toggleFullscreen()}>
        {fullscreen ? <Minimize2 size={16} /> : <Maximize2 size={16} />}
      </button>
    </div>
    <div className="network-toolbar"><Segmented label="Network depth" value={String(depth)} onChange={(value) => onDepth(value === '2' ? 2 : 1)}
      options={[{ value: '1', label: '1 hop' }, { value: '2', label: '2 hops' }]} />
      <div className="filter-toggles">
        <label><input type="checkbox" checked={crossBank} onChange={(event) => setCrossBank(event.target.checked)} /> Cross-bank</label>
        <label><input type="checkbox" checked={labels} onChange={(event) => setLabels(event.target.checked)} /> Labels</label>
        <label><input type="checkbox" checked={amounts} onChange={(event) => setAmounts(event.target.checked)} /> Amounts</label>
      </div>
    </div>
    {!!data?.edges.length && <dl className="cluster-totals">
      <div><dt>Incoming</dt><dd>{formatRupees(incoming)}</dd></div>
      {holdingHours != null && <div><dt>Median hold</dt><dd>{number.format(holdingHours)} h</dd></div>}
      <div><dt>Outgoing</dt><dd>{formatRupees(outgoing)}</dd></div>
    </dl>}
    {data && data.edges.length ? <Suspense fallback={<div className="analysis-panel-message" role="status">Loading network renderer…</div>}>
      <Canvas key={`${scope.runId}/${data.center}/${depth}`} data={data} scope={scope} banks={banks} crossBank={crossBank} labels={labels} amounts={amounts}
        playing={playing} onToggleRotation={() => setPlaying((value) => !value)} onOpen={onOpen} />
    </Suspense> : <div className="investigation-plot graph-empty" aria-busy={!data && !error}>
      <EmptyState icon={Network} title={error ? 'Network unavailable' : data ? 'No visible transfers' : 'Loading network'}
        action={error && <button type="button" className="button button-outline" onClick={onRetry}>Retry</button>}>
        {error?.message ?? (data ? 'This account has no recorded transfers in the selected scope.' : 'Retrieving the scoped transaction neighbourhood.')}
      </EmptyState>
    </div>}
    <div className="analysis-legend" aria-label="Network legend">
      <span className="risk-tone-normal"><i />Normal</span><span className="risk-tone-watch"><i />Low risk</span>
      <span className="risk-tone-high"><i />High risk</span><span className="risk-tone-critical"><i />Critical</span>
      <span className="risk-tone-unscored"><i />Unscored</span><span className="network-cross-legend"><i />Cross-bank transfer</span>
      <span className="network-outgoing-legend"><i />Outgoing from this account</span>
    </div>
  </section>;
}
