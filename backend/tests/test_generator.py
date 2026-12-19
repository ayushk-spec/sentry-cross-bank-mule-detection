"""Generator tests. They run the pure in-memory generator, no database."""

import re
from collections import defaultdict
from datetime import datetime, timedelta

import pytest

from app.core.security import pseudonymize
from app.generator.mule_patterns import MIN_RING
from app.generator.simulation import generate_dataset
from app.generator.transaction_generator import GenerationConfigError
from app.schemas.simulation import SimulationConfig

REF = datetime(2026, 1, 1)
SMALL = SimulationConfig(seed=7, bank_count=4, account_count=600, transaction_count=8000)


@pytest.fixture(scope="module")
def ds():
    return generate_dataset(SMALL, REF, "secret")


@pytest.fixture(scope="module")
def default_ds():
    return generate_dataset(SimulationConfig(), REF, "secret")


def _rings(ds):
    rings = defaultdict(set)
    patterns = {}
    for row in ds.ground_truth:
        if row["is_mule"]:
            rings[row["ring_id"]].add(row["account_id"])
            patterns[row["ring_id"]] = row["pattern_type"]
    return rings, patterns


def test_default_counts(default_ds):
    assert len(default_ds.accounts) == 2000
    assert len(default_ds.transactions) == 30_000
    types = defaultdict(int)
    for a in default_ds.accounts:
        types[a["account_type"]] += 1
    # 1,600 ordinary individuals + 100 mules that look like ordinary individuals
    assert types == {"individual": 1700, "merchant": 180, "payroll": 40, "remittance": 80}
    mules = {r["account_id"] for r in default_ds.ground_truth if r["is_mule"]}
    assert len(mules) == 100


def test_small_config_counts(ds):
    assert len(ds.accounts) == 600
    assert len(ds.transactions) == 8000
    assert len({r["account_id"] for r in ds.ground_truth if r["is_mule"]}) == 30


def test_bank_assignments(ds):
    bank_ids = {b["bank_id"] for b in ds.banks}
    assert [b["bank_name"] for b in ds.banks] == ["Bank A", "Bank B", "Bank C", "Bank D"]
    assert all(a["bank_id"] in bank_ids for a in ds.accounts)
    by_id = {a["account_id"]: a for a in ds.accounts}
    for t in ds.transactions:
        assert t["sender_bank_id"] == by_id[t["sender_account_id"]]["bank_id"]
        assert t["receiver_bank_id"] == by_id[t["receiver_account_id"]]["bank_id"]
        assert t["is_cross_bank"] == (t["sender_bank_id"] != t["receiver_bank_id"])


def test_reproducible_with_same_seed(ds):
    again = generate_dataset(SMALL, REF, "secret")
    assert again.accounts == ds.accounts
    assert again.transactions == ds.transactions
    assert again.ground_truth == ds.ground_truth


def test_different_seed_differs(ds):
    other = generate_dataset(SMALL.model_copy(update={"seed": 8}), REF, "secret")
    assert {a["account_id"] for a in other.accounts} != {a["account_id"] for a in ds.accounts}
    assert [t["amount"] for t in other.transactions] != [t["amount"] for t in ds.transactions]


def test_transaction_integrity(ds):
    ids = {a["account_id"] for a in ds.accounts}
    start, end = ds.period_start, ds.period_end
    previous = start
    tx_ids = set()
    for t in ds.transactions:
        assert t["sender_account_id"] in ids and t["receiver_account_id"] in ids
        assert t["sender_account_id"] != t["receiver_account_id"]
        assert isinstance(t["amount"], int) and t["amount"] > 0
        assert start <= t["timestamp"] < end
        assert t["timestamp"] >= previous  # chronological
        previous = t["timestamp"]
        tx_ids.add(t["transaction_id"])
    assert len(tx_ids) == len(ds.transactions)


def test_balances_consistent_and_never_negative(ds):
    balance = {a["account_id"]: a["opening_balance"] for a in ds.accounts}
    for t in ds.transactions:  # chronological replay
        balance[t["sender_account_id"]] -= t["amount"]
        balance[t["receiver_account_id"]] += t["amount"]
        assert balance[t["sender_account_id"]] >= 0
    for a in ds.accounts:
        assert balance[a["account_id"]] == a["current_balance"]


def test_no_labels_in_observable_fields(ds):
    for a in ds.accounts:
        assert re.fullmatch(r"AC\d{10}", a["account_id"])
        assert a["account_type"] in {"individual", "merchant", "payroll", "remittance"}
        assert "mule" not in str(a).lower()
    for t in ds.transactions[:200]:
        assert re.fullmatch(r"TX\d{8}", t["transaction_id"])
    mule_ids = {r["account_id"] for r in ds.ground_truth if r["is_mule"]}
    mule_types = {a["account_type"] for a in ds.accounts if a["account_id"] in mule_ids}
    assert mule_types <= {"individual", "merchant", "payroll", "remittance"}


def test_every_enabled_pattern_planted(ds):
    rings, patterns = _rings(ds)
    assert set(patterns.values()) == set(SMALL.enabled_patterns)
    for ring_id, members in rings.items():
        assert len(members) >= MIN_RING[patterns[ring_id]]


def test_planted_patterns_are_observable(default_ds):
    ds = default_ds
    rings, patterns = _rings(ds)
    accounts = {a["account_id"]: a for a in ds.accounts}
    by_account = defaultdict(list)
    for t in ds.transactions:
        by_account[t["sender_account_id"]].append(t)
        by_account[t["receiver_account_id"]].append(t)

    def internal(members):
        return [
            t
            for m in members
            for t in by_account[m]
            if t["sender_account_id"] == m and t["receiver_account_id"] in members
        ]

    for ring_id, members in rings.items():
        pattern = patterns[ring_id]
        inside = internal(members)
        if pattern == "GAT":  # a collector receives from several gatherers
            senders = defaultdict(set)
            for t in inside:
                senders[t["receiver_account_id"]].add(t["sender_account_id"])
            assert max(len(s) for s in senders.values()) >= 2, ring_id
        elif pattern == "DMR":  # an old account whose first activity is late in the period
            late = []
            for m in members:
                first = min(t["timestamp"] for t in by_account[m])
                old = accounts[m]["account_created_at"] <= ds.period_start - timedelta(days=365)
                if old and first >= ds.period_start + timedelta(days=0.4 * 90):
                    late.append(m)
            assert late, ring_id
        elif pattern == "RBF":  # one account pays >= 4 accounts within 2 hours
            ok = False
            for m in members:
                out = sorted(
                    (t for t in by_account[m] if t["sender_account_id"] == m),
                    key=lambda t: t["timestamp"],
                )
                for i, t in enumerate(out):
                    window = {
                        u["receiver_account_id"]
                        for u in out[i:]
                        if u["timestamp"] - t["timestamp"] <= timedelta(hours=2)
                    }
                    if len(window) >= 4:
                        ok = True
                        break
            assert ok, ring_id
        elif pattern == "CAL":  # every ring member both sends and receives inside the ring
            senders = {t["sender_account_id"] for t in inside}
            receivers = {t["receiver_account_id"] for t in inside}
            assert members <= senders and members <= receivers, ring_id
        elif pattern == "AEV":  # one device drives several member accounts
            users = defaultdict(set)
            for m in members:
                for t in by_account[m]:
                    if t["sender_account_id"] == m:
                        users[t["synthetic_device_id"]].add(m)
            assert max(len(u) for u in users.values()) >= 2, ring_id
        elif pattern == "CBL":  # hops cross banks
            cross_hops = [t for t in inside if t["is_cross_bank"]]
            assert len(cross_hops) >= len(members) - 1, ring_id


def test_hard_negatives_present(default_ds):
    ds = default_ds
    mules = {r["account_id"] for r in ds.ground_truth if r["is_mule"]}
    expected = {
        "payroll_bulk_fanout",
        "merchant_gather_and_settle",
        "remittance_cross_bank_relay",
        "friend_payment_cycle",
        "shopping_burst",
        "legit_dormant_reactivation",
    }
    assert expected <= set(ds.hard_negatives)
    for category, members in ds.hard_negatives.items():
        assert members, category
        assert not (set(members) & mules), category

    # Observable check: payroll accounts pay >= 10 people within 3 hours.
    out = defaultdict(list)
    for t in ds.transactions:
        out[t["sender_account_id"]].append(t)
    fanouts = 0
    for payroll in ds.hard_negatives["payroll_bulk_fanout"]:
        txs = sorted(out[payroll], key=lambda t: t["timestamp"])
        for i, t in enumerate(txs):
            near = {u["receiver_account_id"] for u in txs[i:i + 40]
                    if u["timestamp"] - t["timestamp"] <= timedelta(hours=3)}
            if len(near) >= 10:
                fanouts += 1
                break
    assert fanouts >= 1


def test_invalid_configurations():
    with pytest.raises(GenerationConfigError, match="too few"):
        generate_dataset(SimulationConfig(account_count=100), REF, "s")
    with pytest.raises(GenerationConfigError, match="transaction_count"):
        generate_dataset(SimulationConfig(transaction_count=500), REF, "s")
    with pytest.raises(GenerationConfigError):
        generate_dataset(SimulationConfig(mule_percentage=5, enabled_patterns=[]), REF, "s")


def test_patterns_can_be_disabled():
    cfg = SimulationConfig(account_count=400, transaction_count=5000, enabled_patterns=["CBL", "GAT"])
    result = generate_dataset(cfg, REF, "s")
    used = {r["pattern_type"] for r in result.ground_truth if r["is_mule"]}
    assert used == {"CBL", "GAT"}
    assert len(result.transactions) == 5000


def test_pseudonymize():
    assert pseudonymize("AC1", "k") == pseudonymize("AC1", "k")
    assert pseudonymize("AC1", "k") != pseudonymize("AC2", "k")
    assert pseudonymize("AC1", "k") != pseudonymize("AC1", "other")


def test_twenty_banks_small_dataset():
    config = SimulationConfig(bank_count=20, account_count=100, transaction_count=1500, mule_percentage=20)
    dataset = generate_dataset(config, REF, "secret")
    assert len(dataset.banks) == 20
    assert len(dataset.accounts) == 100
    assert len(dataset.transactions) == 1500
    assert {a["bank_id"] for a in dataset.accounts} <= {b["bank_id"] for b in dataset.banks}
