"""Fictional banks and accounts.

Account IDs are random 10-digit numbers assigned after the account list is shuffled, so
neither the ID nor the creation order reveals whether an account was planted as a mule.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

import numpy as np
from faker import Faker

RUPEE = 100  # paise per rupee
BANK_LETTERS = "ABCDEFGHIJKLMNOPQRST"

# Default legitimate mix (scaled to the requested account count).
LEGIT_MIX = {"individual": 1600, "merchant": 180, "payroll": 40, "remittance": 80}


@dataclass
class BankSpec:
    bank_id: str
    bank_name: str


@dataclass
class AccountSpec:
    index: int
    account_id: str
    account_type: str  # observable type, never "mule"
    role: str  # internal generator role; never persisted
    bank_id: str | None
    created_at: datetime
    opening_balance: int  # paise
    home_device: str
    home_location: str


def make_banks(bank_count: int) -> list[BankSpec]:
    return [BankSpec(f"BANK_{c}", f"Bank {c}") for c in BANK_LETTERS[:bank_count]]


def split_account_counts(account_count: int, mule_percentage: float) -> dict[str, int]:
    """Split the account total into roles, keeping the default proportions."""
    mules = round(account_count * mule_percentage / 100)
    legit = account_count - mules
    total = sum(LEGIT_MIX.values())
    raw = {k: legit * v / total for k, v in LEGIT_MIX.items()}
    counts = {k: int(np.floor(x)) for k, x in raw.items()}
    # Largest-remainder rounding so the parts add up exactly.
    remainder = legit - sum(counts.values())
    for key in sorted(raw, key=lambda k: raw[k] - counts[k], reverse=True)[:remainder]:
        counts[key] += 1
    for key in ("merchant", "payroll", "remittance"):
        if counts[key] == 0:
            counts[key] = 1
            counts["individual"] -= 1
    counts["mule"] = mules
    return counts


def _city_pool(faker: Faker, size: int = 40) -> list[str]:
    cities: list[str] = []
    for _ in range(size * 50):
        city = faker.city()
        if city not in cities:
            cities.append(city)
        if len(cities) == size:
            break
    return cities


def _random_ids(rng: np.random.Generator, n: int) -> list[str]:
    ids: list[str] = []
    seen: set[int] = set()
    while len(ids) < n:
        for value in rng.integers(1_000_000_000, 10_000_000_000, size=n * 2):
            value = int(value)
            if value not in seen:
                seen.add(value)
                ids.append(f"AC{value}")
                if len(ids) == n:
                    break
    return ids


def new_device(rng: np.random.Generator) -> str:
    return f"DEV-{int(rng.integers(0, 16**12)):012x}"


def _lognormal_rupees(rng, median: float, sigma: float, low: float, high: float) -> int:
    value = float(np.clip(rng.lognormal(np.log(median), sigma), low, high))
    return int(round(value)) * RUPEE


def make_accounts(
    rng: np.random.Generator,
    faker: Faker,
    banks: list[BankSpec],
    counts: dict[str, int],
    reference_date: datetime,
) -> tuple[list[AccountSpec], list[str]]:
    """Create accounts. Mule accounts get their bank later, from the pattern that uses them."""
    cities = _city_pool(faker)
    roles = [role for role, n in counts.items() for _ in range(n)]
    roles = [roles[i] for i in rng.permutation(len(roles))]
    ids = _random_ids(rng, len(roles))
    bank_weights = rng.dirichlet([6.0] * len(banks))

    age_days = {
        "individual": (60, 3650),
        "merchant": (180, 3650),
        "payroll": (365, 5000),
        "remittance": (180, 3000),
        "mule": (20, 1500),
    }
    accounts: list[AccountSpec] = []
    for index, (role, account_id) in enumerate(zip(roles, ids)):
        low, high = age_days[role]
        created_at = reference_date - timedelta(
            days=float(rng.uniform(low, high)), seconds=int(rng.integers(0, 86_400))
        )
        if role == "individual":
            opening = _lognormal_rupees(rng, 40_000, 1.0, 1_000, 2_000_000)
        elif role == "merchant":
            opening = _lognormal_rupees(rng, 150_000, 0.8, 20_000, 5_000_000)
        elif role == "remittance":
            opening = _lognormal_rupees(rng, 300_000, 0.6, 50_000, 3_000_000)
        elif role == "mule":
            opening = _lognormal_rupees(rng, 8_000, 0.8, 500, 200_000)
        else:  # payroll: funded later from the salaries it has to pay
            opening = 0
        bank_id = None if role == "mule" else banks[int(rng.choice(len(banks), p=bank_weights))].bank_id
        accounts.append(
            AccountSpec(
                index=index,
                account_id=account_id,
                account_type="individual" if role == "mule" else role,
                role=role,
                bank_id=bank_id,
                created_at=created_at,
                opening_balance=opening,
                home_device=new_device(rng),
                home_location=cities[int(rng.integers(len(cities)))],
            )
        )
    return accounts, cities
