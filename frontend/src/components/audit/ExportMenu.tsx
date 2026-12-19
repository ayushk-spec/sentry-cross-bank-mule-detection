import { useQueryClient } from '@tanstack/react-query';
import { ChevronDown, Download, LoaderCircle } from 'lucide-react';
import { useEffect, useId, useRef, useState } from 'react';
import { auditKey } from '../../hooks/useReview';
import { auditApi } from '../../services/api';
import type { AuditQuery, ExportDataset } from '../../types/review';
import { saveFile } from '../../utils/review';

interface Option { id: string; title: string; detail: string; query: AuditQuery; dataset: ExportDataset; disabled?: boolean }

/** CSV downloads from the backend export API: every matching record, named by the server, recorded as an audit event. */
export function ExportMenu({ filtered, scope, caseId, filteredCount, onDone, onError }: {
  filtered: AuditQuery; scope: AuditQuery; caseId?: string; filteredCount?: number;
  onDone: (message: string) => void; onError: (message: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState<string>();
  const menu = useRef<HTMLDivElement>(null);
  const id = useId();
  const client = useQueryClient();

  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent | KeyboardEvent) => {
      if (event instanceof KeyboardEvent ? event.key === 'Escape' : !menu.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', close);
    document.addEventListener('keydown', close);
    menu.current?.querySelector<HTMLButtonElement>('[role="menuitem"]:not(:disabled)')?.focus();
    return () => { document.removeEventListener('mousedown', close); document.removeEventListener('keydown', close); };
  }, [open]);

  const options: Option[] = [
    { id: 'filtered', title: 'Filtered audit events', detail: filteredCount == null ? 'Matches the current filters' : `${filteredCount.toLocaleString('en-IN')} matching events`, query: filtered, dataset: 'events' },
    { id: 'all', title: 'All audit events', detail: scope.allSimulations ? 'Every simulation' : 'This simulation', query: scope, dataset: 'events' },
    { id: 'case', title: 'Selected case history', detail: caseId ?? 'Filter by a case first', query: { ...scope, caseId, allSimulations: true }, dataset: 'events', disabled: !caseId },
    { id: 'decisions', title: 'Investigation decisions', detail: 'Review decisions matching the filters', query: filtered, dataset: 'decisions' },
  ];

  async function run(option: Option) {
    setOpen(false);
    setBusy(option.id);
    try {
      const file = await auditApi.exportCsv(option.query, option.dataset);
      saveFile(file.blob, file.filename);
      onDone(`Downloaded ${file.filename}${file.rows != null ? ` · ${file.rows.toLocaleString('en-IN')} ${file.rows === 1 ? 'row' : 'rows'}` : ''}.`);
      // The export is itself an audit event: refresh every audit view (this simulation and all-simulation lists).
      void client.invalidateQueries({ predicate: ({ queryKey }) => queryKey[0] === auditKey()[0] && queryKey[2] === 'audit' });
    } catch (error) {
      onError(error instanceof Error ? error.message : 'The CSV export failed.');
    } finally {
      setBusy(undefined);
    }
  }

  return <div className="export-menu" ref={menu}>
    <button type="button" className="button button-primary" aria-haspopup="menu" aria-expanded={open} aria-controls={id} disabled={Boolean(busy)} onClick={() => setOpen(!open)}>
      {busy ? <LoaderCircle size={15} className="review-spin" aria-hidden="true" /> : <Download size={15} aria-hidden="true" />}{busy ? 'Exporting…' : 'Export CSV'}<ChevronDown size={14} aria-hidden="true" />
    </button>
    {open && <div className="export-menu-list" role="menu" id={id} aria-label="Export options" onKeyDown={(event) => {
      if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
      event.preventDefault();
      const items = [...(menu.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]:not(:disabled)') ?? [])];
      const index = items.indexOf(document.activeElement as HTMLButtonElement);
      items[(index + (event.key === 'ArrowDown' ? 1 : items.length - 1)) % items.length]?.focus();
    }}>
      {options.map((option) => <button key={option.id} type="button" role="menuitem" disabled={option.disabled} onClick={() => void run(option)}>
        <strong>{option.title}</strong><span className={option.id === 'case' && caseId ? 'mono' : undefined}>{option.detail}</span>
      </button>)}
      <p>UTF-8 CSV for Excel. Exports never include synthetic ground truth.</p>
    </div>}
  </div>;
}
