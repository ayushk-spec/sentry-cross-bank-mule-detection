"""Builds one complete synthetic dataset in memory. Pure function of the configuration,
the reference date and the pseudonym secret: no database access, no system clock."""

import math
from dataclasses import dataclass
from datetime import datetime, timedelta

import numpy as np
from faker import Faker

from app.core.config import CURRENCY
from app.core.security import pseudonymize
from app.generator.account_generator import make_accounts, make_banks, split_account_counts
from app.generator.legitimate_patterns import (
    choose_dormant_individuals,
    drop_before_wake,
    plan_filler,
    plan_structural,
)
from app.generator.mule_patterns import allocate_mules, plan_mule_patterns
from app.generator.transaction_generator import (
    GenContext,
    GenerationConfigError,
    choose_channel,
    finalize_transaction_count,
    to_timestamp,
)
from app.schemas.simulation import SimulationConfig

POOL_HEADROOM = 1.25  # plan ~25% more legitimate transactions than needed, then trim


@dataclass
class GeneratedDataset:
    config: dict
    period_start: datetime
    period_end: datetime
    banks: list[dict]
    accounts: list[dict]
    transactions: list[dict]
    ground_truth: list[dict]
    # Internal diagnostics for tests: hard-negative category -> account IDs. Not persisted.
    hard_negatives: dict[str, list[str]]


def generate_dataset(
    config: SimulationConfig, reference_date: datetime, pseudonym_secret: str
) -> GeneratedDataset:
    rng = np.random.default_rng(config.seed)
    faker = Faker("en_IN")
    faker.seed_instance(config.seed)

    counts = split_account_counts(config.account_count, config.mule_percentage)
    allocate_mules(counts["mule"], list(config.enabled_patterns))  # fail fast on bad configs
    legit_accounts = config.account_count - counts["mule"]
    if config.transaction_count < legit_accounts:
        raise GenerationConfigError(
            f"transaction_count={config.transaction_count} is below the "
            f"{legit_accounts} legitimate accounts; use at least one transaction per account"
        )

    banks = make_banks(config.bank_count)
    accounts, cities = make_accounts(rng, faker, banks, counts, reference_date)
    period_start = reference_date
    period_end = reference_date + timedelta(days=config.simulation_days)
    ctx = GenContext(
        rng=rng,
        accounts=accounts,
        banks=banks,
        cities=cities,
        period_start=period_start,
        simulation_days=config.simulation_days,
    )

    individuals = ctx.by_role("individual")
    merchants = ctx.by_role("merchant")
    mules = ctx.by_role("mule")
    dormant = choose_dormant_individuals(ctx, individuals)
    dormant_set = set(dormant)
    victims = [i for i in individuals if i not in dormant_set]

    pattern_events = plan_mule_patterns(ctx, list(config.enabled_patterns), victims, merchants)
    for account in accounts:  # every mule bank is set by its pattern; this is a safety net
        if account.bank_id is None:
            account.bank_id = banks[int(rng.integers(len(banks)))].bank_id

    merchant_weights = rng.pareto(1.2, len(merchants)) + 1
    merchant_weights /= merchant_weights.sum()
    structural = drop_before_wake(
        ctx, plan_structural(ctx, individuals, mules, dormant, merchant_weights)
    )

    needed = config.transaction_count - len(pattern_events)
    target_pool = math.ceil(max(needed, 0) * POOL_HEADROOM) + 50
    filler: list = []
    while len(structural) + len(filler) < target_pool:
        batch = target_pool - len(structural) - len(filler)
        filler += drop_before_wake(
            ctx, plan_filler(ctx, individuals, mules, merchant_weights, max(batch, 100))
        )

    order = rng.permutation(len(structural))
    pool = [structural[i] for i in order]
    order = rng.permutation(len(filler))
    pool += [filler[i] for i in order]

    period_seconds = ctx.period_seconds
    pattern_events = [e for e in pattern_events if 0 <= e.t < period_seconds]
    pool = [e for e in pool if 0 <= e.t < period_seconds]

    opening = [a.opening_balance for a in accounts]
    kept, balances = finalize_transaction_count(
        pattern_events, pool, config.transaction_count, opening
    )

    bank_of = [a.bank_id for a in accounts]
    transactions = []
    for n, (event, amount) in enumerate(kept, start=1):
        sender, receiver = accounts[event.sender], accounts[event.receiver]
        location = event.location or sender.home_location
        if event.location is None and rng.random() < 0.05:  # occasional travel
            location = cities[int(rng.integers(len(cities)))]
        transactions.append(
            {
                "transaction_id": f"TX{n:08d}",
                "sender_account_id": sender.account_id,
                "receiver_account_id": receiver.account_id,
                "sender_bank_id": bank_of[event.sender],
                "receiver_bank_id": bank_of[event.receiver],
                "is_cross_bank": bank_of[event.sender] != bank_of[event.receiver],
                "amount": int(amount),
                "timestamp": to_timestamp(period_start, event.t),
                "transaction_channel": choose_channel(rng, event.kind, amount),
                "synthetic_device_id": event.device or sender.home_device,
                "synthetic_location": location,
            }
        )

    account_rows = [
        {
            "account_id": a.account_id,
            "bank_id": a.bank_id,
            "account_type": a.account_type,
            "account_created_at": a.created_at.replace(microsecond=0),
            "opening_balance": int(a.opening_balance),
            "current_balance": int(balances[a.index]),
            "pseudonymous_id": pseudonymize(a.account_id, pseudonym_secret),
        }
        for a in accounts
    ]

    truth_rows = []
    seen = set()
    for index, pattern, ring_id in ctx.truth:
        key = (index, pattern, ring_id)
        if key not in seen:
            seen.add(key)
            truth_rows.append(
                {
                    "account_id": accounts[index].account_id,
                    "is_mule": True,
                    "pattern_type": pattern,
                    "ring_id": ring_id,
                }
            )
    mule_indices = {index for index, _, _ in ctx.truth}
    truth_rows += [
        {"account_id": a.account_id, "is_mule": False, "pattern_type": None, "ring_id": None}
        for a in accounts
        if a.index not in mule_indices
    ]

    return GeneratedDataset(
        config={**config.model_dump(), "currency": CURRENCY},
        period_start=period_start,
        period_end=period_end,
        banks=[{"bank_id": b.bank_id, "bank_name": b.bank_name} for b in banks],
        accounts=account_rows,
        transactions=transactions,
        ground_truth=truth_rows,
        hard_negatives={
            k: sorted(accounts[i].account_id for i in v) for k, v in ctx.hard_negatives.items()
        },
    )
