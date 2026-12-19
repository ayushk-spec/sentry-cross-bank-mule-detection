"""Public transaction schemas."""

from datetime import datetime
from enum import Enum

from pydantic import BaseModel

from app.schemas.common import Page


class VisibilityMode(str, Enum):
    all = "all"  # simulation operator view: every transaction, raw account IDs
    single_bank = "single_bank"  # one bank's view: only transactions touching its accounts
    shared = "shared"  # all banks pooled, account IDs replaced by HMAC pseudonyms


class TransactionPublic(BaseModel):
    transaction_id: str
    timestamp: datetime
    # Raw account IDs, or pseudonymous IDs in shared mode (see identifier_type).
    sender_id: str
    receiver_id: str
    sender_bank_id: str
    receiver_bank_id: str
    is_cross_bank: bool
    amount: int
    transaction_channel: str
    synthetic_device_id: str
    synthetic_location: str


class TransactionPage(Page[TransactionPublic]):
    visibility_mode: VisibilityMode
    viewer_bank_id: str | None
    identifier_type: str  # "account_id" or "pseudonymous_id"
    currency: str
    amount_unit: str
