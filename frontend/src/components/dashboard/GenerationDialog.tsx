import { FlaskConical, X } from 'lucide-react';
import { useEffect, useRef } from 'react';
import type { SimulationConfig } from '../../types/fin06';
import { SimulationForm } from './SimulationForm';

export function GenerationDialog({ onClose, onSubmit, pending, error }: {
  onClose: () => void; onSubmit: (config: SimulationConfig) => void; pending: boolean; error?: string;
}) {
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);

  return <dialog ref={dialog} className="generation-dialog" aria-labelledby="generation-title" aria-describedby="generation-description"
    onCancel={(event) => { event.preventDefault(); if (!pending) onClose(); }}
    onClick={(event) => { if (event.target === event.currentTarget && !pending) onClose(); }}>
    <SimulationForm pending={pending} error={error} onSubmit={onSubmit}
      header={<div className="dialog-header"><span className="section-icon"><FlaskConical size={20} /></span>
        <button type="button" className="icon-button" aria-label="Close generation dialog" onClick={onClose} disabled={pending}><X size={19} /></button>
        <h2 id="generation-title">Generate new data</h2>
        <p id="generation-description">Create a synthetic dataset and make it the active simulation.</p>
      </div>}
      cancel={<button type="button" className="button button-outline" disabled={pending} onClick={onClose}>Cancel</button>} />
  </dialog>;
}
