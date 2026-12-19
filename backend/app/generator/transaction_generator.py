"""Core transaction machinery shared by the legitimate and mule pattern generators.

Patterns first produce *planned* transactions. A chronological ledger then executes
them against account balances:

- an amount can be fixed, or a fraction of the sender's balance at that moment
  (used for "forward most of what arrived" behaviour);
- an amount is capped at the sender's balance, so no balance ever goes negative;
- a transaction whose sender has less than the minimum amount is dropped.

finalize_transaction_count() then tops up dropped transactions from a spare pool of
legitimate ones until the exact requested count is reached.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta

import numpy as np

from app.generator.account_generator import RUPEE, AccountSpec, BankSpec, new_device

HOUR = 3600
DAY = 86_400
MIN_AMOUNT = 1 * RUPEE

PRIORITY_PATTERN = 0  # planted mule behaviour: always kept if feasible
PRIORITY_STRUCTURAL = 1  # salaries, settlements, recurring bills, remittances, hard negatives
PRIORITY_FILLER = 2  # everyday spending and transfers, trimmed to hit the exact count

MAX_FINALIZE_ROUNDS = 40


class GenerationConfigError(ValueError):
    """The requested configuration cannot be generated."""


@dataclass(slots=True)
class PlannedTx:
    t: int  # seconds since period start
    sender: int  # account index
    receiver: int
    amount: int = 0  # paise, used when fraction is None
    fraction: float | None = None  # share of the sender's balance at execution time
    priority: int = PRIORITY_FILLER
    kind: str = "p2p"
    device: str | None = None
    location: str | None = None
    seq: int = 0


@dataclass
class GenContext:
    rng: np.random.Generator
    accounts: list[AccountSpec]
    banks: list[BankSpec]
    cities: list[str]
    period_start: datetime
    simulation_days: int
    seq: int = 0
    # account index -> first second it may transact (dormant accounts)
    wake_time: dict[int, int] = field(default_factory=dict)
    # (account index, pattern code, ring id): the hidden truth
    truth: list[tuple[int, str, str]] = field(default_factory=list)
    # hard-negative category -> account indices (internal diagnostics only)
    hard_negatives: dict[str, set[int]] = field(default_factory=dict)

    @property
    def period_seconds(self) -> int:
        return self.simulation_days * DAY

    def by_role(self, role: str) -> list[int]:
        return [a.index for a in self.accounts if a.role == role]

    def tx(self, t: float, sender: int, receiver: int, **kwargs) -> PlannedTx:
        if sender == receiver:
            raise ValueError("self-transfer planned")
        self.seq += 1
        return PlannedTx(t=int(t), sender=sender, receiver=receiver, seq=self.seq, **kwargs)

    def rupees(self, low: float, high: float) -> int:
        return int(round(float(self.rng.uniform(low, high)) * RUPEE))

    def lognormal_rupees(self, median: float, sigma: float, low: float, high: float) -> int:
        value = float(np.clip(self.rng.lognormal(np.log(median), sigma), low, high))
        return int(round(value * RUPEE))

    def daytime(self, day: int) -> int:
        """A second within the given day, weighted towards waking hours."""
        hour = int(self.rng.choice(24, p=_HOUR_WEIGHTS))
        return day * DAY + hour * HOUR + int(self.rng.integers(0, HOUR))

    def new_device(self) -> str:
        return new_device(self.rng)

    def mark(self, category: str, *indices: int) -> None:
        self.hard_negatives.setdefault(category, set()).update(indices)


_raw_hours = np.array(
    [1, 0.5, 0.3, 0.3, 0.4, 0.8, 2, 4, 6, 7, 8, 8, 8, 8, 7, 7, 7, 8, 9, 9, 8, 6, 4, 2],
    dtype=float,
)
_HOUR_WEIGHTS = _raw_hours / _raw_hours.sum()


def run_ledger(events: list[PlannedTx], opening: list[int]):
    """Execute planned transactions in time order. Returns (kept, dropped, balances)."""
    balances = list(opening)
    kept: list[tuple[PlannedTx, int]] = []
    dropped: list[PlannedTx] = []
    for event in sorted(events, key=lambda e: (e.t, e.seq)):
        available = balances[event.sender]
        if event.fraction is not None:
            amount = int(available * event.fraction)
        else:
            amount = event.amount
        amount = min(amount, available)
        if amount < MIN_AMOUNT:
            dropped.append(event)
            continue
        balances[event.sender] -= amount
        balances[event.receiver] += amount
        kept.append((event, amount))
    return kept, dropped, balances


def finalize_transaction_count(
    pattern_events: list[PlannedTx],
    legit_pool: list[PlannedTx],
    target: int,
    opening: list[int],
):
    """Pick legitimate transactions from the pool (in pool order) so that exactly
    `target` transactions survive the ledger."""
    needed = target - len(pattern_events)
    if needed < 0:
        raise GenerationConfigError(
            f"transaction_count={target} is smaller than the {len(pattern_events)} "
            "transactions the enabled mule patterns need"
        )
    if len(legit_pool) < needed:
        raise GenerationConfigError("not enough legitimate transactions could be planned")

    chosen = legit_pool[:needed]
    next_index = needed
    planted = list(pattern_events)
    for _ in range(MAX_FINALIZE_ROUNDS):
        kept, dropped, balances = run_ledger(planted + chosen, opening)
        shortfall = target - len(kept)
        if shortfall == 0:
            return kept, balances
        dropped_ids = {id(e) for e in dropped}
        planted = [e for e in planted if id(e) not in dropped_ids]
        chosen = [e for e in chosen if id(e) not in dropped_ids]
        top_up = legit_pool[next_index : next_index + shortfall]
        if len(top_up) < shortfall:
            break
        chosen += top_up
        next_index += shortfall
    raise GenerationConfigError(
        "could not reach the exact transaction_count with consistent balances; "
        "try more accounts or fewer transactions"
    )


def choose_channel(rng: np.random.Generator, kind: str, amount: int) -> str:
    if amount >= 200_000 * RUPEE:
        return "RTGS"
    if kind in ("expense", "recurring", "burst"):
        return "CARD" if rng.random() < 0.45 else "UPI"
    if kind in ("salary", "settlement", "supplier", "income"):
        return "NEFT"
    if kind == "remittance":
        return "IMPS" if rng.random() < 0.6 else "NEFT"
    if kind == "pattern":
        return "IMPS" if rng.random() < 0.55 else "UPI"
    return "UPI" if amount <= 100_000 * RUPEE else "IMPS"


def to_timestamp(period_start: datetime, t: int) -> datetime:
    return period_start + timedelta(seconds=t)
