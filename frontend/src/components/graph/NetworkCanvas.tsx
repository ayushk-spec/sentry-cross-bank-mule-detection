import cytoscape, { type Core, type ElementDefinition } from 'cytoscape';
import { Focus, Maximize, Minus, Plus, RotateCcw } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import type { Account, Edge, Neighbourhood } from '../../types/fin06';
import { formatRupees, formatSimulationTime, number, RISK_LABELS, shortAccount } from '../../utils/format';
import { Select } from '../ui/Controls';
import { FloatingTooltip, type Anchor } from '../ui/Tooltip';

type GraphTip = { anchor: Anchor; node?: Account; edge?: Edge };

function positions(data: Neighbourhood) {
  const layout = [{ x: 250, y: 137 }, { x: 129, y: 49 }, { x: 292, y: 42 }, { x: 95, y: 161 },
    { x: 387, y: 83 }, { x: 151, y: 223 }, { x: 355, y: 184 }, { x: 64, y: 98 },
    { x: 425, y: 156 }, { x: 255, y: 230 }, { x: 490, y: 205 }, { x: 459, y: 37 }];
  const ordered = [data.centre, ...data.nodes.filter((node) => node.id !== data.centre.id)];
  return new Map(ordered.map((node, index) => [node.id, layout[index]]));
}

export default function NetworkCanvas({ data, onSelect }: { data: Neighbourhood; onSelect: (account: Account) => void }) {
  const container = useRef<HTMLDivElement>(null);
  const graph = useRef<Core>(null);
  const [tip, setTip] = useState<GraphTip>();
  const select = useRef(onSelect);

  useEffect(() => { select.current = onSelect; }, [onSelect]);

  useEffect(() => {
    const element = container.current;
    if (!element) return;
    const styles = getComputedStyle(element);
    const theme = (name: string) => styles.getPropertyValue(`--${name}`).trim();
    const layout = positions(data);
    const nodes = new Map(data.nodes.map((node) => [node.id, node]));
    const edges = new Map(data.edges.map((edge) => [edge.id, edge]));
    const highest = Math.max(1, ...data.edges.map((edge) => edge.amountPaise));
    const elements: ElementDefinition[] = [
      ...data.nodes.map((node) => ({
        data: { id: node.id, label: node.id === data.centre.id || node.riskLevel === 'critical' ? shortAccount(node.id) : '',
          colour: node.riskLevel ? theme(`risk-${node.riskLevel}`) : theme('graph-node') },
        position: layout.get(node.id),
        classes: [node.id === data.centre.id ? 'centre' : '', node.type === 'merchant' ? 'merchant' : ''].filter(Boolean).join(' '),
      })),
      ...data.edges.map((edge) => ({
        data: { id: edge.id, source: edge.source, target: edge.target,
          weight: 0.72 + 2 * Math.sqrt(edge.amountPaise / highest),
          colour: theme(edge.crossBank ? 'graph-cross' : 'graph-edge') },
      })),
    ];

    const cy = cytoscape({
      container: element, elements, layout: { name: 'preset', padding: 39 },
      boxSelectionEnabled: false, autoungrabify: true, minZoom: 0.25, maxZoom: 3,
      style: [
        { selector: 'node', style: {
          width: 17, height: 17, shape: 'ellipse', 'background-color': 'data(colour)',
          'border-color': theme('surface'), 'border-width': 2, label: 'data(label)', color: theme('text-primary'),
          'font-family': 'IBM Plex Mono, monospace', 'font-size': 9, 'text-valign': 'bottom', 'text-halign': 'center',
          'text-margin-y': 6, 'text-background-color': theme('surface'), 'text-background-opacity': 0.9, 'text-background-padding': '2px',
          'overlay-opacity': 0,
        } },
        { selector: 'node.merchant', style: { shape: 'round-rectangle' } },
        { selector: 'node.centre', style: {
          width: 26, height: 26, 'border-width': 2.5, 'border-color': theme('text-primary'), 'font-weight': 600,
          'underlay-color': theme('graph-selection'), 'underlay-opacity': 1, 'underlay-padding': 5, 'underlay-shape': 'ellipse',
        } },
        { selector: 'edge', style: {
          width: 'data(weight)', 'curve-style': 'bezier', 'line-color': 'data(colour)', 'target-arrow-color': 'data(colour)',
          'target-arrow-shape': 'triangle', 'arrow-scale': 0.72, opacity: 0.74, 'overlay-opacity': 0,
        } },
        { selector: '.graph-dim', style: { opacity: 0.2 } },
        { selector: 'edge.graph-focus', style: { opacity: 1 } },
        { selector: 'node.graph-focus', style: { 'border-color': theme('text-primary') } },
      ],
    });
    graph.current = cy;

    const fit = () => { cy.resize(); cy.fit(cy.elements(), 39); };
    const resize = new ResizeObserver(fit);
    resize.observe(element);
    const point = (event: MouseEvent): Anchor => ({ x: event.clientX, y: event.clientY });
    cy.on('mouseover', 'node', (event) => {
      const node = nodes.get(event.target.id());
      const neighbours = event.target.closedNeighborhood();
      cy.elements().difference(neighbours).addClass('graph-dim');
      neighbours.addClass('graph-focus');
      element.style.cursor = 'pointer';
      if (node && event.originalEvent) setTip({ anchor: point(event.originalEvent), node });
    });
    cy.on('mouseover', 'edge', (event) => {
      const edge = edges.get(event.target.id());
      if (edge && event.originalEvent) setTip({ anchor: point(event.originalEvent), edge });
    });
    cy.on('mouseout', 'node, edge', () => {
      cy.elements().removeClass('graph-dim graph-focus');
      setTip(undefined);
      element.style.cursor = '';
    });
    cy.on('pan zoom', () => setTip(undefined));
    cy.on('tap', 'node', (event) => {
      const node = nodes.get(event.target.id());
      if (node) select.current(node);
    });
    cy.on('tap', 'edge', (event) => {
      const edge = edges.get(event.target.id());
      if (!edge) return;
      const bounds = element.getBoundingClientRect();
      setTip({ edge, anchor: { x: bounds.left + event.renderedPosition.x, y: bounds.top + event.renderedPosition.y } });
    });
    cy.on('tap', (event) => { if (event.target === cy) setTip(undefined); });

    fit();
    return () => { resize.disconnect(); cy.destroy(); graph.current = null; };
  }, [data]);

  function zoom(direction: number) {
    const cy = graph.current;
    if (!cy) return;
    cy.zoom({ level: cy.zoom() * direction, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } });
  }

  function focus() {
    const cy = graph.current;
    if (!cy) return;
    const selected = cy.getElementById(data.centre.id);
    const options = { center: { eles: selected }, zoom: Math.max(cy.zoom(), 1.1) };
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) { cy.zoom(options.zoom); cy.center(selected); }
    else cy.animate(options, { duration: 200 });
  }

  return <>
    <div className="cytoscape-host" ref={container} aria-hidden="true" />
    <div className="graph-tools" role="group" aria-label="Graph controls">
      <button type="button" className="icon-button" aria-label="Zoom in" title="Zoom in" onClick={() => zoom(1.2)}><Plus size={16} /></button>
      <button type="button" className="icon-button" aria-label="Zoom out" title="Zoom out" onClick={() => zoom(1 / 1.2)}><Minus size={16} /></button>
      <button type="button" className="icon-button" aria-label="Fit graph" title="Fit graph" onClick={() => graph.current?.fit(undefined, 39)}><Maximize size={14} /></button>
      <button type="button" className="icon-button" aria-label="Focus selected account" title="Focus selected account" onClick={focus}><Focus size={16} /></button>
      <button type="button" className="icon-button" aria-label="Reset graph layout" title="Reset graph layout" onClick={() => {
        const cy = graph.current;
        if (!cy) return;
        cy.layout({ name: 'preset', positions: Object.fromEntries(positions(data)), padding: 39 }).run();
      }}><RotateCcw size={14} /></button>
    </div>
    <div className="graph-navigation"><Select aria-label="Select a network neighbour" value="" onChange={(event) => {
      const node = data.nodes.find(({ id }) => id === event.target.value);
      if (node) onSelect(node);
    }}><option value="">Network accounts</option>{data.nodes.map((node) => <option key={node.id} value={node.id}>{node.id} · {node.bank}</option>)}</Select></div>
    {tip?.node && <FloatingTooltip anchor={tip.anchor}><strong className="mono">{tip.node.id}</strong><span>{tip.node.bank}</span><dl>
      <dt>Account type</dt><dd>{tip.node.type ?? '—'}</dd><dt>Risk</dt><dd>{tip.node.riskLevel ? `${tip.node.risk} · ${RISK_LABELS[tip.node.riskLevel]}` : 'Unscored'}</dd>
    </dl></FloatingTooltip>}
    {tip?.edge && <FloatingTooltip anchor={tip.anchor}><strong>{tip.edge.crossBank ? 'Cross-bank transfer' : 'Transfer'}</strong>
      <span className="mono">{shortAccount(tip.edge.source)} → {shortAccount(tip.edge.target)}</span><dl>
        <dt>Visible total</dt><dd className="mono">{formatRupees(tip.edge.amountPaise)}</dd><dt>Transactions</dt><dd>{number.format(tip.edge.transfers.length)}</dd>
        <dt>Latest ID</dt><dd className="mono">{tip.edge.transfers[0]?.id ?? '—'}</dd><dt>Channel</dt><dd>{tip.edge.transfers[0]?.channel ?? '—'}</dd>
        <dt>Time</dt><dd>{tip.edge.transfers[0] ? formatSimulationTime(tip.edge.transfers[0].date) : '—'}</dd>
      </dl>
    </FloatingTooltip>}
  </>;
}
