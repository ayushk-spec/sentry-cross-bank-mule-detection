"""Visibility-aware access to transactions.

This is the single place that decides what a viewer may see. API routes use it now;
the future detection engines will use load_transactions_frame(), so the same engine
can run on one bank's view or on the shared view.

all          every transaction, raw account IDs (simulation operator view)
single_bank  only transactions where the viewer bank's account is sender or receiver,
             including incoming and outgoing cross-bank transfers; never transactions
             between two other banks
shared       every bank's transactions pooled, account IDs replaced by HMAC pseudonyms

Ground truth is never joined here.
"""

from dataclasses import dataclass

import pandas as pd
from sqlalchemy import Select, and_, or_, select
from sqlalchemy.orm import Session, aliased

from app.core.errors import AppError
from app.engines.feature_extractor import ScopeInput
from app.database.models import Account, Bank, Transaction
from app.schemas.transaction import VisibilityMode


def ensure_bank(db: Session, simulation_id: str, bank_id: str) -> None:
    exists = db.scalar(
        select(Bank.bank_id).where(Bank.simulation_id == simulation_id, Bank.bank_id == bank_id)
    )
    if exists is None:
        raise AppError(404, "bank_not_found", f"Bank {bank_id!r} not found in the active simulation")


def visible_transactions(
    simulation_id: str, mode: VisibilityMode, viewer_bank_id: str | None = None
) -> tuple[Select, object, object]:
    """Base query for a viewer. Returns (statement, sender_id_column, receiver_id_column).
    The id columns hold raw account IDs, or pseudonymous IDs in shared mode."""
    if mode == VisibilityMode.single_bank and not viewer_bank_id:
        raise AppError(422, "bank_id_required", "visibility_mode=single_bank needs bank_id")

    if mode == VisibilityMode.shared:
        sender = aliased(Account)
        receiver = aliased(Account)
        sender_col = sender.pseudonymous_id.label("sender_id")
        receiver_col = receiver.pseudonymous_id.label("receiver_id")
        stmt = (
            select(Transaction, sender_col, receiver_col)
            .join(
                sender,
                and_(
                    sender.simulation_id == Transaction.simulation_id,
                    sender.account_id == Transaction.sender_account_id,
                ),
            )
            .join(
                receiver,
                and_(
                    receiver.simulation_id == Transaction.simulation_id,
                    receiver.account_id == Transaction.receiver_account_id,
                ),
            )
        )
        sender_ref, receiver_ref = sender.pseudonymous_id, receiver.pseudonymous_id
    else:
        sender_ref, receiver_ref = Transaction.sender_account_id, Transaction.receiver_account_id
        stmt = select(
            Transaction, sender_ref.label("sender_id"), receiver_ref.label("receiver_id")
        )

    stmt = stmt.where(Transaction.simulation_id == simulation_id)
    if mode == VisibilityMode.single_bank:
        stmt = stmt.where(
            or_(
                Transaction.sender_bank_id == viewer_bank_id,
                Transaction.receiver_bank_id == viewer_bank_id,
            )
        )
    return stmt, sender_ref, receiver_ref


FRAME_COLUMNS = [
    "transaction_id", "timestamp", "sender", "receiver", "sender_bank_id",
    "receiver_bank_id", "is_cross_bank", "amount", "channel", "device_id", "location",
]


def _rows_to_frame(rows) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "transaction_id": tx.transaction_id,
                "timestamp": tx.timestamp,
                "sender": sender_id,
                "receiver": receiver_id,
                "sender_bank_id": tx.sender_bank_id,
                "receiver_bank_id": tx.receiver_bank_id,
                "is_cross_bank": tx.is_cross_bank,
                "amount": tx.amount,
                "channel": tx.transaction_channel,
                "device_id": tx.synthetic_device_id,
                "location": tx.synthetic_location,
            }
            for tx, sender_id, receiver_id in rows
        ],
        columns=FRAME_COLUMNS,
    )


def load_transactions_frame(
    db: Session,
    simulation_id: str,
    mode: VisibilityMode = VisibilityMode.all,
    viewer_bank_id: str | None = None,
) -> pd.DataFrame:
    """Transactions as a DataFrame for analysis engines, in chronological order."""
    stmt, _, _ = visible_transactions(simulation_id, mode, viewer_bank_id)
    stmt = stmt.order_by(Transaction.timestamp, Transaction.transaction_id)
    return _rows_to_frame(db.execute(stmt).all())


@dataclass
class AccountRef:
    account_id: str
    bank_id: str
    account_type: str


def build_detection_scope(
    db: Session,
    simulation_id: str,
    period_start,
    as_of,
    mode: str,
    bank_id: str | None = None,
) -> tuple[ScopeInput, dict[str, AccountRef]]:
    """Input for the detection engines for one visibility scope.

    Engines always see pseudonymous IDs, in every mode, so raw account IDs can never act
    as features.
    - shared: all transactions; attributes and scoring for every account.
    - single_bank: only transactions touching bank_id; attributes and scoring only for
      that bank's accounts. External counterparties appear as pseudonyms with no type,
      no age and none of their other transactions.

    The second return value maps pseudonyms back to accounts. It is used only to store
    and display results, never passed to the engines.
    """
    stmt, _, _ = visible_transactions(simulation_id, VisibilityMode.shared)
    if mode == "single_bank":
        if not bank_id:
            raise AppError(422, "bank_id_required", "single_bank scope needs bank_id")
        stmt = stmt.where(
            or_(Transaction.sender_bank_id == bank_id, Transaction.receiver_bank_id == bank_id)
        )
    elif mode != "shared":
        raise AppError(422, "invalid_visibility_mode", f"Unknown detection mode {mode!r}")
    stmt = stmt.order_by(Transaction.timestamp, Transaction.transaction_id)
    frame = _rows_to_frame(db.execute(stmt).all())

    accounts = db.execute(
        select(
            Account.pseudonymous_id,
            Account.account_id,
            Account.bank_id,
            Account.account_type,
            Account.account_created_at,
        ).where(Account.simulation_id == simulation_id)
    ).all()
    id_map = {p: AccountRef(a, b, t) for p, a, b, t, _ in accounts}
    visible = [
        {"node_id": p, "bank_id": b, "account_type": t, "account_created_at": c}
        for p, _, b, t, c in accounts
        if mode == "shared" or b == bank_id
    ]
    visible_frame = pd.DataFrame(visible, columns=["node_id", "bank_id", "account_type", "account_created_at"])
    scope = ScopeInput(
        transactions=frame,
        accounts=visible_frame,
        scored_nodes=list(visible_frame["node_id"]),
        period_start=pd.Timestamp(period_start),
        as_of=pd.Timestamp(as_of),
        label="shared" if mode == "shared" else f"bank:{bank_id}",
    )
    return scope, id_map
