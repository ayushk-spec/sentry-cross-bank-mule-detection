import cytoscape, { type Core, type ElementDefinition } from 'cytoscape';
import { ArrowUpRight, Focus, Maximize, Minus, Plus, RotateCcw, Search, X } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { useDetectionAccount } from '../../hooks/useDetection';
import type { DetectionEdge, DetectionNetwork, DetectionNode, DetectionScope } from '../../types/detection';
import { label, riskTone, scoreText, titleForReason, transactionCount } from '../../utils/detection';
import { formatRupees, formatSimulationTime, number, shortAccount } from '../../utils/format';
import { Select } from '../ui/Controls';
import { FloatingTooltip, type Anchor } from '../ui/Tooltip';
import { SpherePlaybackButton, WireframeSphere } from '../ui/WireframeSphere';
import { accountArtwork } from './clusterArtwork';
import { clusterLayout, curvePoints, HUB_SIZE, type PlotPoint } from './clusterLayout';

type Tip = { anchor: Anchor; node?: DetectionNode; edge?: DetectionEdge };

function preferredMotion() { return !window.matchMedia('(prefers-reduced-motion: reduce)').matches; }

function fit(cy: Core, animated = false) {
  const options = { eles: cy.elements(':visible'), padding: cy.width() < 490 ? 20 : 30 };
  if (animated && preferredMotion()) cy.animate({ fit: options }, { duration: 220 });
  else cy.fit(options.eles, options.padding);
}

function focus(cy: Core, id: string, zoom = 1.15) {
  const node = cy.getElementById(id);
  if (!node.length) return;
  const level = Math.max(cy.zoom(), zoom);
  if (preferredMotion()) cy.animate({ center: { eles: node }, zoom: level }, { duration: 240 });
  else { cy.zoom(level); cy.center(node); }
}

function arrange(cy: Core, positions: Record<string, PlotPoint>, animate: boolean) {
  return cy.layout({ name: 'preset', positions, fit: false, animate: animate && preferredMotion(), animationDuration: 230,
    stop: () => { if (!cy.destroyed()) fit(cy); } }).run();
}

function highlight(cy: Core, selection: string | undefined, inspected = selection) {
  cy.batch(() => {
    cy.elements().removeClass('plot-dim plot-inspect plot-selected');
    if (selection) cy.getElementById(selection).addClass('plot-selected');
    if (!inspected) return;
    const active = cy.getElementById(inspected);
    if (active.empty()) return;
    const related = active.group() === 'nodes' ? active.closedNeighborhood() : active.connectedNodes().union(active);
    cy.elements(':visible').difference(related).addClass('plot-dim');
    related.addClass('plot-inspect');
  });
}

export default function InvestigationCanvas({ data, scope, banks, crossBank, labels, amounts, playing, onToggleRotation, onOpen }: {
  data: DetectionNetwork; scope: DetectionScope; banks: Map<string, string>; crossBank: boolean; labels: boolean; amounts: boolean;
  playing: boolean; onToggleRotation: () => void;
  onOpen: (node: DetectionNode) => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  const sphere = useRef<HTMLDivElement>(null);
  const graph = useRef<Core>(null);
  const layout = useRef<ReturnType<typeof arrange>>(null);
  const positions = useRef<Record<string, PlotPoint>>({});
  const selectionId = useRef<string>(undefined);
  const [selection, setSelection] = useState<DetectionNode>();
  const [tip, setTip] = useState<Tip>();
  const [detailId, setDetailId] = useState<string>();
  const [search, setSearch] = useState('');
  const detail = useDetectionAccount(scope, detailId);
  const node = tip?.node;
  const term = search.trim().toLowerCase();
  const matches = data.nodes.filter((item) => item.id.toLowerCase().includes(term)
    || (banks.get(item.bank_id) ?? item.bank_id).toLowerCase().includes(term));

  const select = useCallback((item?: DetectionNode) => {
    selectionId.current = item?.id;
    setSelection(item);
    if (graph.current) highlight(graph.current, item?.id);
  }, []);

  function find(item: DetectionNode) {
    select(item.is_center ? undefined : item);
    if (graph.current) focus(graph.current, item.id);
  }

  useEffect(() => {
    const id = tip?.node?.scored && !tip.node.external ? tip.node.account_id : null;
    if (!id) return;
    const timer = window.setTimeout(() => setDetailId(id), 160);
    return () => { window.clearTimeout(timer); setDetailId(undefined); };
  }, [tip?.node]);

  useEffect(() => {
    const host = container.current;
    const sphereLayer = sphere.current;
    if (!host || !sphereLayer) return;
    const styles = getComputedStyle(host);
    const color = (key: string) => styles.getPropertyValue(`--${key}`).trim();
    const nodes = new Map(data.nodes.map((item) => [item.id, item]));
    const edges = new Map(data.edges.map((edge) => [edge.id, edge]));
    const max = Math.max(1, ...data.edges.map((edge) => edge.total_amount));
    const cluster = clusterLayout(data);
    positions.current = cluster.positions;
    const hub = nodes.get(data.center);
    const ink = color('text-primary');
    const definitions: ElementDefinition[] = [
      { data: { id: data.center, label: `${shortAccount(data.center)}\nRisk ${scoreText(hub?.risk_score)}/100`, width: HUB_SIZE, height: HUB_SIZE },
        position: { ...cluster.positions[data.center] }, classes: 'center-account', grabbable: false },
      ...cluster.cards.map(({ node: item, position, amount, width, height }): ElementDefinition => {
        const tone = item.risk_score == null ? 'unscored' : riskTone(item.risk_score, scope.threshold, item.risk_level);
        const bank = banks.get(item.bank_id) ?? item.bank_id;
        const value = formatRupees(amount);
        const id = shortAccount(item.id);
        return { data: { id: item.id, width, height, riskColor: color(`plot-${tone}`),
          image: accountArtwork(width, height, bank, id, value, color(`plot-${tone}`), false),
          activeImage: accountArtwork(width, height, bank, id, value, color(`plot-${tone}`), true) }, position: { ...position }, classes: 'account-card' };
      }),
      ...data.edges.map((edge): ElementDefinition => ({ data: {
        id: edge.id, source: edge.source, target: edge.target, amount: formatRupees(edge.total_amount), size: 0.9 + Math.sqrt(edge.total_amount / max) * 1.7,
        color: color(edge.cross_bank ? 'plot-cross' : 'plot-edge'),
        ...curvePoints(edge, cluster.positions, data.center),
      }, classes: [edge.cross_bank ? 'cross-bank-link' : '', edge.source === data.center ? 'hub-outgoing' : ''].join(' ') })),
    ];

    const cy = cytoscape({ container: host, elements: definitions, layout: { name: 'preset', fit: false }, boxSelectionEnabled: false,
      minZoom: 0.14, maxZoom: 3.2, autounselectify: true, style: [
        { selector: 'node', style: { width: 'data(width)', height: 'data(height)', 'background-width': '100%', 'background-height': '100%',
          'background-fit': 'contain', 'background-image-containment': 'inside', 'background-color': color('experience-field'), 'overlay-opacity': 0 } },
        { selector: '.account-card', style: { shape: 'round-rectangle', 'corner-radius': '7px', 'border-width': 1.25, 'border-color': 'data(riskColor)' } },
        { selector: '.account-card.label-on', style: { 'background-image': 'data(image)', 'border-color': color('plot-edge') } },
        { selector: '.center-account', style: { shape: 'ellipse', label: 'data(label)', color: ink,
          'font-size': 15, 'font-family': 'IBM Plex Mono, monospace', 'text-wrap': 'wrap', 'text-valign': 'bottom', 'text-margin-y': 7,
          'text-background-color': color('experience-field'), 'text-background-opacity': 0.92, 'text-background-padding': '3px' } },
        { selector: 'edge', style: { width: 'data(size)', 'curve-style': 'unbundled-bezier', 'control-point-distances': 'data(distances)',
          'control-point-weights': 'data(weights)', 'source-endpoint': 'data(start)', 'target-endpoint': 'data(end)',
          'line-cap': 'round', 'line-color': 'data(color)', 'target-arrow-shape': 'triangle',
          'target-arrow-color': 'data(color)', 'arrow-scale': 0.89, opacity: 0.85, 'overlay-opacity': 0,
          'font-size': 9, 'text-rotation': 'autorotate', 'text-background-color': color('surface'), 'text-background-opacity': 0.86, 'text-background-padding': '2px' } },
        { selector: 'edge.hub-outgoing', style: { 'line-style': 'dashed', 'line-dash-pattern': [6, 4], 'source-arrow-shape': 'circle', 'source-arrow-color': 'data(color)' } },
        { selector: 'edge.amount-on', style: { label: 'data(amount)' } },
        { selector: '.plot-dim', style: { opacity: 0.23 } },
        { selector: 'edge.plot-inspect', style: { opacity: 1, width: 2.5, 'line-color': ink, 'target-arrow-color': ink, 'source-arrow-color': ink } },
        { selector: '.account-card.plot-inspect', style: { 'border-color': ink } },
        { selector: '.account-card.plot-selected', style: { opacity: 1, 'background-color': ink, 'border-color': ink } },
        { selector: '.account-card.plot-selected.label-on', style: { 'background-image': 'data(activeImage)' } },
        { selector: '.plot-hidden', style: { display: 'none' } },
      ] });
    // The renderer supports using manual endpoints for curves, but the JSON style types omit this value.
    cy.style().selector('edge').style('edge-distances', 'endpoints').update();
    graph.current = cy;
    const hubNode = cy.getElementById(data.center);
    const alignSphere = () => {
      const scale = cy.zoom();
      const { x, y } = hubNode.renderedPosition();
      const radius = HUB_SIZE * scale / 2;
      sphereLayer.style.transform = `translate(${x - radius}px, ${y - radius}px) scale(${scale})`;
      sphereLayer.style.opacity = hubNode.style('opacity');
    };
    const zoomAtSphere = (event: WheelEvent) => {
      if (!event.deltaY) return;
      event.preventDefault();
      const bounds = host.getBoundingClientRect();
      const pixels = event.deltaY * (event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? bounds.height : 1);
      cy.zoom({ level: cy.zoom() * Math.exp(-Math.max(-100, Math.min(100, pixels)) * 0.002),
        renderedPosition: { x: event.clientX - bounds.left, y: event.clientY - bounds.top } });
    };
    cy.on('viewport resize', alignSphere);
    hubNode.on('position style', alignSphere);
    sphereLayer.addEventListener('wheel', zoomAtSphere, { passive: false });
    const resize = new ResizeObserver(() => { cy.resize(); fit(cy); });
    resize.observe(host);
    layout.current = arrange(cy, positions.current, false);
    alignSphere();

    let hovered: string | undefined;
    const dismissHover = () => {
      if (hovered) highlight(cy, selectionId.current);
      hovered = undefined;
      host.style.cursor = '';
      setTip(undefined);
    };
    cy.on('mouseover', 'node, edge', (event) => {
      const id = event.target.id();
      const point = event.originalEvent as MouseEvent | undefined;
      const anchor = { x: point?.clientX ?? 0, y: point?.clientY ?? 0 };
      hovered = id;
      highlight(cy, selectionId.current, id);
      if (nodes.has(id)) host.style.cursor = 'pointer';
      setTip({ anchor, node: nodes.get(id), edge: edges.get(id) });
    });
    cy.on('mouseout', 'node, edge', dismissHover);
    cy.on('viewport grab', dismissHover);
    host.addEventListener('mouseleave', dismissHover);
    cy.on('tap', 'node, edge', (event) => {
      const id = event.target.id();
      const item = nodes.get(id);
      if (item?.is_center) { select(); focus(cy, item.id); return; }
      if (item) select(item);
      const box = host.getBoundingClientRect();
      setTip({ anchor: { x: box.left + event.renderedPosition.x, y: box.top + event.renderedPosition.y }, node: item, edge: edges.get(id) });
    });
    cy.on('tap', (event) => { if (event.target === cy) { select(); setTip(undefined); } });
    return () => {
      host.removeEventListener('mouseleave', dismissHover);
      sphereLayer.removeEventListener('wheel', zoomAtSphere);
      layout.current?.stop(); cy.stop(true, false); resize.disconnect(); cy.destroy(); graph.current = null;
    };
  }, [banks, data, scope.threshold, select]);

  useEffect(() => {
    const cy = graph.current;
    if (!cy) return;
    cy.batch(() => {
      cy.edges('.cross-bank-link').toggleClass('plot-hidden', !crossBank);
      cy.nodes().toggleClass('label-on', labels);
      cy.edges().toggleClass('amount-on', amounts);
    });
  }, [amounts, crossBank, data, labels]);

  function zoom(factor: number) {
    const cy = graph.current;
    if (!cy) return;
    const zoom = { level: cy.zoom() * factor, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } };
    if (preferredMotion()) cy.animate({ zoom }, { duration: 180, queue: false });
    else cy.zoom(zoom);
  }

  const detailData = node?.account_id === detailId ? detail.data : undefined;
  const count = detailData ? transactionCount(detailData.feature_values) : null;
  const reason = detailData?.reasons.find((item) => item.is_primary)?.title ?? titleForReason(detailData?.primary_reason ?? null);
  const edge = tip?.edge;

  return <div className="cluster-content" onKeyDown={(event) => {
    if (event.key === 'Escape' && selectionId.current) { select(); setTip(undefined); }
  }}>
    <div className="network-search">
      <label className="search-field"><Search size={15} /><input type="search" placeholder="Find in network" aria-label="Search visible network" value={search}
        onChange={(event) => setSearch(event.target.value)} onKeyDown={(event) => {
          if (event.key === 'Enter' && matches[0]) { event.preventDefault(); find(matches[0]); }
        }} /></label>
      <Select aria-label="Select network account" value="" onChange={(event) => {
        const item = data.nodes.find((candidate) => candidate.id === event.target.value);
        if (item) find(item);
      }}><option value="">{matches.length ? 'Network accounts' : 'No matches'}</option>
        {matches.map((item) => <option key={item.id} value={item.id}>{item.id} · {banks.get(item.bank_id) ?? item.bank_id}</option>)}
      </Select>
    </div>
    <div className="investigation-plot">
      <div className="cytoscape-host" ref={container} aria-hidden="true" />
      <div className="cluster-hub" ref={sphere} style={{ width: HUB_SIZE, height: HUB_SIZE }}>
        <WireframeSphere playing={playing} framed />
      </div>
      <div className="graph-tools" role="group" aria-label="Graph controls">
        <button type="button" className="icon-button" aria-label="Zoom in" title="Zoom in" onClick={() => zoom(1.2)}><Plus size={16} /></button>
        <button type="button" className="icon-button" aria-label="Zoom out" title="Zoom out" onClick={() => zoom(1 / 1.2)}><Minus size={16} /></button>
        <button type="button" className="icon-button" aria-label="Fit graph" title="Fit graph" onClick={() => { if (graph.current) fit(graph.current, true); }}><Maximize size={15} /></button>
        <button type="button" className="icon-button" aria-label="Focus selected account" title="Focus selected account" onClick={() => { if (graph.current) focus(graph.current, data.center); }}><Focus size={16} /></button>
        <button type="button" className="icon-button" aria-label="Reset graph layout" title="Reset graph layout" onClick={() => {
          if (graph.current) { layout.current?.stop(); layout.current = arrange(graph.current, positions.current, true); }
        }}><RotateCcw size={15} /></button>
        <SpherePlaybackButton playing={playing} onToggle={onToggleRotation} className="icon-button" />
      </div>
    </div>
    {selection && <div className="cluster-selection" aria-live="polite">
      <div><strong className="mono">{selection.id}</strong>
        <span>{banks.get(selection.bank_id) ?? selection.bank_id} · {selection.risk_score == null ? 'Unscored' : `Risk ${scoreText(selection.risk_score)}/100`}</span></div>
      {selection.scored && selection.account_id && !selection.external && <button type="button" className="button button-outline" onClick={() => onOpen(selection)}>Investigate <ArrowUpRight size={14} /></button>}
      <button type="button" className="icon-button" aria-label="Clear selected account" onClick={() => { select(); setTip(undefined); }}><X size={15} /></button>
    </div>}
    {tip && node && <FloatingTooltip anchor={tip.anchor}>
      <strong className="mono">{node.id}</strong><span>{banks.get(node.bank_id) ?? node.bank_id}</span><dl>
        <dt>Account type</dt><dd>{label(node.account_type)}</dd><dt>Risk score</dt><dd>{node.risk_score == null ? 'Unscored' : `${scoreText(node.risk_score)}/100`}</dd>
        {count != null && <><dt>Transactions</dt><dd>{number.format(count)}</dd></>}
        {detailData?.primary_reason && <><dt>Primary reason</dt><dd>{reason}</dd></>}
      </dl>
    </FloatingTooltip>}
    {tip && edge && <FloatingTooltip anchor={tip.anchor}>
      <strong>{edge.cross_bank ? 'Cross-bank transfer' : 'Same-bank transfer'}</strong><dl>
        <dt>Sender</dt><dd className="mono">{edge.source}</dd><dt>Receiver</dt><dd className="mono">{edge.target}</dd>
        <dt>Total amount</dt><dd>{formatRupees(edge.total_amount)}</dd><dt>Transactions</dt><dd>{number.format(edge.transaction_count)}</dd>
        <dt>First</dt><dd>{formatSimulationTime(edge.first_timestamp)}</dd><dt>Last</dt><dd>{formatSimulationTime(edge.last_timestamp)}</dd>
      </dl>
    </FloatingTooltip>}
  </div>;
}
