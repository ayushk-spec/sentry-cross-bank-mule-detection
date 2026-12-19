import type { EventObject } from 'cytoscape';
import type { ComparisonEdge, ComparisonNetwork, ComparisonNode } from '../../types/comparison';

export type Point = { x: number; y: number };

const TAU = Math.PI * 2;
const MIN_GAP = 34;

/** Small deterministic offset from an ID, so the rings look organic but never change between renders. */
function hash(id: string) {
  let value = 2166136261;
  for (let index = 0; index < id.length; index += 1) value = Math.imul(value ^ id.charCodeAt(index), 16777619);
  return ((value >>> 0) % 1000) / 1000;
}

function circularMean(angles: number[]) {
  const x = angles.reduce((sum, angle) => sum + Math.cos(angle), 0);
  const y = angles.reduce((sum, angle) => sum + Math.sin(angle), 0);
  return Math.atan2(y, x);
}

const wrap = (angle: number) => ((angle % TAU) + TAU) % TAU;

/**
 * One radial layout for the union of both graphs, computed once per network response.
 * The single-bank graph reuses these positions, so every common account sits at the same place
 * in both panels and the shared view only adds accounts around them.
 */
export function comparisonLayout(network: ComparisonNetwork): Record<string, Point> {
  const nodes = new Map<string, ComparisonNode>();
  for (const node of network.single_bank_graph.nodes) nodes.set(node.id, node);
  for (const node of network.shared_graph.nodes) nodes.set(node.id, node);
  const edges: ComparisonEdge[] = [...network.shared_graph.edges, ...network.single_bank_graph.edges];
  const centre = network.center_id;
  const neighbours = new Map<string, Map<string, number>>();
  const link = (from: string, to: string, amount: number) => {
    const map = neighbours.get(from) ?? new Map<string, number>();
    map.set(to, (map.get(to) ?? 0) + amount);
    neighbours.set(from, map);
  };
  for (const edge of edges) { link(edge.source, edge.target, edge.total_amount); link(edge.target, edge.source, edge.total_amount); }

  const byHop = new Map<number, ComparisonNode[]>();
  for (const node of nodes.values()) {
    if (node.id === centre) continue;
    const hop = Math.max(1, node.hop);
    byHop.set(hop, [...byHop.get(hop) ?? [], node]);
  }

  const positions: Record<string, Point> = { [centre]: { x: 0, y: 0 } };
  const angles = new Map<string, number>([[centre, 0]]);
  let radius = 0;
  for (const hop of [...byHop.keys()].sort((a, b) => a - b)) {
    const ring = byHop.get(hop)!;
    const target = new Map<string, number>();
    for (const node of ring) {
      const parents = [...neighbours.get(node.id)?.keys() ?? []].filter((id) => angles.has(id) && id !== centre);
      target.set(node.id, parents.length ? wrap(circularMean(parents.map((id) => angles.get(id)!))) : NaN);
    }
    // First ring: group counterparties by bank so cross-bank structure reads clockwise; later rings follow their parents.
    const ordered = [...ring].sort((a, b) => {
      if (hop === 1) return a.bank_id.localeCompare(b.bank_id) || (neighbours.get(centre)?.get(b.id) ?? 0) - (neighbours.get(centre)?.get(a.id) ?? 0) || a.id.localeCompare(b.id);
      const ta = target.get(a.id)!;
      const tb = target.get(b.id)!;
      return (Number.isNaN(ta) ? 99 : ta) - (Number.isNaN(tb) ? 99 : tb) || a.id.localeCompare(b.id);
    });
    const count = ordered.length;
    const staggered = hop > 1 && count > 18;
    const needed = count * MIN_GAP / (staggered ? 1.7 : 1) / TAU;
    radius = Math.max(radius + (hop === 1 ? 155 : 128), needed);
    const slots = ordered.map((_, index) => -Math.PI / 2 + index / count * TAU);
    const offsets = ordered.flatMap((node, index) => {
      const value = target.get(node.id)!;
      return Number.isNaN(value) ? [] : [value - slots[index]];
    });
    const rotation = hop > 1 && offsets.length ? circularMean(offsets) : 0;
    ordered.forEach((node, index) => {
      const angle = slots[index] + rotation + (hash(node.id) - 0.5) * (TAU / Math.max(count, 1)) * 0.35;
      const band = staggered ? (index % 2 ? 26 : -26) : 0;
      const distance = radius + band + (hash(`${node.id}r`) - 0.5) * 14;
      angles.set(node.id, wrap(angle));
      positions[node.id] = { x: Math.cos(angle) * distance, y: Math.sin(angle) * distance };
    });
  }
  return relax(positions, centre);
}

/** A few deterministic passes that push overlapping nodes apart without moving the centre. */
function relax(positions: Record<string, Point>, centre: string) {
  const ids = Object.keys(positions);
  for (let pass = 0; pass < 14; pass += 1) {
    let moved = false;
    for (let i = 0; i < ids.length; i += 1) {
      for (let j = i + 1; j < ids.length; j += 1) {
        const a = positions[ids[i]];
        const b = positions[ids[j]];
        const dx = b.x - a.x;
        const dy = b.y - a.y;
        const distance = Math.hypot(dx, dy) || 0.01;
        const limit = ids[i] === centre || ids[j] === centre ? 62 : 27;
        if (distance >= limit) continue;
        const push = (limit - distance) / 2;
        const ux = dx / distance;
        const uy = dy / distance;
        if (ids[i] !== centre) { a.x -= ux * push; a.y -= uy * push; }
        if (ids[j] !== centre) { b.x += ux * push; b.y += uy * push; }
        moved = true;
      }
    }
    if (!moved) break;
  }
  return positions;
}

/** Bezier bend for one edge: proportional to its length, so short links stay subtle and long ones arc. */
export function curveDistance(source: Point | undefined, target: Point | undefined) {
  if (!source || !target) return 18;
  const length = Math.hypot(target.x - source.x, target.y - source.y);
  return Math.max(10, Math.min(48, length * 0.13));
}

/** Screen point of a tap; programmatic taps fall back to the element's own position. */
export function tapPoint(box: DOMRect, event: EventObject) {
  const target = event.target;
  const point = event.renderedPosition ?? (target.group?.() === 'edges' ? target.renderedMidpoint() : target.renderedPosition());
  return { x: box.left + point.x, y: box.top + point.y };
}

/** Render above the screen's pixel density so thin edges and small labels stay sharp when the graph is zoomed out. */
export const SUPERSAMPLE = Math.min(3, Math.max(2, (window.devicePixelRatio || 1) * 2));
