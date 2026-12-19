import { CircleAlert, Network, Waypoints } from 'lucide-react';
import { lazy, Suspense } from 'react';
import { useComparisonCluster, useComparisonClusters } from '../../hooks/useComparison';
import type { ComparisonContext, SharedCluster } from '../../types/comparison';
import { formatCompactRupees } from '../../utils/comparison';
import { label, scoreText } from '../../utils/detection';
import { formatRupees, number } from '../../utils/format';
import { EmptyState } from '../ui/Controls';

const ClusterGraph = lazy(() => import('./ClusterGraph'));

function ClusterCard({ cluster, active, onSelect }: { cluster: SharedCluster; active: boolean; onSelect: () => void }) {
  return <button type="button" className="cluster-card" aria-pressed={active} onClick={onSelect}>
    <span className="cluster-card-head"><strong className="mono">{cluster.cluster_id}</strong><span className="cluster-tag">Suspicious Cluster</span></span>
    <dl>
      <div><dt>Members</dt><dd>{number.format(cluster.member_count)}</dd></div>
      <div><dt>High-scoring</dt><dd>{number.format(cluster.suspicious_member_count)}</dd></div>
      <div><dt>Banks</dt><dd>{number.format(cluster.bank_count)}</dd></div>
      <div><dt>Cluster risk</dt><dd>{scoreText(cluster.cluster_risk)}</dd></div>
      <div><dt>Internal transfers</dt><dd>{number.format(cluster.internal_transaction_count)}</dd></div>
      <div><dt>Volume</dt><dd title={formatRupees(cluster.total_transaction_volume)}>{formatCompactRupees(cluster.total_transaction_volume)}</dd></div>
      <div><dt>Links across local groups</dt><dd>{number.format(cluster.newly_visible_connections)}</dd></div>
      <div><dt>Single-bank groups</dt><dd>{number.format(cluster.single_bank_groups)}</dd></div>
    </dl>
  </button>;
}

export function NetworkDiscovery({ context, bankId, banks, selected, onSelect }: {
  context: ComparisonContext; bankId: string; banks: Map<string, string>; selected?: string; onSelect: (clusterId?: string) => void;
}) {
  const clusters = useComparisonClusters(context, bankId);
  const list = clusters.data?.shared_clusters ?? [];
  const active = selected && list.some((item) => item.cluster_id === selected) ? selected : list[0]?.cluster_id;
  const detail = useComparisonCluster(context, active);
  const summary = clusters.data?.summary;
  const cluster = detail.data;

  return <section className="panel network-discovery" aria-labelledby="discovery-title">
    <div className="analysis-panel-head"><div><h2 id="discovery-title">Suspicious clusters</h2></div></div>
    {clusters.error ? <EmptyState icon={CircleAlert} title="Clusters unavailable" action={<button type="button" className="button button-outline" onClick={() => void clusters.refetch()}>Retry</button>}>{clusters.error.message}</EmptyState>
      : !clusters.data ? <div className="table-skeleton" aria-busy="true">{Array.from({ length: 3 }, (_, index) => <span key={index} className="skeleton" />)}</div> : <>
        <dl className="discovery-summary">
          <div><dt>Shared View</dt><dd>{number.format(summary!.shared_suspicious_clusters)}</dd></div>
          <div><dt>Single-Bank</dt><dd>{number.format(summary!.single_bank_suspicious_clusters)}</dd></div>
          <div><dt>Cross-bank</dt><dd>{number.format(summary!.cross_bank_suspicious_clusters)}</dd></div>
          <div><dt>New in shared view</dt><dd>{number.format(summary!.new_in_shared_view)}</dd></div>
          <div><dt>Merging local groups</dt><dd>{number.format(summary!.merged_shared_clusters)}</dd></div>
          <div><dt>Fragmented local clusters</dt><dd>{number.format(summary!.fragmented_single_bank_clusters)}</dd></div>
        </dl>
        {list.length === 0 ? <EmptyState icon={Network} title="No shared-view suspicious clusters">The shared run found no suspicious community for this selection.</EmptyState> : <div className="discovery-body">
          <div className="cluster-list" role="list" aria-label="Shared-view suspicious clusters">
            {list.map((item) => <div role="listitem" key={item.cluster_id}><ClusterCard cluster={item} active={item.cluster_id === active} onSelect={() => onSelect(item.cluster_id)} /></div>)}
          </div>
          <div className="cluster-detail">
            {detail.error ? <EmptyState icon={CircleAlert} title="Cluster unavailable" action={<button type="button" className="button button-outline" onClick={() => void detail.refetch()}>Retry</button>}>{detail.error.message}</EmptyState>
              : !cluster ? <div className="cluster-plot skeleton" aria-busy="true" /> : <>
                <div className="cluster-detail-head">
                  <div><h3><span className="mono">{cluster.cluster_id}</span> · Suspicious Cluster</h3><p>{cluster.label}</p></div>
                </div>
                <Suspense fallback={<div className="cluster-plot skeleton" />}><ClusterGraph detail={cluster} threshold={context.threshold} banks={banks} /></Suspense>
                {cluster.edges_truncated && <p className="graph-limit-note">Showing the first {number.format(cluster.max_edges)} internal transfer links, those linking separate local groups first.</p>}
                <div className="analysis-legend"><span className="legend-line line-new"><i />Links separate single-bank groups</span><span className="legend-line line-same"><i />Inside one local group</span>
                  <span className="legend-ring"><i />Newly flagged in shared view</span></div>
                <div className="analysis-table-scroll">
                  <table className="analysis-table cluster-banks">
                    <thead><tr><th scope="col">Bank</th><th scope="col">Members</th><th scope="col">High-scoring</th><th scope="col">Flagged, single-bank</th><th scope="col">Flagged, shared</th><th scope="col">Local groups</th></tr></thead>
                    <tbody>{cluster.bank_breakdown.map((row) => <tr key={row.bank_id}>
                      <td>{banks.get(row.bank_id) ?? row.bank_id}</td><td>{number.format(row.members)}</td><td>{number.format(row.suspicious_members)}</td>
                      <td>{number.format(row.single_bank_flagged)}</td><td>{number.format(row.shared_flagged)}</td><td>{number.format(row.single_bank_groups.length)}</td>
                    </tr>)}</tbody>
                  </table>
                </div>
              </>}
          </div>
        </div>}
        {clusters.data.single_bank_clusters.length > 0 && <details className="engine-detail single-clusters">
          <summary><Waypoints size={15} aria-hidden="true" /><span>Single-bank suspicious clusters ({clusters.data.single_bank_clusters.length})</span></summary>
          <div className="analysis-table-scroll"><table className="analysis-table">
            <thead><tr><th scope="col">Local cluster</th><th scope="col">Own members</th><th scope="col">High-scoring</th><th scope="col">In shared view</th><th scope="col">Best shared match</th></tr></thead>
            <tbody>{clusters.data.single_bank_clusters.map((item) => {
              const best = [...item.related_shared_clusters].sort((a, b) => b.jaccard - a.jaccard)[0];
              return <tr key={item.group}><td className="mono">{item.group}</td><td>{number.format(item.own_member_count)}</td><td>{number.format(item.suspicious_member_count)}</td>
                <td>{label(item.comparison_status)}</td><td>{best ? <button type="button" className="analysis-link" onClick={() => onSelect(best.cluster_id)}>{best.cluster_id} · Jaccard {best.jaccard.toFixed(2)}</button> : '—'}</td></tr>;
            })}</tbody>
          </table></div>
          <p className="analysis-panel-message">Matching: {summary!.matching_method}.</p>
        </details>}
      </>}
  </section>;
}
