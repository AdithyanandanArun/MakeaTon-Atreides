"""Implement cash accounting and concurrency-safe lesson-credit operations.

Every function leaves transaction ownership to its caller: it may flush to
obtain IDs and surface constraints, but never commits.
"""
from datetime import datetime, timezone
from decimal import Decimal, ROUND_FLOOR
from secrets import token_hex

from fastapi import HTTPException
from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.modules.billing.models import CreditAccount, CreditLedger, CreditLot, Invoice, Payment

CENT = Decimal("0.01")
NON_BILLABLE_KINDS = {"trial", "maintenance"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _is_unexpired(expires_at: datetime | None, now: datetime | None = None) -> bool:
    if expires_at is None:
        return True
    now = now or _now()
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return expires_at > now


def _credit_account(db: Session, student_id: int, category: str, *, create: bool = False) -> CreditAccount | None:
    account = db.scalar(
        select(CreditAccount)
        .where(CreditAccount.student_id == student_id, CreditAccount.category == category)
        .with_for_update()
    )
    if account is None and create:
        dialect = db.get_bind().dialect.name
        if dialect == "postgresql":
            statement = postgres_insert(CreditAccount).values(student_id=student_id, category=category)
            db.execute(statement.on_conflict_do_nothing(index_elements=["student_id", "category"]))
        elif dialect == "sqlite":
            statement = sqlite_insert(CreditAccount).values(student_id=student_id, category=category)
            db.execute(statement.on_conflict_do_nothing(index_elements=["student_id", "category"]))
        else:
            db.add(CreditAccount(student_id=student_id, category=category))
            db.flush()
        account = db.scalar(
            select(CreditAccount)
            .where(CreditAccount.student_id == student_id, CreditAccount.category == category)
            .with_for_update()
        )
    return account


def ensure_credit_account(db: Session, student_id: int, category: str) -> CreditAccount:
    """Create the lock row before a package is purchased or adjusted."""
    account = _credit_account(db, student_id, category, create=True)
    return account


def issue_invoice_credits(db: Session, invoice: Invoice) -> CreditLedger | None:
    """Issue one lot when the invoice is fully settled, exactly once."""
    invoice = db.scalar(select(Invoice).where(Invoice.id == invoice.id).with_for_update())
    if invoice is None or invoice.credits_issued_at is not None:
        return None
    paid = db.scalar(select(func.coalesce(func.sum(
        case((Payment.kind == "refund", -Payment.amount), else_=Payment.amount)
    ), 0)).where(Payment.invoice_id == invoice.id)) or Decimal("0.00")
    if Decimal(paid) < invoice.total_amount:
        return None
    account = ensure_credit_account(db, invoice.student_id, invoice.category)
    lot = CreditLot(
        account_id=account.id,
        student_id=invoice.student_id,
        category=invoice.category,
        invoice_id=invoice.id,
        original_credits=invoice.total_lessons,
        available_credits=invoice.total_lessons,
        expires_at=invoice.credit_expires_at,
    )
    db.add(lot)
    db.flush()
    ledger = CreditLedger(
        student_id=invoice.student_id,
        category=invoice.category,
        event_type="purchase",
        credit_lot_id=lot.id,
        invoice_id=invoice.id,
        available_delta=invoice.total_lessons,
        amount_delta=invoice.total_amount,
        idempotency_key=f"invoice:{invoice.id}:credits",
        note=f"{invoice.total_lessons} credits issued for {invoice.invoice_number}",
        created_by_id=invoice.created_by_id,
    )
    invoice.credits_issued_at = _now()
    db.add(ledger)
    db.flush()
    return ledger


def reverse_refunded_credits(db: Session, invoice: Invoice, refund_amount: Decimal, actor_id: int) -> None:
    """Revoke proportional unused package credits before recording a refund."""
    if invoice.credits_issued_at is None or invoice.total_amount <= 0:
        return
    already_refunded = db.scalar(select(func.coalesce(func.sum(Payment.amount), 0)).where(
        Payment.invoice_id == invoice.id, Payment.kind == "refund"
    )) or Decimal("0.00")
    cumulative = Decimal(already_refunded) + refund_amount
    target = int((Decimal(invoice.total_lessons) * cumulative / invoice.total_amount).to_integral_value(rounding=ROUND_FLOOR))
    already_revoked = db.scalar(select(func.coalesce(func.sum(-CreditLedger.available_delta), 0)).where(
        CreditLedger.invoice_id == invoice.id, CreditLedger.event_type == "refund_reversal"
    )) or 0
    needed = target - int(already_revoked)
    if needed <= 0:
        return
    account = _credit_account(db, invoice.student_id, invoice.category)
    lots = db.scalars(select(CreditLot).where(
        CreditLot.account_id == account.id,
        CreditLot.invoice_id == invoice.id,
        CreditLot.available_credits > 0,
    ).order_by(CreditLot.expires_at.asc().nulls_last(), CreditLot.id.asc()).with_for_update()).all()
    if sum(lot.available_credits for lot in lots) < needed:
        raise HTTPException(status_code=409, detail="Refund cannot remove credits that have already been reserved or used.")
    for lot in lots:
        take = min(lot.available_credits, needed)
        if take <= 0:
            continue
        lot.available_credits -= take
        db.add(CreditLedger(
            student_id=invoice.student_id,
            category=invoice.category,
            event_type="refund_reversal",
            credit_lot_id=lot.id,
            invoice_id=invoice.id,
            available_delta=-take,
            amount_delta=-refund_amount if take == needed else Decimal("0.00"),
            note=f"Credit reversal for refund on {invoice.invoice_number}",
            created_by_id=actor_id,
        ))
        needed -= take
        if needed == 0:
            break
    db.flush()


def summary(db: Session, start_at: datetime, end_at: datetime) -> dict[str, Decimal]:
    """Return paid revenue (refunds subtracted) and invoice balance for the period.

    Revenue is grouped by payment date; outstanding is grouped by invoice issue
    date and includes only the positive remaining balance on invoices created
    within the requested interval.
    """
    if start_at >= end_at:
        raise HTTPException(status_code=422, detail="start_at must be earlier than end_at.")
    if start_at.utcoffset() is None or end_at.utcoffset() is None:
        raise HTTPException(status_code=422, detail="start_at and end_at must include timezone offsets.")
    revenue_expr = func.sum(case(
        (Payment.kind == "refund", -Payment.amount), else_=Payment.amount
    ))
    revenue = db.scalar(select(revenue_expr).where(
        Payment.paid_at >= start_at, Payment.paid_at < end_at
    )) or Decimal("0.00")
    collected = select(
        Payment.invoice_id.label("invoice_id"),
        func.sum(Payment.amount).label("paid"),
    ).where(Payment.kind == "payment").group_by(Payment.invoice_id).subquery()
    remaining = Invoice.total_amount - func.coalesce(collected.c.paid, 0)
    balance = case((remaining > 0, remaining), else_=0)
    outstanding = db.scalar(select(func.coalesce(func.sum(balance), 0)).select_from(Invoice).outerjoin(
        collected, collected.c.invoice_id == Invoice.id
    ).where(Invoice.created_at >= start_at, Invoice.created_at < end_at)) or Decimal("0.00")
    return {"revenue": Decimal(revenue).quantize(CENT), "outstanding": Decimal(outstanding).quantize(CENT)}


def new_reference(prefix: str) -> str:
    """Generate a printable, nonsequential receipt/invoice reference."""
    return f"{prefix}-{_now():%Y%m%d}-{token_hex(5).upper()}"
