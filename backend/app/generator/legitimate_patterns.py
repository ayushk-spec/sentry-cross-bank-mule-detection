"""Legitimate behaviour, including hard negatives that look like mule activity.

Structural (kept first when trimming to the transaction count):
- salaries paid in bulk by payroll accounts on a fixed payday  (hard negative: fan-out burst)
- weekly merchant settlements of most of the balance        (hard negative: gather and transfer)
- monthly recurring bills from individuals to merchants
- remittance accounts relaying money between familiar people across banks
                                                             (hard negative: cross-bank relay)
- friends passing money around a small circle               (hard negative: cycle)
- shopping bursts on a single day                           (hard negative: high velocity)
- individuals idle for weeks, then reactivated              (hard negative: dormant reactivation)

Filler: everyday card/UPI spending, person-to-person transfers, occasional large payments
and merchant-to-supplier payments, spread unevenly across accounts.
"""

from datetime import timedelta

import numpy as np

from app.generator.account_generator import RUPEE
from app.generator.transaction_generator import (
    DAY,
    HOUR,
    PRIORITY_FILLER,
    PRIORITY_STRUCTURAL,
    GenContext,
    PlannedTx,
)


def _weights(rng: np.random.Generator, n: int, shape: float) -> np.ndarray:
    w = rng.pareto(shape, n) + 1
    return w / w.sum()


def _days_matching(ctx: GenContext, predicate) -> list[int]:
    return [
        d
        for d in range(ctx.simulation_days)
        if predicate(ctx.period_start + timedelta(days=d))
    ]


def choose_dormant_individuals(ctx: GenContext, individuals: list[int]) -> list[int]:
    n = max(1, round(0.02 * len(individuals)))
    chosen = [int(i) for i in ctx.rng.choice(individuals, size=n, replace=False)]
    for i in chosen:
        ctx.wake_time[i] = int(float(ctx.rng.uniform(0.3, 0.7)) * ctx.period_seconds)
    ctx.mark("legit_dormant_reactivation", *chosen)
    return chosen


def plan_structural(
    ctx: GenContext,
    individuals: list[int],
    mules: list[int],
    dormant: list[int],
    merchant_weights: np.ndarray,
) -> list[PlannedTx]:
    rng = ctx.rng
    merchants = ctx.by_role("merchant")
    payrolls = ctx.by_role("payroll")
    remittances = ctx.by_role("remittance")
    persons = individuals + mules
    mule_set = set(mules)
    events: list[PlannedTx] = []

    def add(t, s, r, **kw):
        events.append(ctx.tx(t, s, r, priority=PRIORITY_STRUCTURAL, **kw))

    # Salaries: bulk disbursement within ~2 hours on each employer's payday.
    employer_weights = _weights(rng, len(payrolls), 1.5)
    staff: dict[int, list[int]] = {p: [] for p in payrolls}
    salary: dict[int, int] = {}
    for person in persons:
        if rng.random() < (0.4 if person in mule_set else 0.65):
            employer = payrolls[int(rng.choice(len(payrolls), p=employer_weights))]
            staff[employer].append(person)
            salary[person] = ctx.lognormal_rupees(35_000, 0.6, 8_000, 300_000)
    months = ctx.simulation_days / 30
    for employer, members in staff.items():
        monthly = sum(salary[m] for m in members)
        ctx.accounts[employer].opening_balance = (
            int(monthly * (months + float(rng.uniform(0.5, 1.5)))) + 200_000 * RUPEE
        )
        if not members:
            continue
        payday = int(rng.integers(1, 6))
        start_hour = float(rng.uniform(9, 11))
        for d in _days_matching(ctx, lambda dt: dt.day == payday):
            for m in members:
                t = d * DAY + (start_hour + float(rng.uniform(0, 2))) * HOUR
                amount = int(salary[m] * (1 + float(rng.normal(0, 0.01))))
                add(t, employer, m, amount=amount, kind="salary")
        if len(members) >= 10:
            ctx.mark("payroll_bulk_fanout", employer)

    # Other monthly income (self-employed, pensions, rent) for people without a salary.
    for person in persons:
        if person in salary:
            continue
        payer = merchants[int(rng.integers(len(merchants)))]
        day_of_month = int(rng.integers(1, 29))
        base = ctx.lognormal_rupees(22_000, 0.6, 5_000, 150_000)
        for d in _days_matching(ctx, lambda dt: dt.day == day_of_month):
            amount = int(base * float(rng.uniform(0.8, 1.2)))
            add(ctx.daytime(d), payer, person, amount=amount, kind="income")

    # Merchant settlements: most of the balance, weekly, to a corporate (payroll) account.
    for m in merchants:
        target = payrolls[int(rng.integers(len(payrolls)))]
        weekday = int(rng.integers(7))
        hour = float(rng.uniform(18, 21))
        for d in _days_matching(ctx, lambda dt: dt.weekday() == weekday):
            t = d * DAY + hour * HOUR + float(rng.uniform(0, 1800))
            add(t, m, target, fraction=float(rng.uniform(0.6, 0.9)), kind="settlement")
        ctx.mark("merchant_gather_and_settle", m)

    # Recurring monthly bills.
    for person in persons:
        n_bills = int(rng.integers(0, 3)) if person in mule_set else int(rng.integers(1, 4))
        for _ in range(n_bills):
            biller = merchants[int(rng.choice(len(merchants), p=merchant_weights))]
            day_of_month = int(rng.integers(1, 29))
            amount = ctx.rupees(199, 4_999)
            for d in _days_matching(ctx, lambda dt: dt.day == day_of_month):
                add(ctx.daytime(d), person, biller, amount=amount, kind="recurring")

    # Remittance relays between familiar people, mostly across banks.
    for r in remittances:
        r_bank = ctx.accounts[r].bank_id
        other_bank = [i for i in individuals if ctx.accounts[i].bank_id != r_bank] or individuals

        def familiar(n):
            pool = other_bank if rng.random() < 0.7 else individuals
            return [int(x) for x in rng.choice(pool, size=min(n, len(pool)), replace=False)]

        for receiver in familiar(int(rng.integers(3, 9))):
            interval = float(rng.uniform(7, 21)) * DAY
            t = float(rng.uniform(0, interval))
            while t < ctx.period_seconds:
                amount = ctx.lognormal_rupees(8_000, 0.7, 1_000, 100_000)
                add(t, r, receiver, amount=amount, kind="remittance")
                t += interval * float(rng.uniform(0.85, 1.15))
        for sender in familiar(int(rng.integers(2, 6))):
            interval = float(rng.uniform(10, 30)) * DAY
            t = float(rng.uniform(0, interval))
            while t < ctx.period_seconds:
                amount = ctx.lognormal_rupees(25_000, 0.6, 3_000, 200_000)
                add(t, sender, r, amount=amount, kind="remittance")
                t += interval * float(rng.uniform(0.85, 1.15))
        ctx.mark("remittance_cross_bank_relay", r)

    # Friends passing money around a small circle.
    for _ in range(max(1, round(0.03 * len(individuals) / 3.5))):
        size = min(int(rng.integers(3, 5)), len(individuals))
        circle = [int(x) for x in rng.choice(individuals, size=size, replace=False)]
        for _ in range(int(rng.integers(2, 5))):
            t = float(ctx.daytime(int(rng.integers(ctx.simulation_days - 1))))
            amount = ctx.rupees(200, 2_000)
            for i, member in enumerate(circle):
                t += float(rng.uniform(0.5, 6)) * HOUR
                add(t, member, circle[(i + 1) % size], amount=amount, kind="circle")
        ctx.mark("friend_payment_cycle", *circle)

    # Shopping bursts: many purchases within a few hours on one day.
    shoppers = rng.choice(individuals, size=max(1, round(0.03 * len(individuals))), replace=False)
    for person in shoppers:
        t0 = int(rng.integers(ctx.simulation_days)) * DAY + float(rng.uniform(10, 18)) * HOUR
        for _ in range(int(rng.integers(10, 21))):
            merchant = merchants[int(rng.choice(len(merchants), p=merchant_weights))]
            t = t0 + float(rng.uniform(0, 4)) * HOUR
            amount = ctx.lognormal_rupees(1_500, 0.8, 100, 40_000)
            add(t, int(person), merchant, amount=amount, kind="burst")
        ctx.mark("shopping_burst", int(person))

    # Legitimate dormant accounts: a funding transfer at wake-up, normal activity afterwards.
    for person in dormant:
        funder = remittances[int(rng.integers(len(remittances)))]
        t = ctx.wake_time[person] + float(rng.uniform(0, 4)) * HOUR
        add(t, funder, person, amount=ctx.rupees(20_000, 100_000), kind="reactivation")

    return events


def plan_filler(
    ctx: GenContext,
    individuals: list[int],
    mules: list[int],
    merchant_weights: np.ndarray,
    count: int,
) -> list[PlannedTx]:
    rng = ctx.rng
    merchants = ctx.by_role("merchant")
    persons = individuals + mules
    activity = rng.lognormal(0, 1, len(persons))
    activity[len(individuals) :] *= 0.5  # mules keep a thinner cover story
    activity /= activity.sum()
    by_bank: dict[str, list[int]] = {}
    for p in persons:
        by_bank.setdefault(ctx.accounts[p].bank_id, []).append(p)

    senders = rng.choice(persons, size=count, p=activity)
    categories = rng.choice(4, size=count, p=[0.67, 0.26, 0.04, 0.03])
    days = rng.integers(0, ctx.simulation_days, size=count)
    merchant_picks = rng.choice(merchants, size=count, p=merchant_weights)

    events: list[PlannedTx] = []
    for i in range(count):
        sender, category = int(senders[i]), int(categories[i])
        t = ctx.daytime(int(days[i]))
        if category == 0:
            receiver = int(merchant_picks[i])
            amount, kind = ctx.lognormal_rupees(600, 1.0, 20, 50_000), "expense"
        elif category == 1:
            same_bank = by_bank[ctx.accounts[sender].bank_id]
            pool = same_bank if rng.random() < 0.6 and len(same_bank) > 1 else persons
            receiver = sender
            while receiver == sender:
                receiver = int(pool[int(rng.integers(len(pool)))])
            amount, kind = ctx.lognormal_rupees(1_500, 1.0, 50, 100_000), "p2p"
        elif category == 2:
            receiver = sender
            while receiver == sender:
                receiver = int(rng.choice(persons)) if rng.random() < 0.6 else int(merchant_picks[i])
            amount, kind = ctx.rupees(10_000, 80_000), "large"
        else:
            if len(merchants) < 2:
                continue
            sender = int(merchant_picks[i])
            receiver = sender
            while receiver == sender:
                receiver = int(merchants[int(rng.integers(len(merchants)))])
            amount, kind = ctx.rupees(5_000, 100_000), "supplier"
        events.append(ctx.tx(t, sender, receiver, amount=amount, priority=PRIORITY_FILLER, kind=kind))
    return events


def drop_before_wake(ctx: GenContext, events: list[PlannedTx]) -> list[PlannedTx]:
    """Remove activity of dormant accounts before they wake up."""
    wake = ctx.wake_time
    return [
        e
        for e in events
        if e.t >= wake.get(e.sender, 0) and e.t >= wake.get(e.receiver, 0)
    ]
