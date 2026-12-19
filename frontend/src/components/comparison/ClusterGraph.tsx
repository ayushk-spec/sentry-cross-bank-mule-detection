import cytoscape, { type Core, type ElementDefinition, type EventObject, type StylesheetJson } from 'cytoscape';
import { Maximize, Minus, Plus } from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import type { ClusterDetail, ClusterEdge, ClusterMember } from '../../types/comparison';
import { nodeTone, points, RISK_COLORS, STATUS_LABELS } from '../../utils/comparison';
import { scoreText } from '../../utils/detection';
import { formatRupees, number } from '../../utils/format';
import { FloatingTooltip, type Anchor } from '../ui/Tooltip';
import { SUPERSAMPLE, tapPoint } from './comparisonLayout';

const GOLDEN = Math.PI * (3 - Math.sqrt(5));
const smooth = () => !window.matchMedia('(prefers-reduced-motion: reduce)').matches;

const STYLE: StylesheetJson = [
  { selector: 'node', style: { width: 15, height: 15, 'background-color': 'data(color)', 'border-width': 1.2, 'border-color': '#070707', 'overlay-opacity': 0 } },
  { selector: 'node.suspicious', style: { width: 19, height: 19 } },
  { selector: 'node.newly', style: { 'border-color': '#eff9f0', 'border-width': 2.4 } },
  { selector: ':parent', style: { shape: 'roundrectangle', 'background-color': '#eff9f0', 'background-opacity': 0.05, 'border-width': 1, 'border-style': 'dashed',
    'border-color': '#4a4a4a', label: 'data(label)', 'font-size': 10, color: '#a4a4a4', 'text-valign': 'top', 'text-margin-y': -3, padding: '9px',
    'font-family': 'IBM Plex Mono, monospace', 'min-zoomed-font-size': 5 } },
  { selector: 'edge', style: { width: 'data(width)', 'curve-style': 'unbundled-bezier', 'control-point-distances': 'data(curve)', 'control-point-weights': 0.5,
    'line-color': '#4d4d4d', 'target-arrow-color': '#4d4d4d', 'target-arrow-shape': 'triangle', 'arrow-scale': 0.55, 'line-cap': 'round', opacity: 0.6, 'overlay-opacity': 0 } },
  { selector: 'edge.bridge', style: { 'line-color': '#eff9f0', 'target-arrow-color': '#eff9f0', opacity: 0.78, 'z-index': 3 } },
  { selector: '.dim', style: { opacity: 0.1 } },
  { selector: 'edge.inspect', style: { opacity: 1, 'line-color': '#ffffff', 'target-arrow-color': '#ffffff' } },
];

/** Members grouped by the single-bank community each bank saw; transfers between groups show what only the shared view links. */
function build(detail: ClusterDetail, threshold: number) {
  const groups = new Map<string, ClusterMember[]>();
  for (const member of detail.nodes) {
    const key = member.single_bank_group ?? `${member.bank_id}/unassigned`;
    groups.set(key, [...groups.get(key) ?? [], member]);
  }
  const ordered = [...groups.entries()].sort(([a, left], [b, right]) => right.length - left.length || a.localeCompare(b));
  // Pack local groups on a golden-angle spiral, largest first, so boxes stay compact and transfers between them stay short.
  const radii = ordered.map(([, members]) => 13 * Math.sqrt(members.length) + 16);
  const step = Math.max(...radii) * 1.15 + 14;
  const positions = new Map<string, { x: number; y: number }>();
  const elements: ElementDefinition[] = [];
  ordered.forEach(([group, members], groupIndex) => {
    const distance = step * Math.sqrt(groupIndex);
    const cx = Math.cos(groupIndex * GOLDEN) * distance;
    const cy = Math.sin(groupIndex * GOLDEN) * distance;
    elements.push({ data: { id: `group:${group}`, label: group.endsWith('/unassigned') ? `${group.split('/')[0]} · no local group` : group } });
    members.sort((a, b) => (b.shared_risk_score ?? 0) - (a.shared_risk_score ?? 0)).forEach((member, index) => {
      const r = 13 * Math.sqrt(index);
      const position = { x: cx + Math.cos(index * GOLDEN) * r, y: cy + Math.sin(index * GOLDEN) * r };
      positions.set(member.id, position);
      elements.push({ data: { id: member.id, parent: `group:${group}`, color: RISK_COLORS[nodeTone(member.shared_risk_score, threshold, member.shared_risk_level)] },
        position, classes: [member.suspicious_member ? 'suspicious' : '', member.comparison_status === 'NEWLY_FLAGGED' ? 'newly' : ''].join(' ') });
    });
  });
  const max = Math.max(1, ...detail.edges.map((edge) => edge.total_amount));
  for (const edge of detail.edges) {
    const source = positions.get(edge.source);
    const target = positions.get(edge.target);
    if (!source || !target) continue;
    const length = Math.hypot(target.x - source.x, target.y - source.y);
    elements.push({ data: { id: edge.id, source: edge.source, target: edge.target, width: 0.7 + Math.sqrt(edge.total_amount / max) * 2.2,
      curve: Math.max(8, Math.min(60, length * 0.16)) }, classes: edge.connects_separate_groups ? 'bridge' : '' });
  }
  return elements;
}

export default function ClusterGraph({ detail, threshold, banks }: { detail: ClusterDetail; threshold: number; banks: Map<string, string> }) {
  const host = useRef<HTMLDivElement>(null);
  const graph = useRef<Core>(null);
  const [tip, setTip] = useState<{ anchor: Anchor; id: string }>();
  const elements = useMemo(() => build(detail, threshold), [detail, threshold]);
  const members = useMemo(() => new Map(detail.nodes.map((node) => [node.id, node])), [detail]);
  const edges = useMemo(() => new Map<string, ClusterEdge>(detail.edges.map((edge) => [edge.id, edge])), [detail]);

  useEffect(() => {
    const container = host.current;
    if (!container) return;
    const cy = cytoscape({ container, elements, style: STYLE, layout: { name: 'preset', fit: false }, minZoom: 0.1, maxZoom: 3,
      boxSelectionEnabled: false, autounselectify: true, autoungrabify: false, pixelRatio: SUPERSAMPLE });
    graph.current = cy;
    const fit = () => { cy.resize(); if (cy.width()) cy.fit(cy.elements(), 24); };
    fit();
    const observer = new ResizeObserver(fit);
    observer.observe(container);
    cy.on('mouseover', 'node:childless, edge', (event: EventObject) => {
      const target = event.target;
      const pointer = event.originalEvent as MouseEvent | undefined;
      const related = target.group() === 'nodes' ? target.closedNeighborhood() : target.connectedNodes().union(target);
      cy.batch(() => { cy.elements().not(':parent').difference(related).addClass('dim'); related.edges().addClass('inspect'); });
      setTip({ anchor: { x: pointer?.clientX ?? 0, y: pointer?.clientY ?? 0 }, id: target.id() });
    });
    cy.on('mouseout', 'node, edge', () => { cy.elements().removeClass('dim inspect'); setTip(undefined); });
    cy.on('tap', 'node:childless, edge', (event: EventObject) => {
      const box = container.getBoundingClientRect();
      setTip({ anchor: tapPoint(box, event), id: event.target.id() });
    });
    return () => { observer.disconnect(); cy.destroy(); graph.current = null; };
  }, [elements]);

  useEffect(() => {
    if (!tip) return;
    const clear = () => setTip(undefined);
    window.addEventListener('scroll', clear, { passive: true });
    return () => window.removeEventListener('scroll', clear);
  }, [tip]);

  const zoom = (factor: number) => {
    const cy = graph.current;
    if (!cy) return;
    const level = { level: cy.zoom() * factor, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } };
    if (smooth()) cy.animate({ zoom: level }, { duration: 360, easing: 'ease-out-cubic', queue: false });
    else cy.zoom(level);
  };
  const member = tip ? members.get(tip.id) : undefined;
  const edge = tip ? edges.get(tip.id) : undefined;

  return <div className="cluster-plot">
    <div className="cytoscape-host" ref={host} aria-hidden="true" />
    <div className="graph-tools" role="group" aria-label="Cluster graph controls">
      <button type="button" className="icon-button" aria-label="Zoom in" onClick={() => zoom(1.22)}><Plus size={15} /></button>
      <button type="button" className="icon-button" aria-label="Zoom out" onClick={() => zoom(1 / 1.22)}><Minus size={15} /></button>
      <button type="button" className="icon-button" aria-label="Fit to screen" onClick={() => { const cy = graph.current; if (!cy) return; if (smooth()) cy.animate({ fit: { eles: cy.elements(), padding: 24 } }, { duration: 440, easing: 'ease-out-cubic' }); else cy.fit(cy.elements(), 24); }}><Maximize size={14} /></button>
    </div>
    {member && tip && <FloatingTooltip anchor={tip.anchor} className="comparison-tooltip">
      <strong className="mono">{member.account_id}</strong><span>{banks.get(member.bank_id) ?? member.bank_id} · local group {member.single_bank_group ?? 'none'}</span>
      <dl><dt>Single-bank score</dt><dd>{scoreText(member.single_bank_risk_score)}/100</dd><dt>Shared score</dt><dd>{scoreText(member.shared_risk_score)}/100</dd>
        <dt>Change</dt><dd>{points(member.risk_delta)}</dd><dt>Comparison</dt><dd>{STATUS_LABELS[member.comparison_status]}</dd>
        <dt>High-scoring member</dt><dd>{member.suspicious_member ? 'Yes (score ≥ 50)' : 'No'}</dd></dl>
    </FloatingTooltip>}
    {edge && tip && <FloatingTooltip anchor={tip.anchor} className="comparison-tooltip">
      <strong>{edge.connects_separate_groups ? 'Links separate single-bank groups' : 'Transfer inside one group'}</strong>
      <dl><dt>Sender</dt><dd className="mono">{members.get(edge.source)?.account_id ?? edge.source}</dd><dt>Receiver</dt><dd className="mono">{members.get(edge.target)?.account_id ?? edge.target}</dd>
        <dt>Total amount</dt><dd>{formatRupees(edge.total_amount)}</dd><dt>Transactions</dt><dd>{number.format(edge.transaction_count)}</dd>
        <dt>Cross-bank</dt><dd>{edge.cross_bank ? 'Yes' : 'No'}</dd></dl>
    </FloatingTooltip>}
  </div>;
}
