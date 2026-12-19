"""Planted mule scenarios (synthetic, fictional parameters only).

Every scenario creates real transactions between real accounts in the dataset, and
records which accounts took part in the hidden ground truth:

GAT  Gather and Transfer       many victims pay several mules, who forward to a collector
DMR  Dormant Reactivation      a long-idle account wakes up, takes inflows, passes them on
RBF  Rapid Burst Fan-out       one large inflow is split to many accounts within minutes
CAL  Circular Asset Layering   funds loop around a cycle of accounts across banks
AEV  Abnormal Event Velocity   a burst of rapid small transfers on one shared device
CBL  Cross-Bank Layering       funds hop along a chain, each hop at a different bank

Victims are ordinary legitimate individuals. Mules also carry ordinary background
activity (generated with the legitimate patterns), so the two overlap.
"""

from dataclasses import dataclass, field
from datetime import timedelta

import numpy as np

from app.generator.transaction_generator import (
    DAY,
    HOUR,
    PRIORITY_PATTERN,
    GenContext,
    GenerationConfigError,
    PlannedTx,
)

PATTERN_ORDER = ("GAT", "DMR", "RBF", "CAL", "AEV", "CBL")
MIN_RING = {"GAT": 4, "DMR": 3, "RBF": 5, "CAL": 3, "AEV": 2, "CBL": 3}
MAX_RING = {"GAT": 8, "DMR": 4, "RBF": 10, "CAL": 5, "AEV": 4, "CBL": 6}
WEIGHT = {"GAT": 0.22, "DMR": 0.12, "RBF": 0.18, "CAL": 0.16, "AEV": 0.12, "CBL": 0.20}
MINUTE = 60


def allocate_mules(mule_count: int, enabled: list[str]) -> dict[str, int]:
    """How many mule accounts each enabled pattern gets."""
    enabled = [p for p in PATTERN_ORDER if p in enabled]
    if mule_count == 0:
        if enabled:
            raise GenerationConfigError(
                "mule_percentage gives 0 mule accounts but patterns are enabled; "
                "raise mule_percentage or send an empty enabled_patterns list"
            )
        return {}
    if not enabled:
        raise GenerationConfigError("mule_percentage > 0 needs at least one enabled pattern")
    minimum = sum(MIN_RING[p] for p in enabled)
    if mule_count < minimum:
        raise GenerationConfigError(
            f"{mule_count} mule accounts are too few: the enabled patterns need at least "
            f"{minimum}. Raise account_count or mule_percentage, or enable fewer patterns"
        )
    spare = mule_count - minimum
    total_weight = sum(WEIGHT[p] for p in enabled)
    raw = {p: spare * WEIGHT[p] / total_weight for p in enabled}
    extra = {p: int(raw[p]) for p in enabled}
    leftover = spare - sum(extra.values())
    for p in sorted(enabled, key=lambda p: raw[p] - extra[p], reverse=True)[:leftover]:
        extra[p] += 1
    return {p: MIN_RING[p] + extra[p] for p in enabled}


def split_rings(rng: np.random.Generator, budget: int, low: int, high: int) -> list[int]:
    sizes: list[int] = []
    left = budget
    while left > 0:
        if left < low:
            sizes[-1] += left
            break
        size = min(int(rng.integers(low, high + 1)), left)
        sizes.append(size)
        left -= size
    return sizes


@dataclass
class _Planner:
    ctx: GenContext
    victims: list[int]
    merchants: list[int]
    gat_collectors: list[int] = field(default_factory=list)

    @property
    def rng(self) -> np.random.Generator:
        return self.ctx.rng

    def start_time(self, margin_days: int = 14) -> float:
        return float(self.rng.uniform(2 * DAY, self.ctx.period_seconds - margin_days * DAY))

    def random_bank(self) -> str:
        return self.ctx.banks[int(self.rng.integers(len(self.ctx.banks)))].bank_id

    def set_random_banks(self, members: list[int]) -> None:
        for m in members:
            self.ctx.accounts[m].bank_id = self.random_bank()

    def set_chain_banks(self, members: list[int]) -> None:
        """Consecutive members sit at different banks."""
        order = [self.ctx.banks[i].bank_id for i in self.rng.permutation(len(self.ctx.banks))]
        for i, m in enumerate(members):
            self.ctx.accounts[m].bank_id = order[i % len(order)]

    def pick_victims(self, n: int) -> list[int]:
        replace = len(self.victims) < n
        return [int(v) for v in self.rng.choice(self.victims, size=n, replace=replace)]

    def city(self) -> str:
        return self.ctx.cities[int(self.rng.integers(len(self.ctx.cities)))]

    def pay(self, t: float, sender: int, receiver: int, **kw) -> PlannedTx:
        return self.ctx.tx(t, sender, receiver, priority=PRIORITY_PATTERN, kind="pattern", **kw)

    def cash_out(self, t: float, mule: int, **kw) -> PlannedTx:
        merchant = int(self.rng.choice(self.merchants))
        return self.pay(t, mule, merchant, fraction=float(self.rng.uniform(0.8, 0.95)), **kw)

    def record(self, members: list[int], pattern: str, ring_id: str) -> None:
        self.ctx.truth.extend((m, pattern, ring_id) for m in members)


def _gather_and_transfer(p: _Planner, members: list[int], ring_id: str) -> list[PlannedTx]:
    rng = p.rng
    gatherers, collector = members[:-1], members[-1]
    p.set_random_banks(members)
    devices = [p.ctx.new_device() for _ in range(2)]
    location = p.city()
    t0 = p.start_time()
    events: list[PlannedTx] = []
    for cycle in range(2):
        base = t0 + cycle * float(rng.uniform(3, 6)) * DAY
        forward_times = []
        for g in gatherers:
            victims = p.pick_victims(int(rng.integers(4, 9)))
            times = np.sort(base + rng.uniform(0, 36 * HOUR, len(victims)))
            for v, t in zip(victims, times):
                events.append(p.pay(t, v, g, amount=p.ctx.rupees(3_000, 30_000)))
            t_forward = float(times[-1]) + float(rng.uniform(1, 10)) * HOUR
            events.append(
                p.pay(
                    t_forward,
                    g,
                    collector,
                    fraction=float(rng.uniform(0.85, 0.95)),
                    device=devices[int(rng.integers(2))],
                    location=location,
                )
            )
            forward_times.append(t_forward)
        t_cash = max(forward_times) + float(rng.uniform(2, 12)) * HOUR
        events.append(p.cash_out(t_cash, collector, device=devices[0], location=location))
    p.gat_collectors.append(collector)
    p.record(members, "GAT", ring_id)
    return events


def _dormant_reactivation(p: _Planner, members: list[int], ring_id: str) -> list[PlannedTx]:
    rng, ctx = p.rng, p.ctx
    dormant, receivers = members[0], members[1:]
    p.set_random_banks(members)
    account = ctx.accounts[dormant]
    account.created_at = ctx.period_start - timedelta(days=float(rng.uniform(400, 2000)))
    account.opening_balance = ctx.rupees(200, 3_000)
    t_react = min(
        float(rng.uniform(0.45, 0.75)) * ctx.period_seconds, ctx.period_seconds - 10 * DAY
    )
    ctx.wake_time[dormant] = int(t_react)  # no background activity before this
    device, location = ctx.new_device(), p.city()
    events: list[PlannedTx] = []
    victims = p.pick_victims(int(rng.integers(4, 9)))
    times = np.sort(t_react + rng.uniform(0, 20 * HOUR, len(victims)))
    for v, t in zip(victims, times):
        events.append(p.pay(t, v, dormant, amount=ctx.rupees(10_000, 50_000)))
    t = float(times[-1]) + float(rng.uniform(1, 6)) * HOUR
    ring_device = ctx.new_device()
    for j, r in enumerate(receivers):
        t += float(rng.uniform(10, 40)) * MINUTE
        share = 0.95 / (len(receivers) - j)
        events.append(p.pay(t, dormant, r, fraction=share, device=device, location=location))
        t_cash = t + float(rng.uniform(2, 10)) * HOUR
        events.append(p.cash_out(t_cash, r, device=ring_device))
    p.record(members, "DMR", ring_id)
    return events


def _rapid_burst_fanout(p: _Planner, members: list[int], ring_id: str) -> list[PlannedTx]:
    rng, ctx = p.rng, p.ctx
    hub, recipients = members[0], members[1:]
    p.set_random_banks(members)
    device, location = ctx.new_device(), p.city()
    t0 = p.start_time()
    events: list[PlannedTx] = []
    funders = [v for v in p.victims if ctx.accounts[v].opening_balance >= 100_000 * 100]
    funders = funders or p.victims
    t = t0
    for v in rng.choice(funders, size=int(rng.integers(1, 3)), replace=False):
        t += float(rng.uniform(5, 60)) * MINUTE
        events.append(p.pay(t, int(v), hub, amount=ctx.rupees(80_000, 300_000)))
    t += float(rng.uniform(15, 90)) * MINUTE
    # A few innocent accounts also receive part of the burst (overlap with legit data).
    bystanders = [b for b in p.pick_victims(int(rng.integers(0, 4))) if b != hub]
    targets = recipients + bystanders
    targets = [targets[i] for i in rng.permutation(len(targets))]
    for i, r in enumerate(targets):
        t_send = t + i * float(rng.uniform(1, 5)) * MINUTE
        share = 0.92 / (len(targets) - i)
        events.append(p.pay(t_send, hub, r, fraction=share, device=device, location=location))
        if r in recipients:
            events.append(p.cash_out(t_send + float(rng.uniform(1, 24)) * HOUR, r))
    p.record(members, "RBF", ring_id)
    return events


def _circular_layering(p: _Planner, members: list[int], ring_id: str) -> list[PlannedTx]:
    rng, ctx = p.rng, p.ctx
    p.set_chain_banks(members)
    nodes = list(members)
    # Sometimes a GAT collector is also part of a cycle: one account, two patterns.
    if p.gat_collectors and rng.random() < 0.5:
        extra = int(rng.choice(p.gat_collectors))
        nodes.insert(int(rng.integers(1, len(nodes) + 1)), extra)
        p.record([extra], "CAL", ring_id)
    t = p.start_time()
    events: list[PlannedTx] = []
    for v in p.pick_victims(int(rng.integers(2, 5))):
        t += float(rng.uniform(0.5, 4)) * HOUR
        events.append(p.pay(t, v, nodes[0], amount=ctx.rupees(20_000, 80_000)))
    for _ in range(int(rng.integers(2, 4))):
        for i, node in enumerate(nodes):
            t += float(rng.uniform(1, 8)) * HOUR
            nxt = nodes[(i + 1) % len(nodes)]
            events.append(p.pay(t, node, nxt, fraction=float(rng.uniform(0.92, 0.98))))
    events.append(p.cash_out(t + float(rng.uniform(2, 12)) * HOUR, nodes[0]))
    p.record(members, "CAL", ring_id)
    return events


def _abnormal_velocity(p: _Planner, members: list[int], ring_id: str) -> list[PlannedTx]:
    rng, ctx = p.rng, p.ctx
    p.set_random_banks(members)
    device = ctx.new_device()  # one device drives every member account
    locations = [p.city() for _ in range(3)]  # implausibly many places in hours
    t0 = p.start_time()
    times = np.sort(t0 + rng.uniform(0, 6 * HOUR, int(rng.integers(20, 41))))
    events: list[PlannedTx] = []
    for j, t in enumerate(times):
        member = int(rng.choice(members))
        roll = rng.random()
        if j < 3 or roll < 0.4:
            victim = p.pick_victims(1)[0]
            events.append(p.pay(t, victim, member, amount=ctx.rupees(500, 5_000)))
            continue
        kw = {"device": device, "location": locations[j % 3]}
        others = [m for m in members if m != member]
        if roll < 0.8 and others:
            target = int(rng.choice(others))
            events.append(p.pay(t, member, target, fraction=float(rng.uniform(0.3, 0.6)), **kw))
        else:
            merchant = int(rng.choice(p.merchants))
            events.append(p.pay(t, member, merchant, fraction=float(rng.uniform(0.3, 0.5)), **kw))
    p.record(members, "AEV", ring_id)
    return events


def _cross_bank_layering(p: _Planner, members: list[int], ring_id: str) -> list[PlannedTx]:
    rng, ctx = p.rng, p.ctx
    p.set_chain_banks(members)
    t0 = p.start_time()
    events: list[PlannedTx] = []
    for wave in range(2):
        t = t0 + wave * float(rng.uniform(3, 7)) * DAY
        victims = p.pick_victims(int(rng.integers(3, 7)))
        times = np.sort(t + rng.uniform(0, 24 * HOUR, len(victims)))
        for v, tv in zip(victims, times):
            events.append(p.pay(tv, v, members[0], amount=ctx.rupees(10_000, 60_000)))
        t = float(times[-1])
        for i in range(len(members) - 1):
            t += float(rng.uniform(1, 6)) * HOUR
            hop = float(rng.uniform(0.9, 0.97))
            events.append(p.pay(t, members[i], members[i + 1], fraction=hop))
        events.append(p.cash_out(t + float(rng.uniform(1, 6)) * HOUR, members[-1]))
    p.record(members, "CBL", ring_id)
    return events


BUILDERS = {
    "GAT": _gather_and_transfer,
    "DMR": _dormant_reactivation,
    "RBF": _rapid_burst_fanout,
    "CAL": _circular_layering,
    "AEV": _abnormal_velocity,
    "CBL": _cross_bank_layering,
}


def plan_mule_patterns(
    ctx: GenContext, enabled: list[str], victims: list[int], merchants: list[int]
) -> list[PlannedTx]:
    mules = ctx.by_role("mule")
    budgets = allocate_mules(len(mules), enabled)
    planner = _Planner(ctx=ctx, victims=victims, merchants=merchants)
    queue = list(mules)
    events: list[PlannedTx] = []
    for pattern in PATTERN_ORDER:
        if pattern not in budgets:
            continue
        sizes = split_rings(ctx.rng, budgets[pattern], MIN_RING[pattern], MAX_RING[pattern])
        for n, size in enumerate(sizes, start=1):
            members = [queue.pop() for _ in range(size)]
            events += BUILDERS[pattern](planner, members, f"{pattern}-{n:02d}")
    return events
