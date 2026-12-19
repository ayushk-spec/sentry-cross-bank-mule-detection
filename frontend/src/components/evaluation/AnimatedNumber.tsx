import { useEffect, useRef, useState } from 'react';

const reduced = () => typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

/**
 * Tweens from the previously shown value to the new one (never from zero), so threshold changes read as a
 * change. Null renders the fallback, never 0.
 */
export function AnimatedNumber({ value, format, duration = 420, fallback = '—' }: {
  value: number | null | undefined; format: (value: number) => string; duration?: number; fallback?: string;
}) {
  const [shown, setShown] = useState(value ?? null);
  const current = useRef(value ?? null);

  useEffect(() => {
    if (value == null) { current.current = null; setShown(null); return; }
    const from = current.current;
    if (from == null || reduced() || from === value) { current.current = value; setShown(value); return; }
    let frame = 0;
    const start = performance.now();
    const step = (now: number) => {
      const t = Math.min(1, (now - start) / duration);
      const eased = 1 - (1 - t) ** 3;
      const next = from + (value - from) * eased;
      current.current = next;
      setShown(next);
      if (t < 1) frame = requestAnimationFrame(step);
      else current.current = value;
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [duration, value]);

  return <>{shown == null ? fallback : format(shown)}</>;
}
