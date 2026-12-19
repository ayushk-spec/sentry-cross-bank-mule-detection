"""Account listing and details. Only observable fields; ground truth is never read."""

import math

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session

from app.core.config import AMOUNT_UNIT, CURRENCY
from app.core.errors import AppError
from app.database.models import Account, Bank, Transaction
from app.schemas.account import AccountDetail, AccountPublic, AccountStats
from app.schemas.common import Page


def _base_query(sim_id: str):
    return (
        select(Account, Bank.bank_name)
        .join(Bank, and_(Bank.simulation_id == Account.simulation_id, Bank.bank_id == Account.bank_id))
        .where(Account.simulation_id == sim_id)
    )


def _public(account: Account, bank_name: str) -> AccountPublic:
    return AccountPublic(
        account_id=account.account_id,
        pseudonymous_id=account.pseudonymous_id,
        bank_id=account.bank_id,
        bank_name=bank_name,
        account_type=account.account_type,
        account_created_at=account.account_created_at,
        opening_balance=account.opening_balance,
        current_balance=account.current_balance,
    )


def list_accounts(
    db: Session,
    sim_id: str,
    bank_id: str | None,
    account_type: str | None,
    search: str | None,
    page: int,
    page_size: int,
) -> Page[AccountPublic]:
    stmt = _base_query(sim_id)
    if bank_id:
        stmt = stmt.where(Account.bank_id == bank_id)
    if account_type:
        stmt = stmt.where(Account.account_type == account_type)
    if search:
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(Account.account_id.ilike(pattern), Account.pseudonymous_id.ilike(pattern))
        )
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.execute(
        stmt.order_by(Account.account_id).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return Page[AccountPublic](
        items=[_public(a, name) for a, name in rows],
        total=total,
        page=page,
        page_size=page_size,
        pages=math.ceil(total / page_size) if total else 0,
    )


def get_account_detail(db: Session, sim_id: str, account_id: str) -> AccountDetail:
    row = db.execute(_base_query(sim_id).where(Account.account_id == account_id)).first()
    if row is None:
        raise AppError(404, "account_not_found", f"Account {account_id!r} not found")
    account, bank_name = row
    cross = func.coalesce(func.sum(case((Transaction.is_cross_bank, 1), else_=0)), 0)

    def side(column, counterparty):
        return db.execute(
            select(
                func.count(),
                func.coalesce(func.sum(Transaction.amount), 0),
                func.count(func.distinct(counterparty)),
                cross,
                func.min(Transaction.timestamp),
                func.max(Transaction.timestamp),
            ).where(Transaction.simulation_id == sim_id, column == account_id)
        ).one()

    in_n, in_vol, senders, in_cross, in_first, in_last = side(
        Transaction.receiver_account_id, Transaction.sender_account_id
    )
    out_n, out_vol, receivers, out_cross, out_first, out_last = side(
        Transaction.sender_account_id, Transaction.receiver_account_id
    )
    devices, locations = db.execute(
        select(
            func.count(func.distinct(Transaction.synthetic_device_id)),
            func.count(func.distinct(Transaction.synthetic_location)),
        ).where(Transaction.simulation_id == sim_id, Transaction.sender_account_id == account_id)
    ).one()
    firsts = [t for t in (in_first, out_first) if t is not None]
    lasts = [t for t in (in_last, out_last) if t is not None]
    return AccountDetail(
        **_public(account, bank_name).model_dump(),
        currency=CURRENCY,
        amount_unit=AMOUNT_UNIT,
        stats=AccountStats(
            incoming_count=in_n,
            outgoing_count=out_n,
            incoming_volume=int(in_vol),
            outgoing_volume=int(out_vol),
            unique_senders=senders,
            unique_receivers=receivers,
            cross_bank_incoming=int(in_cross),
            cross_bank_outgoing=int(out_cross),
            distinct_devices=devices,
            distinct_locations=locations,
            first_transaction_at=min(firsts) if firsts else None,
            last_transaction_at=max(lasts) if lasts else None,
        ),
    )
