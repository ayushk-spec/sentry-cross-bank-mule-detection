"""Paginated transaction listing on top of the visibility-aware data access layer."""

import math
from datetime import date, datetime, time, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import AMOUNT_UNIT, CURRENCY
from app.core.errors import AppError
from app.database.models import Transaction
from app.schemas.transaction import TransactionPage, TransactionPublic, VisibilityMode
from app.services.data_access import ensure_bank, visible_transactions


def list_transactions(
    db: Session,
    sim_id: str,
    *,
    visibility_mode: VisibilityMode,
    bank_id: str | None,
    account_id: str | None,
    date_from: date | None,
    date_to: date | None,
    amount_min: int | None,
    amount_max: int | None,
    cross_bank_only: bool,
    sort: str,
    page: int,
    page_size: int,
) -> TransactionPage:
    if date_from and date_to and date_from > date_to:
        raise AppError(422, "invalid_date_range", "date_from must not be after date_to")
    if amount_min is not None and amount_max is not None and amount_min > amount_max:
        raise AppError(422, "invalid_amount_range", "amount_min must not exceed amount_max")
    if bank_id:
        ensure_bank(db, sim_id, bank_id)

    viewer = bank_id if visibility_mode == VisibilityMode.single_bank else None
    stmt, sender_ref, receiver_ref = visible_transactions(sim_id, visibility_mode, viewer)

    if bank_id and visibility_mode != VisibilityMode.single_bank:
        stmt = stmt.where(
            or_(Transaction.sender_bank_id == bank_id, Transaction.receiver_bank_id == bank_id)
        )
    if account_id:
        stmt = stmt.where(or_(sender_ref == account_id, receiver_ref == account_id))
    if date_from:
        stmt = stmt.where(Transaction.timestamp >= datetime.combine(date_from, time.min))
    if date_to:
        stmt = stmt.where(
            Transaction.timestamp < datetime.combine(date_to + timedelta(days=1), time.min)
        )
    if amount_min is not None:
        stmt = stmt.where(Transaction.amount >= amount_min)
    if amount_max is not None:
        stmt = stmt.where(Transaction.amount <= amount_max)
    if cross_bank_only:
        stmt = stmt.where(Transaction.is_cross_bank.is_(True))

    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    if sort == "desc":
        stmt = stmt.order_by(Transaction.timestamp.desc(), Transaction.transaction_id.desc())
    else:
        stmt = stmt.order_by(Transaction.timestamp, Transaction.transaction_id)
    rows = db.execute(stmt.offset((page - 1) * page_size).limit(page_size)).all()

    items = [
        TransactionPublic(
            transaction_id=tx.transaction_id,
            timestamp=tx.timestamp,
            sender_id=sender_id,
            receiver_id=receiver_id,
            sender_bank_id=tx.sender_bank_id,
            receiver_bank_id=tx.receiver_bank_id,
            is_cross_bank=tx.is_cross_bank,
            amount=tx.amount,
            transaction_channel=tx.transaction_channel,
            synthetic_device_id=tx.synthetic_device_id,
            synthetic_location=tx.synthetic_location,
        )
        for tx, sender_id, receiver_id in rows
    ]
    return TransactionPage(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        pages=math.ceil(total / page_size) if total else 0,
        visibility_mode=visibility_mode,
        viewer_bank_id=viewer,
        identifier_type="pseudonymous_id"
        if visibility_mode == VisibilityMode.shared
        else "account_id",
        currency=CURRENCY,
        amount_unit=AMOUNT_UNIT,
    )
