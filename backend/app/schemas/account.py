"""Public account schemas. They carry observable fields only, never labels."""

from datetime import datetime

from pydantic import BaseModel


class BankSummary(BaseModel):
    bank_id: str
    bank_name: str
    account_count: int
    outgoing_transactions: int
    incoming_transactions: int
    cross_bank_outgoing: int
    cross_bank_incoming: int
    outgoing_volume: int
    incoming_volume: int


class AccountPublic(BaseModel):
    account_id: str
    pseudonymous_id: str
    bank_id: str
    bank_name: str
    account_type: str
    account_created_at: datetime
    opening_balance: int
    current_balance: int


class AccountStats(BaseModel):
    incoming_count: int
    outgoing_count: int
    incoming_volume: int
    outgoing_volume: int
    unique_senders: int
    unique_receivers: int
    cross_bank_incoming: int
    cross_bank_outgoing: int
    distinct_devices: int
    distinct_locations: int
    first_transaction_at: datetime | None
    last_transaction_at: datetime | None


class AccountDetail(AccountPublic):
    currency: str
    amount_unit: str
    stats: AccountStats
