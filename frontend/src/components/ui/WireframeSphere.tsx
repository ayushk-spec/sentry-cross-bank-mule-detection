import { Pause, Play } from 'lucide-react';
import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react';
import { projectWireframe, wireframeLinks } from '../../utils/wireframeSphere';

type Position = { x: number; y: number };

const FRONT = '#f1f1f1';
const BACK = '#b7b7b7';

const clamp = (value: number, min: number, max: number) => Math.max(min, Math.min(max, value));

export function useSpherePlayback() {
  const [playing, setPlaying] = useState(() => !window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  useEffect(() => {
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
    const change = (event: MediaQueryListEvent) => { if (event.matches) setPlaying(false); };
    motion.addEventListener('change', change);
    return () => motion.removeEventListener('change', change);
  }, []);
  return [playing, setPlaying] as const;
}

export function SpherePlaybackButton({ playing, onToggle, className = 'sphere-toggle' }: {
  playing: boolean; onToggle: () => void; className?: string;
}) {
  const label = playing ? 'Pause rotation' : 'Play rotation';
  return <button type="button" className={className} title={label} aria-label={label} onClick={onToggle}>
    {playing ? <Pause size={15} aria-hidden="true" /> : <Play size={15} aria-hidden="true" />}
  </button>;
}

export function WireframeSphere({ playing, framed = false }: { playing: boolean; framed?: boolean }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const requestDraw = useRef(() => {});
  const position = useRef({ yaw: -0.5, pitch: -0.25, hover: null as Position | null, drag: null as (Position & { id: number }) | null });
  const play = useRef(playing);
  const [dragging, setDragging] = useState(false);

  useEffect(() => {
    play.current = playing;
    requestDraw.current();
  }, [playing]);

  useEffect(() => {
    const surface = canvas.current;
    const context = surface?.getContext('2d');
    if (!surface || !context) return;

    let frame: number | null = null;
    let lastFrame = 0;
    let visible = true;
    let width = 0;
    let height = 0;

    function schedule() {
      if (frame === null && visible && !document.hidden) frame = requestAnimationFrame(draw);
    }

    function draw(time: number) {
      frame = null;
      if (!context || !width || !height || !visible || document.hidden) return;

      const state = position.current;
      const delta = lastFrame ? Math.min(36, time - lastFrame) : 0;
      lastFrame = play.current ? time : 0;
      if (play.current && !state.drag) state.yaw = (state.yaw + delta * 0.00013) % (Math.PI * 2);

      const centreX = width / 2;
      const centreY = height / 2;
      const size = Math.min(width, height);
      const radius = size * 0.425;
      const hover = state.hover;
      const nearSphere = hover && Math.hypot(hover.x - centreX, hover.y - centreY) < radius * 1.10;
      const yaw = state.yaw + (nearSphere && !state.drag ? (hover.x - centreX) / radius * 0.075 : 0);
      const pitch = state.pitch + (nearSphere && !state.drag ? (hover.y - centreY) / radius * 0.06 : 0);
      const projected = projectWireframe(centreX, centreY, radius, yaw, pitch);

      let active = -1;
      let distance = Math.max(19, radius * 0.15);
      if (nearSphere && !state.drag) {
        for (const node of projected) {
          const separation = Math.hypot(node.x - hover.x, node.y - hover.y) + (1 - node.z) * 4;
          if (separation < distance) { active = node.index; distance = separation; }
        }
      }

      context.clearRect(0, 0, width, height);
      if (framed) {
        context.strokeStyle = FRONT;
        context.lineWidth = 1;
        for (const ring of [0.465, 0.492]) {
          context.globalAlpha = ring < 0.48 ? 0.29 : 0.16;
          context.beginPath();
          context.arc(centreX, centreY, size * ring, 0, Math.PI * 2);
          context.stroke();
        }
      }
      const neighbours = new Set<number>();
      for (const { a, b, bridge } of wireframeLinks) {
        const one = projected[a];
        const two = projected[b];
        const depth = (one.z + two.z + 2) / 4;
        const highlighted = active === a || active === b;
        if (highlighted) neighbours.add(active === a ? b : a);
        context.globalAlpha = highlighted ? 0.95 : (bridge ? 0.44 : 1) * (0.075 + 0.62 * depth ** 1.55);
        context.strokeStyle = depth > 0.48 || highlighted ? FRONT : BACK;
        context.lineWidth = highlighted ? 1.45 : 0.52 + depth * 0.52;
        context.beginPath();
        context.moveTo(one.x, one.y);
        context.lineTo(two.x, two.y);
        context.stroke();
      }

      for (const node of [...projected].sort((a, b) => a.z - b.z)) {
        const depth = (node.z + 1) / 2;
        const highlighted = active === node.index || neighbours.has(node.index);
        const size = node.size * clamp(radius / 230, 0.82, 1.35) + (active === node.index ? 2.4 : highlighted ? 0.8 : 0);
        if (active === node.index) {
          context.globalAlpha = 0.48;
          context.lineWidth = 1;
          context.strokeStyle = FRONT;
          context.beginPath();
          context.arc(node.x, node.y, size + 5, 0, Math.PI * 2);
          context.stroke();
        }
        context.globalAlpha = highlighted ? 1 : 0.16 + 0.81 * depth ** 1.2;
        context.fillStyle = depth > 0.45 || highlighted ? FRONT : BACK;
        context.beginPath();
        context.arc(node.x, node.y, size, 0, Math.PI * 2);
        context.fill();
      }
      context.globalAlpha = 1;

      if (play.current) schedule();
    }

    const resize = new ResizeObserver(([entry]) => {
      const ratio = Math.min(window.devicePixelRatio || 1, 2);
      ({ width, height } = entry.contentRect);
      surface.width = Math.round(width * ratio);
      surface.height = Math.round(height * ratio);
      context.setTransform(ratio, 0, 0, ratio, 0, 0);
      schedule();
    });
    const visibility = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      lastFrame = 0;
      schedule();
    });
    const onVisibility = () => { lastFrame = 0; schedule(); };

    requestDraw.current = schedule;
    resize.observe(surface);
    visibility.observe(surface);
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      requestDraw.current = () => {};
      if (frame !== null) cancelAnimationFrame(frame);
      resize.disconnect();
      visibility.disconnect();
      document.removeEventListener('visibilitychange', onVisibility);
    };
  }, [framed]);

  function pointer(event: PointerEvent<HTMLCanvasElement>): Position {
    const surface = event.currentTarget;
    const bounds = surface.getBoundingClientRect();
    return { x: (event.clientX - bounds.left) * surface.clientWidth / bounds.width,
      y: (event.clientY - bounds.top) * surface.clientHeight / bounds.height };
  }

  function move(event: PointerEvent<HTMLCanvasElement>) {
    const current = pointer(event);
    const state = position.current;
    if (state.drag && state.drag.id !== event.pointerId) return;
    if (state.drag?.id === event.pointerId) {
      state.yaw += (current.x - state.drag.x) * 0.007;
      state.pitch = clamp(state.pitch + (current.y - state.drag.y) * 0.007, -1.4, 1.4);
      state.drag = { ...current, id: event.pointerId };
    }
    state.hover = current;
    requestDraw.current();
  }

  function endDrag(event: PointerEvent<HTMLCanvasElement>) {
    if (position.current.drag?.id !== event.pointerId) return;
    position.current.drag = null;
    if (event.pointerType === 'touch' || event.type === 'pointercancel' || event.type === 'lostpointercapture') position.current.hover = null;
    setDragging(false);
    requestDraw.current();
  }

  function rotateWithKeys(event: KeyboardEvent<HTMLCanvasElement>) {
    const direction = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[event.key];
    if (!direction) return;
    event.preventDefault();
    position.current.yaw += direction[0] * 0.16;
    position.current.pitch = clamp(position.current.pitch + direction[1] * 0.16, -1.4, 1.4);
    requestDraw.current();
  }

  return <canvas ref={canvas} className="network-sphere" role="img" tabIndex={0} aria-label="Wireframe network sphere. Drag or use the arrow keys to rotate."
    data-dragging={dragging} onKeyDown={rotateWithKeys} onPointerMove={move}
    onPointerDown={(event) => {
      if (event.button !== 0 || position.current.drag) return;
      position.current.drag = { ...pointer(event), id: event.pointerId };
      event.currentTarget.setPointerCapture(event.pointerId);
      setDragging(true);
      requestDraw.current();
    }} onPointerUp={endDrag} onPointerCancel={endDrag} onLostPointerCapture={endDrag}
    onPointerLeave={() => { position.current.hover = null; requestDraw.current(); }} />;
}
