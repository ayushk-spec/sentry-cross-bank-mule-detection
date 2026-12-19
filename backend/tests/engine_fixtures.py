"""Small, hand-built synthetic scopes for engine unit tests (no database)."""

import numpy as np
import pandas as pd

from app.engines.feature_extractor import ScopeInput

START = pd.Timestamp("2026-01-01")
AS_OF = pd.Timestamp("2026-03-02")  # 60 days


class ScopeBuilder:
    def __init__(self, seed: int = 0):
        self.rng = np.random.default_rng(seed)
        self.rows: list[dict] = []
        self.accounts: dict[str, dict] = {}
        self.n = 0

    def account(self, node, bank="BANK_A", account_type="individual", created=START - pd.Timedelta(days=400)):
        self.accounts[node] = {"node_id": node, "bank_id": bank, "account_type": account_type,
                               "account_created_at": created}
        return node

    def tx(self, ts, sender, receiver, amount, device=None, location="City A"):
        self.n += 1
        sb = self.accounts.get(sender, {}).get("bank_id", "BANK_X")
        rb = self.accounts.get(receiver, {}).get("bank_id", "BANK_X")
        self.rows.append({
            "transaction_id": f"T{self.n:07d}", "timestamp": pd.Timestamp(ts), "sender": sender,
            "receiver": receiver, "sender_bank_id": sb, "receiver_bank_id": rb, "amount": int(amount),
            "device_id": device or f"DEV-{sender}", "location": location,
        })

    def population(self, n=60, prefix="P", bank="BANK_A", days=60):
        """Ordinary accounts: income twice a month, spending spread over the period."""
        people = [self.account(f"{prefix}{i:03d}", bank) for i in range(n)]
        shops = [self.account(f"{prefix}SHOP{i}", bank, "merchant") for i in range(5)]
        employer = self.account(f"{prefix}EMP", bank, "payroll")
        for p in people:
            for d in (1, 15, 31, 45):
                if d < days:
                    self.tx(START + pd.Timedelta(days=d, hours=10), employer, p, 3_000_000)
            for _ in range(int(self.rng.integers(10, 20))):
                day = float(self.rng.uniform(0, days - 0.01))
                self.tx(START + pd.Timedelta(days=day), p, shops[int(self.rng.integers(5))],
                        int(self.rng.integers(20_000, 200_000)))
        return people

    def scope(self, scored=None, as_of=AS_OF) -> ScopeInput:
        tx = pd.DataFrame(self.rows)
        accounts = pd.DataFrame(list(self.accounts.values()))
        return ScopeInput(transactions=tx, accounts=accounts,
                          scored_nodes=scored if scored is not None else list(self.accounts),
                          period_start=START, as_of=as_of)
