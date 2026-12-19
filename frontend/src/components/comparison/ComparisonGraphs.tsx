import cytoscape, { type Core, type ElementDefinition, type EventObject, type StylesheetJson } from 'cytoscape';
import { ArrowUpRight, Focus, GitCompareArrows, Maximize, Maximize2, Minimize2, Minus, Play, Plus, RotateCcw, SkipForward, X } from 'lucide-react';
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useComparisonDetail } from '../../hooks/useComparison';
import type { ComparisonContext, ComparisonDepth, ComparisonEdge, ComparisonGraph, ComparisonNetwork, ComparisonNode } from '../../types/comparison';
import { accountTypeLabel, count, levelLabel, nodeTone, points, RISK_COLORS, STATUS_LABELS } from '../../utils/comparison';
import { scoreText, titleForReason } from '../../utils/detection';
import { formatRupees, formatSimulationTime, number, shortAccount } from '../../utils/format';
import { Segmented, Select } from '../ui/Controls';
import { FloatingTooltip, type Anchor } from '../ui/Tooltip';
import { comparisonLayout, curveDistance, SUPERSAMPLE, tapPoint, type Point } from './comparisonLayout';

type View = 'single' | 'shared';
type Graphs = { single: Core; shared: Core };
type Tip = { anchor: Anchor; view: View; id: string };
type Selection = { view: View; id: string };
type Reveal = 'idle' | 'playing' | 'done';

const INK = '#eff9f0';
const SHAPES: Record<string, string> = { individual: 'ellipse', merchant: 'round-rectangle', payroll: 'round-hexagon', remittance: 'round-diamond' };
const VISIBILITY_LABELS: Record<string, string> = {
  common: 'Visible to the bank and in the shared view', limit_affected: 'Hidden on the left only by the display limit',
  bank_visible_newly_linked: 'Bank-visible transfer, newly linked in the shared view', shared_only: 'Visible only in the shared view',
};

const motionAllowed = () => !window.matchMedia('(prefers-reduced-motion: reduce)').matches;

/**
 * Cytoscape compares font size against a power-of-two texture scale that includes the pixel ratio, so with supersampling
 * this hides account labels until they are about 7px on screen instead of drawing them as unreadable specks.
 */
const LABEL_MIN = 20;

const STYLE: StylesheetJson = [
  { selector: 'node', style: {
    width: 'data(size)', height: 'data(size)', shape: 'data(shape)' as never, 'background-color': 'data(color)', 'border-width': 1.5,
    'border-color': '#070707', 'overlay-opacity': 0, 'font-family': 'IBM Plex Mono, monospace', 'font-size': 9, color: '#d4d4d4',
    'text-valign': 'bottom', 'text-margin-y': 4, 'min-zoomed-font-size': LABEL_MIN, 'text-wrap': 'wrap',
    'transition-property': 'opacity, border-color, border-width, underlay-opacity', 'transition-duration': 340, 'transition-timing-function': 'ease-out-cubic',
  } },
  { selector: 'node.labels-on', style: { label: 'data(label)' } },
  { selector: 'node.center', style: { label: 'data(label)', 'font-size': 15, 'min-zoomed-font-size': 4, color: '#f7f7f7', 'font-weight': 600, 'border-width': 3.5,
    'border-color': '#f7f7f7', 'underlay-color': INK, 'underlay-opacity': 0.14, 'underlay-padding': 9, 'underlay-shape': 'ellipse', 'text-margin-y': 8,
    'text-background-color': '#070707', 'text-background-opacity': 0.82, 'text-background-padding': '2px', 'text-background-shape': 'roundrectangle' } },
  { selector: 'node.emph', style: { 'border-color': INK, 'border-width': 2.2 } },
  { selector: 'node.limit', style: { opacity: 0.42 } },
  { selector: 'node.pulse', style: { 'underlay-color': '#ef4444', 'underlay-opacity': 0.32, 'underlay-padding': 7, 'border-color': '#f7f7f7', 'border-width': 2.5, 'border-style': 'solid' } },
  { selector: 'node.counterpart', style: { 'underlay-color': INK, 'underlay-opacity': 0.34, 'underlay-padding': 7 } },
  { selector: 'node.selected', style: { label: 'data(label)', 'min-zoomed-font-size': 4, 'border-color': '#f7f7f7', 'border-width': 3.5, 'border-style': 'solid',
    'underlay-color': INK, 'underlay-opacity': 0.22, 'underlay-padding': 8, color: '#f7f7f7', 'z-index': 9 } },
  { selector: 'edge', style: {
    width: 'data(width)', 'curve-style': 'unbundled-bezier', 'control-point-distances': 'data(curve)', 'control-point-weights': 0.5,
    'line-color': '#545454', 'target-arrow-color': '#545454', 'target-arrow-shape': 'triangle', 'arrow-scale': 0.75, 'line-cap': 'round',
    opacity: 0.7, 'overlay-opacity': 0, 'font-size': 7, color: '#c9c9c9', 'text-rotation': 'autorotate', 'min-zoomed-font-size': LABEL_MIN,
    'text-background-color': '#0a0a0a', 'text-background-opacity': 0.85, 'text-background-padding': '1.5px',
    'transition-property': 'opacity, line-color, width', 'transition-duration': 340, 'transition-timing-function': 'ease-out-cubic',
  } },
  { selector: 'edge.cross', style: { 'line-color': '#5fae84', 'target-arrow-color': '#5fae84' } },
  { selector: 'edge.emph', style: { 'line-color': INK, 'target-arrow-color': INK, opacity: 0.55, 'z-index': 4 } },
  // Arrowheads under ~4px read as noise, so they appear only once the graph is zoomed in.
  { selector: 'edge.far', style: { 'target-arrow-shape': 'none' } },
  { selector: 'edge.limit', style: { opacity: 0.3 } },
  { selector: 'edge.amount-on', style: { label: 'data(amount)' } },
  { selector: '.dim', style: { opacity: 0.12 } },
  { selector: 'edge.inspect', style: { opacity: 1, 'line-color': '#f7f7f7', 'target-arrow-color': '#f7f7f7', 'z-index': 8 } },
  { selector: 'edge.selected', style: { opacity: 1, width: 3.2, 'line-color': '#ffffff', 'target-arrow-color': '#ffffff', 'arrow-scale': 1, 'z-index': 10 } },
];

interface Prepared {
  positions: Record<string, Point>;
  single: ElementDefinition[];
  shared: ElementDefinition[];
  nodes: Record<View, Map<string, ComparisonNode>>;
  edges: Record<View, Map<string, ComparisonEdge>>;
  degree: Record<View, Map<string, number>>;
  banks: Record<View, number>;
  newlyFlagged: number;
}

function prepare(network: ComparisonNetwork, threshold: number): Prepared {
  const positions = comparisonLayout(network);
  const max = Math.max(1, ...network.shared_graph.edges.map((edge) => edge.total_amount), ...network.single_bank_graph.edges.map((edge) => edge.total_amount));
  const build = (graph: ComparisonGraph, view: View): ElementDefinition[] => {
    const hops = new Map(graph.nodes.map((node) => [node.id, node.hop]));
    return [
    ...graph.nodes.map((node): ElementDefinition => {
      const external = node.visibility_status === 'external_counterparty';
      const score = external ? null : node.risk_score;
      const previous = view === 'shared' ? node.single_bank_risk_score ?? null : score;
      const name = node.account_id ?? shortAccount(node.id);
      const point = positions[node.id] ?? { x: 0, y: 0 };
      const size = node.is_center ? 46 : node.hop <= 1 ? 24 : node.hop === 2 ? 19 : 16;
      return {
        data: {
          id: node.id, size: node.flagged && !node.is_center ? size + 3 : size, shape: SHAPES[node.account_type ?? ''] ?? 'ellipse',
          color: RISK_COLORS[nodeTone(score, threshold, external ? null : node.risk_level)],
          prevColor: RISK_COLORS[nodeTone(previous, threshold)],
          label: node.is_center ? `${name}\n${scoreText(score)}/100` : name,
          prevLabel: node.is_center ? `${name}\n${scoreText(previous)}/100` : name,
          hop: node.hop, angle: Math.atan2(point.y, point.x),
        },
        position: { ...point },
        classes: [node.is_center ? 'center' : '', external ? 'external' : '', node.node_status === 'new' ? 'new' : '',
          node.node_status === 'limit_affected' ? 'limit' : '', view === 'shared' && node.comparison_status === 'NEWLY_FLAGGED' ? 'newly-flagged' : ''].join(' '),
      };
    }),
    ...graph.edges.map((edge): ElementDefinition => ({
      data: { id: edge.id, source: edge.source, target: edge.target, width: 1.1 + Math.sqrt(edge.total_amount / max) * 2.6,
        curve: curveDistance(positions[edge.source], positions[edge.target]), amount: formatRupees(edge.total_amount),
        hop: Math.min(hops.get(edge.source) ?? 9, hops.get(edge.target) ?? 9) },
      classes: [edge.cross_bank ? 'cross' : '', view === 'shared' && edge.newly_visible ? 'newly' : '', edge.visibility === 'limit_affected' ? 'limit' : ''].join(' '),
    })),
    ];
  };
  const index = (graph: ComparisonGraph) => {
    const degree = new Map<string, number>();
    for (const edge of graph.edges) for (const id of [edge.source, edge.target]) degree.set(id, (degree.get(id) ?? 0) + 1);
    return { nodes: new Map(graph.nodes.map((node) => [node.id, node])), edges: new Map(graph.edges.map((edge) => [edge.id, edge])), degree,
      banks: new Set(graph.nodes.map((node) => node.bank_id)).size };
  };
  const single = index(network.single_bank_graph);
  const shared = index(network.shared_graph);
  return {
    positions, single: build(network.single_bank_graph, 'single'), shared: build(network.shared_graph, 'shared'),
    nodes: { single: single.nodes, shared: shared.nodes }, edges: { single: single.edges, shared: shared.edges },
    degree: { single: single.degree, shared: shared.degree }, banks: { single: single.banks, shared: shared.banks },
    newlyFlagged: network.shared_graph.nodes.filter((node) => node.comparison_status === 'NEWLY_FLAGGED').length,
  };
}

function fit(cy: Core, animate = false) {
  if (!cy.width() || !cy.height()) return false;
  const padding = cy.width() < 420 ? 18 : 30;
  if (animate && motionAllowed()) cy.animate({ fit: { eles: cy.elements(), padding } }, { duration: 440, easing: 'ease-out-cubic' });
  else cy.fit(cy.elements(), padding);
  return true;
}

function inspect(cy: Core, id: string | undefined) {
  cy.batch(() => {
    cy.elements().removeClass('dim inspect');
    if (!id) return;
    const target = cy.getElementById(id);
    if (target.empty()) return;
    const related = target.group() === 'nodes' ? target.closedNeighborhood() : target.connectedNodes().union(target);
    cy.elements().difference(related).addClass('dim');
    related.edges().addClass('inspect');
    if (target.group() === 'edges') target.addClass('inspect');
  });
}

export default function ComparisonGraphs({ network, context, banks, depth, mobileView, caption, onDepth, onMobileView, onCompare, onInvestigate }: {
  network: ComparisonNetwork; context: ComparisonContext; banks: Map<string, string>; depth: ComparisonDepth; mobileView: View; caption?: ReactNode;
  onDepth: (depth: ComparisonDepth) => void; onMobileView: (view: View) => void;
  onCompare: (accountId: string) => void; onInvestigate: (accountId: string) => void;
}) {
  const workspace = useRef<HTMLElement>(null);
  const singleHost = useRef<HTMLDivElement>(null);
  const sharedHost = useRef<HTMLDivElement>(null);
  const graphs = useRef<Graphs>(null);
  const syncRef = useRef(false);
  const selectionRef = useRef<Selection>(undefined);
  const timers = useRef<number[]>([]);
  const [sync, setSync] = useState(false);
  const [labels, setLabels] = useState(true);
  const [amounts, setAmounts] = useState(false);
  const [emphasis, setEmphasis] = useState(true);
  const [fullscreen, setFullscreen] = useState(false);
  const [reveal, setReveal] = useState<Reveal>('idle');
  const [selection, setSelection] = useState<Selection>();
  const [tip, setTip] = useState<Tip>();
  const [detailId, setDetailId] = useState<string>();
  const prepared = useMemo(() => prepare(network, context.threshold), [network, context.threshold]);
  const detail = useComparisonDetail(context, detailId);

  const applySelection = useCallback((next: Selection | undefined) => {
    selectionRef.current = next;
    setSelection(next);
    const pair = graphs.current;
    if (!pair) return;
    for (const view of ['single', 'shared'] as const) {
      const cy = pair[view];
      cy.batch(() => {
        cy.elements().removeClass('selected');
        if (next && (syncRef.current || next.view === view)) cy.getElementById(next.id).addClass('selected');
      });
    }
  }, []);

  const clearTimers = useCallback(() => { timers.current.forEach((timer) => window.clearTimeout(timer)); timers.current = []; }, []);

  const settle = useCallback((keepPulse: boolean) => {
    clearTimers();
    const cy = graphs.current?.shared;
    if (!cy) return;
    cy.elements().stop(true, false);
    cy.batch(() => {
      cy.elements().removeStyle();
      cy.nodes('.newly-flagged').toggleClass('pulse', keepPulse);
    });
  }, [clearTimers]);

  useEffect(() => {
    const singleElement = singleHost.current;
    const sharedElement = sharedHost.current;
    if (!singleElement || !sharedElement) return;
    const make = (host: HTMLDivElement, elements: ElementDefinition[]) => {
      const cy = cytoscape({ container: host, elements, style: STYLE, layout: { name: 'preset', fit: false }, minZoom: 0.1, maxZoom: 3.5,
        boxSelectionEnabled: false, autounselectify: true, pixelRatio: SUPERSAMPLE });
      let far: boolean | undefined;
      cy.on('zoom', () => {
        const next = cy.zoom() < 0.85;
        if (next === far) return;
        far = next;
        cy.batch(() => cy.edges().toggleClass('far', next));
      });
      return cy;
    };
    const pair: Graphs = { single: make(singleElement, prepared.single), shared: make(sharedElement, prepared.shared) };
    graphs.current = pair;
    selectionRef.current = undefined;
    setSelection(undefined);
    setTip(undefined);
    setReveal('idle');
    const fitted = { single: false, shared: false };
    let mirroring = false;
    const other = (view: View): View => view === 'single' ? 'shared' : 'single';

    const sizes = { single: { w: 0, h: 0 }, shared: { w: 0, h: 0 } };
    // The shared graph leads: it fits first and keeps its framing on resize; the single graph follows it while synchronized.
    const place = (view: View) => {
      const cy = pair[view];
      cy.resize();
      const w = cy.width();
      const h = cy.height();
      if (!w || !h) return;
      const previous = sizes[view];
      sizes[view] = { w, h };
      const partner = pair[other(view)];
      if (syncRef.current && fitted[other(view)] && (view === 'single' || !fitted.shared)) cy.viewport({ zoom: partner.zoom(), pan: { ...partner.pan() } });
      else if (!fitted[view]) fit(cy);
      else if (previous.w && (previous.w !== w || previous.h !== h)) {
        const zoom = cy.zoom();
        const pan = cy.pan();
        const centre = { x: (previous.w / 2 - pan.x) / zoom, y: (previous.h / 2 - pan.y) / zoom };
        const next = zoom * Math.min(w / previous.w, h / previous.h);
        cy.viewport({ zoom: next, pan: { x: w / 2 - centre.x * next, y: h / 2 - centre.y * next } });
      }
      fitted[view] = true;
    };
    place('shared');
    place('single');

    const observers = (['single', 'shared'] as const).map((view) => {
      const observer = new ResizeObserver(() => place(view));
      observer.observe(view === 'single' ? singleElement : sharedElement);
      return observer;
    });

    for (const view of ['single', 'shared'] as const) {
      const cy = pair[view];
      const partner = () => pair[other(view)];
      cy.on('viewport', () => {
        if (!syncRef.current || mirroring) return;
        const target = partner();
        mirroring = true;
        target.viewport({ zoom: cy.zoom(), pan: { ...cy.pan() } });
        mirroring = false;
      });
      cy.on('drag', 'node', (event: EventObject) => {
        if (!syncRef.current) return;
        const twin = partner().getElementById(event.target.id());
        if (twin.nonempty()) twin.position({ ...event.target.position() });
      });
      const dismiss = () => {
        cy.container()!.style.cursor = '';
        inspect(cy, undefined);
        partner().nodes('.counterpart').removeClass('counterpart');
        setTip(undefined);
      };
      cy.on('mouseover', 'node, edge', (event: EventObject) => {
        const id: string = event.target.id();
        const pointer = event.originalEvent as MouseEvent | undefined;
        inspect(cy, id);
        if (event.target.isNode()) {
          cy.container()!.style.cursor = 'pointer';
          if (syncRef.current) partner().getElementById(id).addClass('counterpart');
        }
        setTip({ anchor: { x: pointer?.clientX ?? 0, y: pointer?.clientY ?? 0 }, view, id });
      });
      cy.on('mouseout', 'node, edge', dismiss);
      cy.on('grab', dismiss);
      cy.on('tap', 'node, edge', (event: EventObject) => {
        const box = cy.container()!.getBoundingClientRect();
        const id: string = event.target.id();
        applySelection({ view, id });
        setTip({ anchor: tapPoint(box, event), view, id });
      });
      cy.on('tap', (event: EventObject) => { if (event.target === cy) { applySelection(undefined); setTip(undefined); } });
    }
    const pending = timers.current;
    return () => {
      pending.forEach((timer) => window.clearTimeout(timer));
      observers.forEach((observer) => observer.disconnect());
      for (const cy of [pair.single, pair.shared]) { cy.elements().stop(true, false); cy.stop(true, false); cy.destroy(); }
      graphs.current = null;
    };
  }, [applySelection, prepared, sharedHost, singleHost]);

  useEffect(() => {
    syncRef.current = sync;
    const pair = graphs.current;
    if (sync && pair?.shared.width() && pair.single.width()) pair.single.viewport({ zoom: pair.shared.zoom(), pan: { ...pair.shared.pan() } });
    applySelection(selectionRef.current);
  }, [applySelection, sync]);

  useEffect(() => {
    const pair = graphs.current;
    if (!pair) return;
    for (const cy of [pair.single, pair.shared]) {
      cy.batch(() => {
        cy.nodes().toggleClass('labels-on', labels);
        cy.edges().toggleClass('amount-on', amounts);
      });
    }
    pair.shared.batch(() => pair.shared.elements('edge.newly, node.new').toggleClass('emph', emphasis));
  }, [amounts, emphasis, labels, prepared]);

  useEffect(() => {
    const id = tip ? prepared.nodes[tip.view].get(tip.id)?.account_id : undefined;
    const external = tip ? prepared.nodes[tip.view].get(tip.id)?.visibility_status === 'external_counterparty' : true;
    if (!id || external) return;
    const timer = window.setTimeout(() => setDetailId(id), 160);
    return () => window.clearTimeout(timer);
  }, [prepared, tip]);

  useEffect(() => {
    if (!tip) return;
    const clear = () => setTip(undefined);
    window.addEventListener('scroll', clear, { passive: true });
    return () => window.removeEventListener('scroll', clear);
  }, [tip]);

  useEffect(() => {
    if (!fullscreen) return;
    const exit = () => { if (!document.fullscreenElement) setFullscreen(false); };
    const escape = (event: KeyboardEvent) => { if (event.key === 'Escape' && !document.fullscreenElement) setFullscreen(false); };
    document.addEventListener('fullscreenchange', exit);
    window.addEventListener('keydown', escape);
    return () => { document.removeEventListener('fullscreenchange', exit); window.removeEventListener('keydown', escape); };
  }, [fullscreen]);

  async function toggleFullscreen() {
    if (fullscreen) {
      if (document.fullscreenElement === workspace.current) await document.exitFullscreen();
      setFullscreen(false);
      return;
    }
    setFullscreen(true);
    try { await workspace.current?.requestFullscreen?.(); } catch { /* The CSS overlay works where browser fullscreen is unavailable. */ }
  }

  function startReveal() {
    const cy = graphs.current?.shared;
    if (!cy) return;
    settle(false);
    if (!motionAllowed()) { settle(true); setReveal('done'); return; }
    if (mobileView === 'single') onMobileView('shared');
    setReveal('playing');
    const centre = cy.nodes('.center');
    const added = cy.nodes('.new').sort((a, b) => a.data('hop') - b.data('hop') || a.data('angle') - b.data('angle'));
    const links = cy.edges('.newly').sort((a, b) => a.data('hop') - b.data('hop'));
    const recoloured = cy.nodes().filter((node) => !node.hasClass('new') && node.data('prevColor') !== node.data('color'));
    cy.batch(() => {
      added.style('opacity', 0);
      links.style('opacity', 0);
      recoloured.forEach((node) => { node.style('background-color', node.data('prevColor')); });
      centre.style('label', centre.data('prevLabel'));
    });
    const nodeStep = Math.min(24, 900 / Math.max(1, added.length));
    const linkStep = Math.min(9, 850 / Math.max(1, links.length));
    added.forEach((node, index) => { node.delay(260 + index * nodeStep).animate({ style: { opacity: 1 } }, { duration: 420, easing: 'ease-out-cubic' }); });
    links.forEach((edge, index) => { edge.delay(620 + index * linkStep).animate({ style: { opacity: 0.92 } }, { duration: 480, easing: 'ease-out-cubic' }); });
    recoloured.forEach((node) => { node.delay(1650).animate({ style: { 'background-color': node.data('color') } }, { duration: 650, easing: 'ease-out-cubic' }); });
    timers.current.push(window.setTimeout(() => centre.style('label', centre.data('label')), 1950));
    timers.current.push(window.setTimeout(() => cy.nodes('.newly-flagged').addClass('pulse'), 2300));
    timers.current.push(window.setTimeout(() => { settle(true); setReveal('done'); }, 2950));
  }

  function skipReveal() { settle(true); setReveal('done'); }
  function resetReveal() { settle(false); setReveal('idle'); }

  function zoom(view: View, factor: number) {
    const cy = graphs.current?.[view];
    if (!cy) return;
    const level = { level: cy.zoom() * factor, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } };
    if (motionAllowed()) cy.animate({ zoom: level }, { duration: 360, easing: 'ease-out-cubic', queue: false });
    else cy.zoom(level);
  }

  function focusNode(view: View, id: string) {
    const cy = graphs.current?.[view];
    const node = cy?.getElementById(id);
    if (!cy || !node?.length) return;
    const level = Math.max(cy.zoom(), 1.15);
    if (motionAllowed()) cy.animate({ center: { eles: node }, zoom: level }, { duration: 480, easing: 'ease-out-cubic', queue: false });
    else { cy.zoom(level); cy.center(node); }
  }

  function resetLayout() {
    const pair = graphs.current;
    if (!pair) return;
    for (const view of ['single', 'shared'] as const) {
      const cy = pair[view];
      cy.layout({ name: 'preset', positions: prepared.positions, fit: false, animate: motionAllowed(), animationDuration: 540, animationEasing: 'ease-out-cubic',
        stop: () => { if (!cy.destroyed() && (view === 'shared' || !syncRef.current)) fit(cy); } }).run();
    }
  }

  function findAccount(id: string) {
    const view: View = prepared.nodes.shared.has(id) ? 'shared' : 'single';
    applySelection({ view, id });
    focusNode(view, id);
    if (!syncRef.current && prepared.nodes.single.has(id)) focusNode('single', id);
  }

  const centre = network.center_id;
  const tipNode = tip ? prepared.nodes[tip.view].get(tip.id) : undefined;
  const tipEdge = tip ? prepared.edges[tip.view].get(tip.id) : undefined;
  const tipDetail = tipNode?.account_id && tipNode.account_id === detail.data?.account_id ? detail.data : undefined;
  const selectedNode = selection ? prepared.nodes[selection.view].get(selection.id) ?? prepared.nodes.shared.get(selection.id) : undefined;
  const selectedEdge = selection ? prepared.edges[selection.view].get(selection.id) : undefined;
  const accounts = useMemo(() => [...prepared.nodes.shared.values()].filter((node) => !node.is_center)
    .sort((a, b) => a.hop - b.hop || (b.risk_score ?? -1) - (a.risk_score ?? -1)), [prepared]);
  const name = (view: View, id: string) => {
    const node = prepared.nodes[view].get(id) ?? prepared.nodes.shared.get(id);
    if (view === 'single' && node?.visibility_status === 'external_counterparty') return `External counterparty · ${banks.get(node.bank_id) ?? node.bank_id}`;
    return node?.account_id ?? shortAccount(id);
  };
  const differences = network.differences;

  return <section ref={workspace} className={`panel comparison-workspace${fullscreen ? ' comparison-fullscreen' : ''}`} aria-label={`Network comparison for ${network.account_id}`}>
    <div className="comparison-graph-toolbar">
      {caption && <p className="comparison-caption">{caption}</p>}
      <Segmented<string> label="Network depth" value={String(depth)} onChange={(value) => onDepth(Number(value) as ComparisonDepth)}
        options={[{ value: '1', label: '1 hop' }, { value: '2', label: '2 hops' }, { value: '3', label: '3 hops' }]} />
      <div className="filter-toggles">
        <label className="sync-toggle"><input type="checkbox" role="switch" checked={sync} onChange={(event) => setSync(event.target.checked)} /> Synchronize graphs</label>
        <label><input type="checkbox" checked={labels} onChange={(event) => setLabels(event.target.checked)} /> Labels</label>
        <label><input type="checkbox" checked={amounts} onChange={(event) => setAmounts(event.target.checked)} /> Amounts</label>
        <label><input type="checkbox" checked={emphasis} onChange={(event) => setEmphasis(event.target.checked)} /> Highlight additional connections</label>
      </div>
      <button type="button" className="icon-button" aria-label={fullscreen ? 'Exit fullscreen' : 'Fullscreen comparison'} title={fullscreen ? 'Exit fullscreen' : 'Fullscreen comparison'} onClick={() => void toggleFullscreen()}>
        {fullscreen ? <Minimize2 size={16} /> : <Maximize2 size={16} />}
      </button>
    </div>
    <div className="comparison-mobile-switch">
      <Segmented<View> label="Visible graph" value={mobileView} onChange={onMobileView}
        options={[{ value: 'single', label: 'Single-Bank' }, { value: 'shared', label: 'Shared View' }]} />
    </div>
    <div className="comparison-graphs" data-mobile-view={mobileView}>
      {(['single', 'shared'] as const).map((view) => {
        const graph = view === 'single' ? network.single_bank_graph : network.shared_graph;
        const hub = prepared.nodes[view].get(centre);
        const title = view === 'single' ? 'Single-Bank View' : 'Shared View';
        const tone = nodeTone(hub?.risk_score, context.threshold, hub?.risk_level);
        return <article key={view} className={`comparison-graph-panel graph-${view}`} aria-labelledby={`graph-${view}-title`}>
          <header className="comparison-graph-head">
            <h3 id={`graph-${view}-title`}>{title}</h3>
            <p>{view === 'single' ? `${banks.get(network.bank_id) ?? network.bank_id} visibility` : 'All participating banks'}</p>
          </header>
          <div className="comparison-plot">
            <div className="cytoscape-host" ref={view === 'single' ? singleHost : sharedHost} aria-hidden="true" />
            <div className="graph-tools" role="group" aria-label={`${title} controls`}>
              <button type="button" className="icon-button" aria-label="Zoom in" title="Zoom in" onClick={() => zoom(view, 1.22)}><Plus size={15} /></button>
              <button type="button" className="icon-button" aria-label="Zoom out" title="Zoom out" onClick={() => zoom(view, 1 / 1.22)}><Minus size={15} /></button>
              <button type="button" className="icon-button" aria-label="Fit to screen" title="Fit to screen" onClick={() => { const cy = graphs.current?.[view]; if (cy) fit(cy, true); }}><Maximize size={14} /></button>
              <button type="button" className="icon-button" aria-label="Focus selected account" title="Focus selected account" onClick={() => focusNode(view, selection?.id ?? centre)}><Focus size={15} /></button>
              <button type="button" className="icon-button" aria-label="Reset layout" title="Reset layout" onClick={resetLayout}><RotateCcw size={14} /></button>
            </div>
            {view === 'shared' && reveal === 'playing' && <span className="reveal-badge" role="status">Revealing stored shared-view results…</span>}
          </div>
          <footer className="comparison-graph-foot">
            <div className={`graph-score risk-tone-${tone}`}>
              <span>Risk Score:</span><strong><i aria-hidden="true" />{scoreText(hub?.risk_score)}</strong>
              <span className={`flag-chip${hub?.flagged ? ' is-flagged' : ''}`}>{hub?.flagged ? 'Flagged' : 'Not flagged'}</span>
            </div>
            <p><span className="mono">{network.account_id}</span> · {number.format(graph.nodes.length)} accounts · {number.format(graph.edges.length)} connections · {number.format(prepared.banks[view])} banks</p>
          </footer>
        </article>;
      })}
    </div>
    <div className="reveal-bar" role="group" aria-label="Reveal animation">
      {reveal === 'playing' ? <button type="button" className="button button-outline reveal-main" onClick={skipReveal}><SkipForward size={15} /> Skip animation</button>
        : <button type="button" className="button button-primary reveal-main" onClick={startReveal}><Play size={15} /> {reveal === 'done' ? 'Replay Cross-Bank Reveal' : 'Reveal Cross-Bank Connections'}</button>}
      {reveal !== 'idle' && <button type="button" className="button button-quiet" onClick={resetReveal}><RotateCcw size={14} /> Reset</button>}
    </div>
    {reveal === 'done' && <div className="reveal-summary" role="status">
      <GitCompareArrows size={16} aria-hidden="true" />
      <p><strong>Showing {number.format(differences.additional_connections_shown)} more accounts and {number.format(differences.new_edge_ids.length)} more connections.</strong>{' '}
        Full {network.depth}-hop totals added in Shared View: {number.format(differences.additional_connections)} accounts and {number.format(differences.additional_edges)} connections.
        {' '}{prepared.newlyFlagged ? `${prepared.newlyFlagged} visible ${prepared.newlyFlagged === 1 ? 'account is' : 'accounts are'} newly flagged in Shared View (red ring).` : 'No visible accounts are newly flagged in Shared View.'}
        {' '}Replay uses stored results. New links alone cannot establish fraud.</p>
    </div>}
    <div className="comparison-selection-row">
      <Select className="network-account-select" aria-label="Select an account in the network" value={selection?.id && prepared.nodes.shared.has(selection.id) ? selection.id : ''} onChange={(event) => { if (event.target.value) findAccount(event.target.value); }}>
          <option value="">Find an account in the network</option>
          {accounts.map((node) => <option key={node.id} value={node.id}>{node.account_id ?? shortAccount(node.id)} · {banks.get(node.bank_id) ?? node.bank_id} · {node.node_status === 'new' ? 'new in shared view' : `hop ${node.hop}`}</option>)}
        </Select>
      {selectedNode && <div className="comparison-selection" aria-live="polite">
        <div><strong className="mono">{name(selection!.view, selectedNode.id)}</strong>
          <span>{banks.get(selectedNode.bank_id) ?? selectedNode.bank_id} · {selectedNode.visibility_status === 'external_counterparty' && selection!.view === 'single' ? 'Not scored by this bank'
            : `Risk ${scoreText(selectedNode.risk_score)}/100${selectedNode.comparison_status ? ` · ${STATUS_LABELS[selectedNode.comparison_status]}` : ''}`}</span></div>
        {selectedNode.account_id && !selectedNode.is_center && <button type="button" className="button button-outline" onClick={() => onCompare(selectedNode.account_id!)}><GitCompareArrows size={14} /> Compare this account</button>}
        {selectedNode.account_id && <button type="button" className="button button-quiet" onClick={() => onInvestigate(selectedNode.account_id!)}>Investigate <ArrowUpRight size={14} /></button>}
        <button type="button" className="icon-button" aria-label="Clear selection" onClick={() => { applySelection(undefined); setTip(undefined); }}><X size={15} /></button>
      </div>}
      {!selectedNode && selectedEdge && <div className="comparison-selection" aria-live="polite">
        <div><strong>{name(selection!.view, selectedEdge.source)} → {name(selection!.view, selectedEdge.target)}</strong>
          <span>{formatRupees(selectedEdge.total_amount)} · {number.format(selectedEdge.transaction_count)} transactions · {selectedEdge.cross_bank ? 'Cross-bank' : 'Same bank'}</span></div>
        <button type="button" className="icon-button" aria-label="Clear selection" onClick={() => { applySelection(undefined); setTip(undefined); }}><X size={15} /></button>
      </div>}
    </div>
    <div className="analysis-legend comparison-legend" aria-label="Network legend">
      <span className="risk-tone-normal"><i />Normal</span><span className="risk-tone-watch"><i />Low or elevated</span>
      <span className="risk-tone-high"><i />High</span><span className="risk-tone-critical"><i />Critical</span><span className="risk-tone-unscored"><i />External or unscored</span>
      <span className="legend-shape"><b className="shape-circle" />Individual</span><span className="legend-shape"><b className="shape-rounded" />Merchant</span>
      <span className="legend-shape"><b className="shape-hexagon" />Payroll</span><span className="legend-shape"><b className="shape-diamond" />Remittance</span>
      <span className="legend-line line-same"><i />Same-bank transfer</span><span className="legend-line line-cross"><i />Cross-bank transfer</span>
      <span className="legend-line line-new"><i />Newly visible in shared view</span>
    </div>
    {tip && tipNode && <FloatingTooltip anchor={tip.anchor} className="comparison-tooltip">
      {tip.view === 'single' && tipNode.visibility_status === 'external_counterparty' ? <>
        <strong>External counterparty</strong><span>{banks.get(tipNode.bank_id) ?? tipNode.bank_id}</span>
        <dl><dt>Pseudonym</dt><dd className="mono">{shortAccount(tipNode.id)}</dd><dt>Connections drawn</dt><dd>{count(prepared.degree.single.get(tipNode.id))}</dd>
          <dt>Risk score</dt><dd>Not available to this bank</dd></dl>
      </> : <>
        <strong className="mono">{tipNode.account_id ?? shortAccount(tipNode.id)}</strong>
        <span>{banks.get(tipNode.bank_id) ?? tipNode.bank_id}{tipNode.node_status === 'new' ? ' · Newly visible in the shared view' : ''}</span>
        <dl>
          <dt>Account type</dt><dd>{accountTypeLabel(tipNode.account_type)}</dd>
          <dt>Risk score</dt><dd>{scoreText(tipNode.risk_score)}/100</dd>
          <dt>Risk category</dt><dd>{levelLabel(tipNode.risk_level)}</dd>
          <dt>Behavioural score</dt><dd>{tipDetail ? scoreText(tipDetail[tip.view === 'single' ? 'single_bank' : 'shared'].behaviour_score) : '…'}</dd>
          <dt>Graph score</dt><dd>{tipDetail ? scoreText(tipDetail[tip.view === 'single' ? 'single_bank' : 'shared'].graph_score) : '…'}</dd>
          <dt>Connections drawn</dt><dd>{count(prepared.degree[tip.view].get(tipNode.id))}</dd>
          <dt>Primary reason</dt><dd>{tipDetail ? titleForReason(tipDetail[tip.view === 'single' ? 'single_bank' : 'shared'].primary_reason) : '…'}</dd>
          {tip.view === 'shared' && <><dt>Single-bank score</dt><dd>{scoreText(tipNode.single_bank_risk_score)}/100</dd>
            <dt>Score change</dt><dd>{points(tipNode.risk_delta)}</dd>
            <dt>Comparison</dt><dd>{tipNode.comparison_status ? STATUS_LABELS[tipNode.comparison_status] : '—'}</dd></>}
        </dl>
      </>}
    </FloatingTooltip>}
    {tip && tipEdge && <FloatingTooltip anchor={tip.anchor} className="comparison-tooltip">
      <strong>{tipEdge.cross_bank ? 'Cross-bank transfers' : 'Same-bank transfers'}</strong>
      <dl>
        <dt>Sender</dt><dd className="mono">{name(tip.view, tipEdge.source)}</dd>
        <dt>Receiver</dt><dd className="mono">{name(tip.view, tipEdge.target)}</dd>
        <dt>Sender bank</dt><dd>{banks.get(prepared.nodes[tip.view].get(tipEdge.source)?.bank_id ?? '') ?? '—'}</dd>
        <dt>Receiver bank</dt><dd>{banks.get(prepared.nodes[tip.view].get(tipEdge.target)?.bank_id ?? '') ?? '—'}</dd>
        <dt>Total amount</dt><dd>{formatRupees(tipEdge.total_amount)}</dd>
        <dt>Transactions</dt><dd>{number.format(tipEdge.transaction_count)}</dd>
        <dt>First</dt><dd>{formatSimulationTime(tipEdge.first_timestamp)}</dd>
        <dt>Last</dt><dd>{formatSimulationTime(tipEdge.last_timestamp)}</dd>
        <dt>Cross-bank</dt><dd>{tipEdge.cross_bank ? 'Yes' : 'No'}</dd>
        {tip.view === 'shared' && <><dt>Newly visible</dt><dd>{tipEdge.newly_visible ? 'Yes' : 'No'}{tipEdge.visibility ? ` · ${VISIBILITY_LABELS[tipEdge.visibility]}` : ''}</dd></>}
      </dl>
    </FloatingTooltip>}
  </section>;
}
