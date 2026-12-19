import { Check, ChevronDown, type LucideIcon } from 'lucide-react';
import { motion } from 'motion/react';
import { useId, type ReactNode, type SelectHTMLAttributes } from 'react';

export function Segmented<T extends string>({ value, options, onChange, label, disabled }: {
  value: T;
  options: { value: T; label: string; icon?: LucideIcon }[];
  onChange: (value: T) => void;
  label: string;
  disabled?: boolean;
}) {
  const id = useId();
  return (
    <div className="segmented" role="group" aria-label={label}>
      {options.map(({ value: option, label: text, icon: Icon }) => (
        <button key={option} type="button" aria-pressed={option === value} disabled={disabled} onClick={() => onChange(option)}>
          {option === value && <motion.span className="segment-active" layoutId={id} transition={{ duration: 0.46, ease: [0.22, 1, 0.36, 1] }} />}
          {Icon && <Icon size={14} />}
          <span>{text}</span>
        </button>
      ))}
    </div>
  );
}

export function Select({ children, className = '', ...props }: SelectHTMLAttributes<HTMLSelectElement>) {
  return <span className={`select-field ${className}`}><select {...props}>{children}</select><ChevronDown size={14} aria-hidden="true" /></span>;
}

export function EmptyState({ icon: Icon, title, children, action }: {
  icon: LucideIcon; title: string; children?: ReactNode; action?: ReactNode;
}) {
  return (
    <div className="empty-state">
      <span className="empty-icon"><Icon size={20} strokeWidth={1.6} aria-hidden="true" /></span>
      <strong>{title}</strong>
      {children && <p>{children}</p>}
      {action}
    </div>
  );
}

export function Toast({ children }: { children: ReactNode }) {
  return <div className="toast" role="status"><span><Check size={16} /></span>{children}</div>;
}
