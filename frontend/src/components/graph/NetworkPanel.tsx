import { ArrowUpRight, CircleAlert, Network, Search, X } from 'lucide-react';
import { lazy, Suspense, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router';
import { useLookup, useNeighbourhood } from '../../hooks/useDashboard';
import type { Account, Bank, Scope } from '../../types/fin06';
import { number } from '../../utils/format';
import { EmptyState } from '../ui/Controls';

const NetworkCanvas = lazy(() => import('./NetworkCanvas'));

function AccountLookup({ scope, paused, onSelect }: { scope: Scope; paused: boolean; onSelect: (account: Account) => void }) {
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState('');
  const [query, setQuery] = useState('');
  const root = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const lookup = useLookup(scope, open ? query : null, paused);

  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(search), 180);
    return () => window.clearTimeout(timer);
  }, [search]);

  useEffect(() => {
    if (!open) return;
    input.current?.focus();
    const closeOutside = (event: PointerEvent) => { if (!root.current?.contains(event.target as Node)) setOpen(false); };
    document.addEventListener('pointerdown', closeOutside);
    return () => document.removeEventListener('pointerdown', closeOutside);
  }, [open]);

  const disabled = !scope.simulationId || (scope.mode === 'single_bank' && !scope.bankId) || paused;
  return <div className="account-lookup" ref={root} onKeyDown={(event) => {
    if (event.key === 'Escape' && open) { setOpen(false); trigger.current?.focus(); }
  }}>
    <button type="button" className="button button-outline compact-button" disabled={disabled} aria-expanded={open} ref={trigger}
      onClick={() => { setSearch(''); setQuery(''); setOpen(!open); }}><Search size={14} /> Find account</button>
    {open && !disabled && <div className="lookup-popup" aria-label="Find a network account">
      <div className="lookup-input"><label className="search-field"><Search size={15} /><input ref={input} type="search" value={search} maxLength={64}
        aria-label="Find account by ID" placeholder="Enter an account ID…" onChange={(event) => setSearch(event.target.value)} /></label>
        <button className="icon-button" type="button" aria-label="Close account lookup" onClick={() => { setOpen(false); trigger.current?.focus(); }}><X size={16} /></button></div>
      <div className="lookup-results" aria-live="polite">
        {lookup.isLoading || search !== query ? <p>Searching accounts…</p> : lookup.isError ? <p>Could not load accounts. <button type="button" onClick={() => void lookup.refetch()}>Retry</button></p>
          : lookup.data?.length ? lookup.data.map((account) => <button key={account.id} type="button" onClick={() => {
            onSelect(account); setOpen(false); trigger.current?.focus();
          }}><strong className="mono">{account.id}</strong><span>{account.bank}</span></button>) : <p>No matching accounts.</p>}
      </div>
    </div>}
  </div>;
}

export function NetworkPanel({ scope, banks, account, onSelect, paused }: {
  scope: Scope; banks: Bank[]; account?: Account; onSelect: (account: Account) => void; paused: boolean;
}) {
  const { graph, transactionCount } = useNeighbourhood(scope, banks, account, paused);
  const network = graph.data;
  const connected = network && network.edges.length > 0;
  const loading = graph.isLoading;

  return <section className="panel workspace-panel network-panel" aria-labelledby="network-title">
    <div className="panel-head"><div><h2 id="network-title">Transaction network</h2><p>{connected
      ? `${network.nodes.length} accounts · ${network.sampledTransactions < network.totalTransactions ? 'Latest ' : ''}${number.format(network.sampledTransactions)} transfers`
      : 'Account neighbourhood'}</p></div><AccountLookup scope={scope} paused={paused} onSelect={onSelect} /></div>
    <div className="network-body" aria-busy={loading}>
      {connected ? <Suspense fallback={<EmptyState icon={Network} title="Loading network" />}>
        <NetworkCanvas key={network.centre.id} data={network} onSelect={onSelect} />
      </Suspense> : <EmptyState icon={graph.isError ? CircleAlert : Network}
        title={loading ? 'Loading network' : graph.isError ? 'Network unavailable' : account ? 'No visible transfers' : 'Select an account'}
        action={graph.isError ? <button className="button button-outline" type="button" onClick={() => void graph.refetch()}>Retry</button> : undefined}>
        {loading ? 'Retrieving transfers in this view.' : graph.isError ? graph.error?.message : account ? 'This account has no transfers in the selected visibility scope.'
          : 'Choose a flagged account or find an account to explore its transfers.'}
      </EmptyState>}
      {connected && <div className="graph-legend" aria-label="Network legend">
        <span><i className="legend-node" /> Unscored</span><span><i className="legend-node legend-medium" /> Medium risk</span><span><i className="legend-node legend-risk" /> High risk</span><span><i className="legend-edge" /> Cross-bank</span>
      </div>}
    </div>
    <div className="panel-foot graph-footer">
      <div className="selected-account">
        <span className="selected-symbol"><Network size={17} strokeWidth={1.55} /></span>
        {account ? <div><strong className="mono">{account.id}</strong><span>{account.bank}{account.risk != null ? ` · Risk ${account.risk}/100` : transactionCount != null ? ` · ${number.format(transactionCount)} transfers` : ' · Risk unscored'}</span></div>
          : <div><strong>No account selected</strong><span>Account details</span></div>}
      </div>
      {account ? <Link className="button button-outline" to={`/investigation/${encodeURIComponent(account.id)}`}>Investigate <ArrowUpRight size={15} /></Link>
        : <button className="button button-outline" type="button" disabled>Investigate <ArrowUpRight size={15} /></button>}
    </div>
  </section>;
}
