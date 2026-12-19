"""Network comparison: the same account's neighbourhood as one bank sees it and as the
shared view sees it.

Visibility rule (same as detection): bank B sees a transfer when the sender or the
receiver belongs to bank B. Transfers are aggregated into one directed edge per
sender->receiver pair. Every pair touching bank B carries all its transfers in B's view,
so a pair is either fully visible to B or not at all.

Truncation rule: both graphs are cut from ONE ranked node list and ONE ranked edge list,
and the single-bank graph is always a subset of the shared graph. An item is "new" only
when the bank's full, untruncated neighbourhood does not contain it. Items hidden only by
the limits are reported separately as "limit_affected", never as new.
"""

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy import sparse
from sqlalchemy import Integer, cast, func, select
from sqlalchemy.orm import Session

from app.database.models import Account, Transaction
from app.services import comparison_cache

REACH_CHUNK = 256  # rows per sparse product when counting 2-hop reach (bounds memory)


def edge_id(source_id: str, target_id: str) -> str:
    """Stable ID for a directed pair, identical in both graphs."""
    return f"E-{source_id}-{target_id}"


@dataclass
class SimulationGraph:
    """All accounts and aggregated transfer pairs of one simulation (read-only)."""

    simulation_id: str
    node_ids: np.ndarray  # pseudonymous IDs, position = node index
    account_ids: np.ndarray
    banks: np.ndarray
    account_types: np.ndarray
    src: np.ndarray  # pair sender index
    dst: np.ndarray  # pair receiver index
    total_amount: np.ndarray
    transaction_count: np.ndarray
    first_ts: np.ndarray
    last_ts: np.ndarray
    cross_bank: np.ndarray
    index_of: dict = field(default_factory=dict)  # pseudonym -> index
    index_of_account: dict = field(default_factory=dict)  # account_id -> index
    indptr: np.ndarray | None = None  # undirected adjacency, CSR style
    nbr: np.ndarray | None = None
    nbr_pair: np.ndarray | None = None

    @classmethod
    def from_frames(cls, simulation_id: str, accounts: pd.DataFrame, pairs: pd.DataFrame) -> "SimulationGraph":
        """accounts: account_id, pseudonymous_id, bank_id, account_type.
        pairs: sender, receiver (account IDs), total_amount, transaction_count,
        first_timestamp, last_timestamp, cross_bank."""
        accounts = accounts.sort_values("account_id").reset_index(drop=True)
        index_of_account = {a: i for i, a in enumerate(accounts["account_id"])}
        src = pairs["sender"].map(index_of_account).to_numpy(dtype=np.int64)
        dst = pairs["receiver"].map(index_of_account).to_numpy(dtype=np.int64)
        g = cls(
            simulation_id=simulation_id,
            node_ids=accounts["pseudonymous_id"].to_numpy(dtype=object),
            account_ids=accounts["account_id"].to_numpy(dtype=object),
            banks=accounts["bank_id"].to_numpy(dtype=object),
            account_types=accounts["account_type"].to_numpy(dtype=object),
            src=src,
            dst=dst,
            total_amount=pairs["total_amount"].to_numpy(dtype=np.int64),
            transaction_count=pairs["transaction_count"].to_numpy(dtype=np.int64),
            first_ts=pairs["first_timestamp"].to_numpy(),
            last_ts=pairs["last_timestamp"].to_numpy(),
            cross_bank=pairs["cross_bank"].to_numpy(dtype=bool),
            index_of={p: i for i, p in enumerate(accounts["pseudonymous_id"])},
            index_of_account=index_of_account,
        )
        g._build_adjacency()
        return g

    @property
    def n(self) -> int:
        return len(self.node_ids)

    def _build_adjacency(self) -> None:
        ends = np.concatenate([self.src, self.dst])
        others = np.concatenate([self.dst, self.src])
        pair_idx = np.concatenate([np.arange(len(self.src)), np.arange(len(self.src))])
        order = np.argsort(ends, kind="stable")
        self.nbr = others[order]
        self.nbr_pair = pair_idx[order]
        counts = np.bincount(ends, minlength=self.n)
        self.indptr = np.concatenate([[0], np.cumsum(counts)])

    def visible_mask(self, bank_id: str) -> np.ndarray:
        """Pairs bank_id can see: the sender or the receiver belongs to it."""
        return (self.banks[self.src] == bank_id) | (self.banks[self.dst] == bank_id)

    # ---------------------------------------------------------------- reach counts
    def _adjacency_matrix(self, pair_mask: np.ndarray | None = None) -> sparse.csr_matrix:
        s, d = (self.src, self.dst) if pair_mask is None else (self.src[pair_mask], self.dst[pair_mask])
        rows = np.concatenate([s, d])
        cols = np.concatenate([d, s])
        m = sparse.csr_matrix((np.ones(len(rows), dtype=np.int32), (rows, cols)), shape=(self.n, self.n))
        m.data[:] = 1
        return m

    def _reach(self, a: sparse.csr_matrix, rows: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """(direct counterparties, distinct accounts within 2 hops) for the given rows."""
        direct = np.diff(a.indptr)[rows]
        two_hop = np.zeros(len(rows), dtype=np.int64)
        for start in range(0, len(rows), REACH_CHUNK):
            chunk = rows[start:start + REACH_CHUNK]
            sub = a[chunk]
            reach = (sub + sub @ a).tocsr()
            # Any account with a counterparty reaches itself in 2 hops (u-v-u): not counted.
            two_hop[start:start + len(chunk)] = np.diff(reach.indptr) - (direct[start:start + len(chunk)] > 0)
        return direct, two_hop

    def reach_table(self) -> pd.DataFrame:
        """Per account: counterparties and 2-hop reach in its own bank's view and in the
        shared view. Depends only on transactions, so it is cached per simulation."""
        out = pd.DataFrame(index=pd.Index(self.account_ids, name="account_id"))
        direct_s, reach_s = self._reach(self._adjacency_matrix(), np.arange(self.n))
        out["shared_counterparties"] = direct_s
        out["shared_reach_2hop"] = reach_s
        out["single_bank_counterparties"] = 0
        out["single_bank_reach_2hop"] = 0
        for bank in sorted(set(self.banks)):
            rows = np.flatnonzero(self.banks == bank)
            direct_b, reach_b = self._reach(self._adjacency_matrix(self.visible_mask(bank)), rows)
            out.iloc[rows, out.columns.get_loc("single_bank_counterparties")] = direct_b
            out.iloc[rows, out.columns.get_loc("single_bank_reach_2hop")] = reach_b
        out["additional_reach_2hop"] = out["shared_reach_2hop"] - out["single_bank_reach_2hop"]
        return out

    # ---------------------------------------------------------------- neighbourhoods
    def bfs(self, center: int, depth: int, pair_mask: np.ndarray | None = None,
            allowed: set | None = None) -> dict[int, int]:
        """Hop distance (direction ignored) from center, up to depth, using only pairs in
        pair_mask and nodes in allowed (when given)."""
        hops = {center: 0}
        frontier = [center]
        for hop in range(1, depth + 1):
            nxt = []
            for u in frontier:
                lo, hi = self.indptr[u], self.indptr[u + 1]
                for v, p in zip(self.nbr[lo:hi], self.nbr_pair[lo:hi]):
                    v = int(v)
                    if v in hops or (pair_mask is not None and not pair_mask[p]):
                        continue
                    if allowed is not None and v not in allowed:
                        continue
                    hops[v] = hop
                    nxt.append(v)
            frontier = nxt
            if not frontier:
                break
        return hops

    def pairs_among(self, nodes: set, pair_mask: np.ndarray | None = None) -> set[int]:
        found = set()
        for u in nodes:
            lo, hi = self.indptr[u], self.indptr[u + 1]
            for v, p in zip(self.nbr[lo:hi], self.nbr_pair[lo:hi]):
                if int(v) in nodes and (pair_mask is None or pair_mask[p]):
                    found.add(int(p))
        return found


@dataclass
class NeighbourhoodComparison:
    center: int
    bank_id: str
    depth: int
    shared_hops: dict[int, int]  # full, untruncated
    single_hops: dict[int, int]  # full, untruncated
    shared_pairs: set[int]
    single_pairs: set[int]
    right_nodes: list[int]  # shown in the shared graph, ranked
    left_hops: dict[int, int]  # shown in the single-bank graph, with hops inside it
    right_pairs: list[int]
    left_pairs: list[int]
    nodes_truncated: bool
    edges_truncated: bool


def compare_neighbourhoods(g: SimulationGraph, center: int, depth: int, max_nodes: int,
                           max_edges: int) -> NeighbourhoodComparison:
    bank = g.banks[center]
    visible = g.visible_mask(bank)
    shared_hops = g.bfs(center, depth)
    single_hops = g.bfs(center, depth, pair_mask=visible)
    shared_pairs = g.pairs_among(set(shared_hops))
    single_pairs = g.pairs_among(set(single_hops), pair_mask=visible)

    # Connection strength of each node to the previous ring (shared view), for ranking.
    strength: dict[int, int] = {}
    for p in shared_pairs:
        u, v = int(g.src[p]), int(g.dst[p])
        hu, hv = shared_hops[u], shared_hops[v]
        if hu != hv:
            outer = u if hu > hv else v
            strength[outer] = strength.get(outer, 0) + int(g.total_amount[p])

    # One neutral ranking for both graphs: closest ring first, then the strongest link to
    # the previous ring. Visibility is deliberately NOT a ranking criterion.
    ranked = sorted(shared_hops, key=lambda n: (shared_hops[n], -strength.get(n, 0), g.node_ids[n]))
    right_nodes = ranked[:max_nodes]
    right_set = set(right_nodes)
    # Single-bank graph: bank-visible nodes among the shown ones, reachable from the
    # centre through bank-visible pairs between shown nodes.
    left_hops = g.bfs(center, depth, pair_mask=visible, allowed=right_set & set(single_hops))

    candidates = [p for p in shared_pairs if int(g.src[p]) in right_set and int(g.dst[p]) in right_set]
    candidates.sort(key=lambda p: (
        center not in (int(g.src[p]), int(g.dst[p])),
        max(shared_hops[int(g.src[p])], shared_hops[int(g.dst[p])]),
        -int(g.total_amount[p]),
        edge_id(g.node_ids[g.src[p]], g.node_ids[g.dst[p]]),
    ))
    right_pairs = candidates[:max_edges]
    left_pairs = [p for p in right_pairs
                  if visible[p] and int(g.src[p]) in left_hops and int(g.dst[p]) in left_hops]
    return NeighbourhoodComparison(
        center=center, bank_id=bank, depth=depth, shared_hops=shared_hops, single_hops=single_hops,
        shared_pairs=shared_pairs, single_pairs=single_pairs, right_nodes=right_nodes, left_hops=left_hops,
        right_pairs=right_pairs, left_pairs=left_pairs,
        nodes_truncated=len(shared_hops) > len(right_nodes),
        edges_truncated=len(candidates) > len(right_pairs),
    )


def node_status(nc: NeighbourhoodComparison, n: int) -> str:
    """common: shown in both graphs. new: outside the bank's full neighbourhood.
    limit_affected: inside the bank's full neighbourhood, hidden only by the limits."""
    if n in nc.left_hops:
        return "common"
    return "limit_affected" if n in nc.single_hops else "new"


def edge_status(nc: NeighbourhoodComparison, p: int, visible: np.ndarray, left: set[int]) -> str:
    """common / limit_affected (not new) / bank_visible_newly_linked / shared_only (new).
    bank_visible_newly_linked: the bank holds these transfers, but they reach this
    account's neighbourhood only through transfers the bank cannot see."""
    if p in left:
        return "common"
    if p in nc.single_pairs:
        return "limit_affected"
    return "bank_visible_newly_linked" if visible[p] else "shared_only"


# ---------------------------------------------------------------- database loading
def _load_graph(db: Session, simulation_id: str) -> SimulationGraph:
    accounts = pd.DataFrame(
        db.execute(
            select(Account.account_id, Account.pseudonymous_id, Account.bank_id, Account.account_type)
            .where(Account.simulation_id == simulation_id)
        ).all(),
        columns=["account_id", "pseudonymous_id", "bank_id", "account_type"],
    )
    pairs = pd.DataFrame(
        db.execute(
            select(
                Transaction.sender_account_id,
                Transaction.receiver_account_id,
                func.sum(Transaction.amount),
                func.count(),
                func.min(Transaction.timestamp),
                func.max(Transaction.timestamp),
                func.max(cast(Transaction.is_cross_bank, Integer)),
            )
            .where(Transaction.simulation_id == simulation_id)
            .group_by(Transaction.sender_account_id, Transaction.receiver_account_id)
        ).all(),
        columns=["sender", "receiver", "total_amount", "transaction_count", "first_timestamp",
                 "last_timestamp", "cross_bank"],
    )
    pairs["cross_bank"] = pairs["cross_bank"].astype(bool)
    return SimulationGraph.from_frames(simulation_id, accounts, pairs)


def simulation_graph(db: Session, simulation_id: str) -> SimulationGraph:
    """Cached per simulation: a simulation's transactions never change after creation."""
    return comparison_cache.get_or_compute(("graph", simulation_id), lambda: _load_graph(db, simulation_id))


def reach_table(db: Session, simulation_id: str) -> pd.DataFrame:
    return comparison_cache.get_or_compute(
        ("reach", simulation_id), lambda: simulation_graph(db, simulation_id).reach_table()
    )
