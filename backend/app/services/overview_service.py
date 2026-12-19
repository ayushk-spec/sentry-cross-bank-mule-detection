"""Overview page statistics, computed from the database. Detection and evaluation fields
are null until detection results (and, for evaluation, ground-truth labels) exist."""

from datetime import date, datetime, timedelta

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.core.config import AMOUNT_UNIT, CURRENCY
from app.database.models import Account, Bank, Simulation, Transaction
from app.schemas.account import BankSummary
from app.services.detection_result_service import overview_fields, threshold_or_default
from app.services import evaluation_service, review_service
from app.services.simulation_service import to_meta


def get_overview(db: Session, simulation: Simulation) -> dict:
    sim_id = simulation.simulation_id
    total_accounts = db.scalar(select(func.count()).where(Account.simulation_id == sim_id))
    total_banks = db.scalar(select(func.count()).where(Bank.simulation_id == sim_id))
    tx_count, volume, cross = db.execute(
        select(
            func.count(),
            func.coalesce(func.sum(Transaction.amount), 0),
            func.coalesce(func.sum(case((Transaction.is_cross_bank, 1), else_=0)), 0),
        ).where(Transaction.simulation_id == sim_id)
    ).one()
    by_type = dict(
        db.execute(
            select(Account.account_type, func.count())
            .where(Account.simulation_id == sim_id)
            .group_by(Account.account_type)
        ).all()
    )
    meta = to_meta(simulation)
    return {
        "simulation_id": sim_id,
        "simulation_mode": True,
        "simulation_label": "SIMULATION - synthetic data only",
        "currency": CURRENCY,
        "amount_unit": AMOUNT_UNIT,
        "period_start": meta.period_start,
        "period_end": meta.period_end,
        "total_accounts": total_accounts,
        "total_transactions": tx_count,
        "total_banks": total_banks,
        "total_transaction_volume": int(volume),
        "cross_bank_transactions": int(cross),
        "cross_bank_percentage": round(cross / tx_count * 100, 2) if tx_count else 0.0,
        "accounts_by_type": by_type,
        # From the shared-view detection results, once a batch has completed.
        **overview_fields(db, simulation, threshold_or_default(None)),
        # Evaluation (Phase 4): aggregate metrics only; null when unavailable. Suspicious
        # clusters are NOT rings: verified_rings_detected counts planted rings matched by one.
        **evaluation_service.overview_fields(db, threshold_or_default(None)),
        **review_service.overview_fields(db, simulation.simulation_id),
    }


def get_activity(db: Session, simulation: Simulation) -> dict:
    sim_id = simulation.simulation_id
    day = func.date(Transaction.timestamp)
    rows = db.execute(
        select(
            day,
            func.count(),
            func.sum(Transaction.amount),
            func.sum(case((Transaction.is_cross_bank, 1), else_=0)),
        )
        .where(Transaction.simulation_id == sim_id)
        .group_by(day)
    ).all()
    by_day = {str(d): (c, int(v), int(x)) for d, c, v, x in rows}
    meta = to_meta(simulation)
    start: date = meta.period_start.date()
    days = []
    for offset in range(simulation.simulation_days):
        current = (start + timedelta(days=offset)).isoformat()
        count, volume, cross = by_day.get(current, (0, 0, 0))
        days.append(
            {
                "date": current,
                "transaction_count": count,
                "transaction_volume": volume,
                "cross_bank_count": cross,
            }
        )
    return {
        "simulation_id": sim_id,
        "currency": CURRENCY,
        "amount_unit": AMOUNT_UNIT,
        "days": days,
    }


def get_banks(db: Session, simulation: Simulation) -> list[BankSummary]:
    sim_id = simulation.simulation_id
    accounts = dict(
        db.execute(
            select(Account.bank_id, func.count())
            .where(Account.simulation_id == sim_id)
            .group_by(Account.bank_id)
        ).all()
    )

    def flows(bank_col):
        return {
            bank: (count, int(volume), int(cross))
            for bank, count, volume, cross in db.execute(
                select(
                    bank_col,
                    func.count(),
                    func.sum(Transaction.amount),
                    func.sum(case((Transaction.is_cross_bank, 1), else_=0)),
                )
                .where(Transaction.simulation_id == sim_id)
                .group_by(bank_col)
            ).all()
        }

    outgoing = flows(Transaction.sender_bank_id)
    incoming = flows(Transaction.receiver_bank_id)
    banks = db.scalars(
        select(Bank).where(Bank.simulation_id == sim_id).order_by(Bank.bank_id)
    ).all()
    result = []
    for bank in banks:
        out_count, out_volume, out_cross = outgoing.get(bank.bank_id, (0, 0, 0))
        in_count, in_volume, in_cross = incoming.get(bank.bank_id, (0, 0, 0))
        result.append(
            BankSummary(
                bank_id=bank.bank_id,
                bank_name=bank.bank_name,
                account_count=accounts.get(bank.bank_id, 0),
                outgoing_transactions=out_count,
                incoming_transactions=in_count,
                cross_bank_outgoing=out_cross,
                cross_bank_incoming=in_cross,
                outgoing_volume=out_volume,
                incoming_volume=in_volume,
            )
        )
    return result
