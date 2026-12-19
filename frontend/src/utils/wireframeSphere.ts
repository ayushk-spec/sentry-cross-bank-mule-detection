type SurfacePoint = { x: number; y: number; z: number; index: number; size: number };

const POINT_COUNT = 78;
const GOLDEN_ANGLE = Math.PI * (3 - Math.sqrt(5));

const mesh = Array.from({ length: POINT_COUNT }, (_, index): SurfacePoint => {
  const y = 1 - 2 * (index + 0.5) / POINT_COUNT;
  const radius = Math.sqrt(1 - y * y);
  const angle = index * GOLDEN_ANGLE + 0.17 * Math.sin(index * 3.1);
  return { index, x: Math.cos(angle) * radius, y, z: Math.sin(angle) * radius,
    size: index % 9 === 0 ? 3.35 : index % 5 === 0 ? 1.9 : 1.1 };
});

export const wireframeLinks = (() => {
  const pairs = new Map<string, { a: number; b: number; bridge: boolean }>();
  for (const node of mesh) {
    const nearest = mesh.filter((other) => other !== node).sort((a, b) =>
      Math.hypot(node.x - a.x, node.y - a.y, node.z - a.z)
      - Math.hypot(node.x - b.x, node.y - b.y, node.z - b.z));
    const directCount = node.index % 3 === 0 ? 6 : 5;
    const neighbours = nearest.slice(0, directCount);
    if (node.index % 3 === 0) neighbours.push(nearest[11]);
    if (node.index % 9 === 0) neighbours.push(nearest[17], nearest[23]);
    for (const [index, other] of neighbours.entries()) {
      const a = Math.min(node.index, other.index);
      const b = Math.max(node.index, other.index);
      const key = `${a}:${b}`;
      const bridge = index >= directCount;
      if (!pairs.has(key) || !bridge) pairs.set(key, { a, b, bridge });
    }
  }
  return [...pairs.values()];
})();

export function projectWireframe(centreX: number, centreY: number, radius: number, yaw: number, pitch: number) {
  const ay = Math.cos(yaw);
  const by = Math.sin(yaw);
  const ax = Math.cos(pitch);
  const bx = Math.sin(pitch);
  return mesh.map((node) => {
    const x = node.x * ay + node.z * by;
    const depth = node.z * ay - node.x * by;
    const y = node.y * ax - depth * bx;
    const z = depth * ax + node.y * bx;
    const scale = 3.9 / (3.9 - z);
    return { ...node, x: centreX + x * radius * scale, y: centreY - y * radius * scale, z, size: node.size * scale };
  });
}
