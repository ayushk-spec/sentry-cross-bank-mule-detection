import { createPortal } from 'react-dom';
import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from 'react';

export interface Anchor { x: number; y: number }

export function FloatingTooltip({ anchor, children, id, className }: { anchor: Anchor; children: ReactNode; id?: string; className?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const element = ref.current;
    if (!element) return;
    const place = () => {
      const { offsetWidth: width, offsetHeight: height } = element;
      const x = Math.max(8, Math.min(anchor.x + 10, window.innerWidth - width - 8));
      const below = anchor.y + 12 + height <= window.innerHeight - 8;
      const y = below ? anchor.y + 12 : Math.max(8, anchor.y - height - 12);
      element.style.left = `${x}px`;
      element.style.top = `${y}px`;
      element.style.transformOrigin = `${Math.max(0, Math.min(anchor.x - x, width))}px ${below ? 'top' : 'bottom'}`;
      element.dataset.placement = below ? 'below' : 'above';
    };
    place();
    window.addEventListener('resize', place);
    return () => window.removeEventListener('resize', place);
  }, [anchor, children]);

  return createPortal(<div ref={ref} id={id} className={className ? `floating-tooltip ${className}` : 'floating-tooltip'} role="tooltip">{children}</div>, document.fullscreenElement ?? document.body);
}

export function Tooltip({ children, content, label }: { children: ReactNode; content: ReactNode; label: string }) {
  const id = useId();
  const ref = useRef<HTMLButtonElement>(null);
  const [anchor, setAnchor] = useState<Anchor>();

  useEffect(() => {
    if (!anchor) return;
    const close = (event: PointerEvent) => {
      if (!ref.current?.contains(event.target as Node)) setAnchor(undefined);
    };
    const onScroll = () => setAnchor(undefined);
    document.addEventListener('pointerdown', close);
    window.addEventListener('scroll', onScroll, true);
    return () => {
      document.removeEventListener('pointerdown', close);
      window.removeEventListener('scroll', onScroll, true);
    };
  }, [anchor]);

  return (
    <>
      <button type="button" className="tooltip-trigger" ref={ref} aria-label={label} aria-describedby={anchor ? id : undefined}
        onFocus={(event) => {
          const rect = event.currentTarget.getBoundingClientRect();
          setAnchor({ x: rect.left, y: rect.bottom });
        }}
        onPointerEnter={(event) => setAnchor({ x: event.clientX, y: event.clientY })}
        onPointerLeave={() => { if (document.activeElement !== ref.current) setAnchor(undefined); }}
        onBlur={() => setAnchor(undefined)}
        onClick={(event) => {
          event.stopPropagation();
          const rect = event.currentTarget.getBoundingClientRect();
          setAnchor({ x: rect.left, y: rect.bottom });
        }}
        onKeyDown={(event) => { if (event.key === 'Escape') setAnchor(undefined); }}>
        {children}
      </button>
      {anchor && <FloatingTooltip anchor={anchor} id={id}>{content}</FloatingTooltip>}
    </>
  );
}
