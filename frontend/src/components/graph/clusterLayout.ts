import type { DetectionEdge, DetectionNetwork, DetectionNode } from '../../types/detection';

export const HUB_SIZE = 256;
export type PlotPoint = { x: number; y: number };

export interface ClusterCard {
  node: DetectionNode;
  position: PlotPoint;
  amount: number;
  width: number;
  height: number;
}

export function clusterLayout(network: DetectionNetwork) {
  const totals = new Map<string, { incident: number; incoming: number; outgoing: number }>();
  const point = (id: string) => {
    let total = totals.get(id);
    if (!total) { total = { incident: 0, incoming: 0, outgoing: 0 }; totals.set(id, total); }
    return total;
  };
  for (const edge of network.edges) {
    point(edge.source).incident += edge.total_amount;
    point(edge.target).incident += edge.total_amount;
    if (edge.target === network.center) point(edge.source).incoming += edge.total_amount;
    if (edge.source === network.center) point(edge.target).outgoing += edge.total_amount;
  }

  const neighbours = network.nodes.filter((node) => node.id !== network.center);
  const balance = (node: DetectionNode) => {
    const { incoming, outgoing } = point(node.id);
    return (incoming - outgoing) / Math.max(1, incoming + outgoing);
  };
  const byFlow = [...neighbours].sort((a, b) => balance(b) - balance(a) || a.id.localeCompare(b.id));
  const split = byFlow.length === 1 && balance(byFlow[0]) < 0 ? 0 : Math.ceil(byFlow.length / 2);
  const compact = neighbours.length > 20;
  const cards: ClusterCard[] = [];

  function placeColumn(nodes: DetectionNode[], side: -1 | 1) {
    const ordered = [...nodes].sort((a, b) => a.hop - b.hop || point(b.id).incident - point(a.id).incident || a.id.localeCompare(b.id));
    const perColumn = 9;
    for (let start = 0; start < ordered.length; start += perColumn) {
      const column = ordered.slice(start, start + perColumn);
      for (const [row, node] of column.entries()) {
        const tall = (row - (column.length - 1) / 2) * (compact ? 56 : 62);
        const { incident, incoming, outgoing } = point(node.id);
        cards.push({ node, position: { x: side * (339 + start / perColumn * 170 + Math.abs(tall) * 0.07), y: tall },
          amount: incoming + outgoing || incident, width: compact ? 137 : 156, height: compact ? 46 : 52 });
      }
    }
  }

  placeColumn(byFlow.slice(0, split), -1);
  placeColumn(byFlow.slice(split), 1);
  return { cards, positions: Object.fromEntries([[network.center, { x: 0, y: 0 }], ...cards.map(({ node, position }) => [node.id, position])]) as Record<string, PlotPoint> };
}

export function curvePoints(edge: DetectionEdge, positions: Record<string, PlotPoint>, center: string) {
  const source = positions[edge.source];
  const target = positions[edge.target];
  const dx = target.x - source.x;
  const dy = target.y - source.y;
  const length = Math.hypot(dx, dy);
  const weights = '0.29 0.71';
  if (Math.abs(dx) < 65) {
    const port = source.x < 0 ? '270deg' : '90deg';
    const bend = Math.sign(-dy * source.x) * 78 || 78;
    return { distances: `${bend} ${bend}`, weights, start: port, end: port };
  }
  const bend = Math.max(-42, Math.min(42, dx * dy / length * 0.17));
  const curve = { distances: `${-bend - 7} ${bend - 7}`, weights };
  if (edge.source !== center && edge.target !== center) {
    return { ...curve, start: dx > 0 ? '90deg' : '270deg', end: dx > 0 ? '270deg' : '90deg' };
  }

  const outward = edge.source === center;
  const card = outward ? target : source;
  const angle = Math.atan2(card.x, -card.y * 2.1) * 180 / Math.PI;
  const rim = `${angle}deg`;
  const cardFace = card.x > 0 ? '270deg' : '90deg';
  return { ...curve, start: outward ? rim : cardFace, end: outward ? cardFace : rim };
}
