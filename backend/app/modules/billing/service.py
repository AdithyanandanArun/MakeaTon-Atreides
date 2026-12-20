"""Implement cash accounting and concurrency-safe lesson-credit operations.

Every function leaves transaction ownership to its caller: it may flush to
obtain IDs and surface constraints, but never commits.
"""
from datetime import datetime, timezone
from decimal import Decimal, ROUND_FLOOR, ROUND_CEILING
from secrets import token_hex

from fastapi import HTTPException
from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.instructors.models import Instructor

from app.modules.billing.models import (
    BillingSettings,
    CreditAccount,
    CreditLedger,
    CreditLot,
    Invoice,
    InvoiceAdjustment,
    Payment,
    PayrollLine,
    TeachingRecord,
)

CENT = Decimal("0.01")
NON_BILLABLE_KINDS = {"trial", "maintenance"}


def extra_lesson_price(db: Session) -> Decimal:
    settings = db.get(BillingSettings, 1)
    return settings.extra_lesson_price if settings else Decimal("450.00")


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


def spendable_lot():
    """Hold remaining credits if an approved adjustment reopened the invoice."""
    return ~select(Invoice.id).where(
        Invoice.id == CreditLot.invoice_id,
        Invoice.status.in_(("unpaid", "partially_paid")),
        Invoice.payment_plan != "instalment",
    ).exists()


def reserve_credit(db: Session, booking) -> CreditLedger | None:
    """Reserve one unexpired practical/test credit; safe to retry for a booking.

    The caller creates the booking in the same transaction. The per-student,
    per-category account row is locked before selecting a lot, serializing two
    bookings that try to spend the last credit concurrently.
    """
    if getattr(booking, "kind", None) in NON_BILLABLE_KINDS:
        return None
    if getattr(booking, "kind", None) not in {"practical", "test"}:
        return None
    if booking.kind == "test":
        require_test_payment(db, booking.student_id, booking.category)
    existing = db.scalar(select(CreditLedger).where(
        CreditLedger.booking_id == booking.id, CreditLedger.event_type == "reserve"
    ))
    if existing is not None:
        return existing
    account = _credit_account(db, booking.student_id, booking.category)
    if account is None:
        raise HTTPException(status_code=409, detail="No lesson credits are available for this category.")
    # A duplicate request may have waited for the same account lock. Recheck
    # after acquiring it so that only one unit is reserved for this booking.
    existing = db.scalar(select(CreditLedger).where(
        CreditLedger.booking_id == booking.id, CreditLedger.event_type == "reserve"
    ))
    if existing is not None:
        return existing
    now = _now()
    lot = db.scalar(
        select(CreditLot)
        .where(
            CreditLot.account_id == account.id,
            CreditLot.available_credits > 0,
            spendable_lot(),
            (CreditLot.expires_at.is_(None) | (CreditLot.expires_at > now)),
        )
        .order_by(CreditLot.expires_at.asc().nulls_last(), CreditLot.id.asc())
        .with_for_update()
        .limit(1)
    )
    if lot is None:
        raise HTTPException(status_code=409, detail="No unexpired lesson credits are available for this category.")
    lot.available_credits -= 1
    lot.reserved_credits += 1
    ledger = CreditLedger(
        student_id=booking.student_id,
        category=booking.category,
        event_type="reserve",
        credit_lot_id=lot.id,
        booking_id=booking.id,
        available_delta=-1,
        reserved_delta=1,
        note=f"Reserved for booking {booking.id}",
    )
    db.add(ledger)
    db.flush()
    return ledger


def settle_credit(db: Session, booking, *, consume_cancellation: bool = False) -> CreditLedger | None:
    """Settle after the booking status changes: complete/no-show consumes, cancel releases.

    Repeated terminal status updates are idempotent. A cancellation restores an
    unexpired credit; a cancellation after its lot expired releases the hold
    without making the credit spendable again. No-show consumes the credit.
    """
    if getattr(booking, "kind", None) in NON_BILLABLE_KINDS:
        return None
    status = getattr(booking, "status", None)
    terminal_events = {
        "completed": "complete",
        "no_show": "no_show",
        "cancelled": "late_cancel" if consume_cancellation else "cancel_release",
    }
    event_type = terminal_events.get(status)
    if event_type is None:
        return None
    existing = db.scalar(select(CreditLedger).where(
        CreditLedger.booking_id == booking.id,
        CreditLedger.event_type.in_(
            ("complete", "no_show", "cancel_release", "late_cancel", "expired_release")
        ),
    ))
    if existing is not None:
        return existing
    reservation = db.scalar(select(CreditLedger).where(
        CreditLedger.booking_id == booking.id, CreditLedger.event_type == "reserve"
    ))
    if reservation is None or reservation.credit_lot_id is None:
        raise HTTPException(status_code=409, detail="The booking has no reserved lesson credit to settle.")
    account = _credit_account(db, booking.student_id, booking.category)
    if account is None:
        raise HTTPException(status_code=409, detail="The booking has no credit account to settle.")
    existing = db.scalar(select(CreditLedger).where(
        CreditLedger.booking_id == booking.id,
        CreditLedger.event_type.in_(
            ("complete", "no_show", "cancel_release", "late_cancel", "expired_release")
        ),
    ))
    if existing is not None:
        return existing
    lot = db.scalar(select(CreditLot).where(CreditLot.id == reservation.credit_lot_id).with_for_update())
    if lot is None or lot.reserved_credits < 1:
        raise HTTPException(status_code=409, detail="The reserved lesson credit is no longer available to settle.")
    lot.reserved_credits -= 1
    available_delta = 0
    reserved_delta = -1
    used_delta = 0
    if status in {"completed", "no_show"} or (
        status == "cancelled" and consume_cancellation
    ):
        lot.used_credits += 1
        used_delta = 1
    elif _is_unexpired(lot.expires_at):
        lot.available_credits += 1
        available_delta = 1
    else:
        event_type = "expired_release"
    ledger = CreditLedger(
        student_id=booking.student_id,
        category=booking.category,
        event_type=event_type,
        credit_lot_id=lot.id,
        booking_id=booking.id,
        available_delta=available_delta,
        reserved_delta=reserved_delta,
        used_delta=used_delta,
        note=f"Booking {booking.id} status changed to {status}",
    )
    db.add(ledger)
    db.flush()
    if lot.invoice_id is not None:
        invoice = db.get(Invoice, lot.invoice_id)
        if invoice is not None:
            from app.modules.courses.bridge import sync_enrolment_credits

            sync_enrolment_credits(db, invoice)
    return ledger


def has_available_lesson_credit(
    db: Session, student_id: int, category: str, *, booking_id: int | None = None
) -> bool:
    """Check practical eligibility while treating this booking's hold as usable."""
    if booking_id is not None and db.scalar(
        select(CreditLedger.id).where(
            CreditLedger.booking_id == booking_id,
            CreditLedger.event_type == "reserve",
        )
    ) is not None:
        return True
    now = _now()
    return db.scalar(
        select(CreditLot.id)
        .join(CreditAccount, CreditAccount.id == CreditLot.account_id)
        .where(
            CreditAccount.student_id == student_id,
            CreditAccount.category == category,
            CreditLot.available_credits > 0,
            spendable_lot(),
            CreditLot.expires_at.is_(None) | (CreditLot.expires_at > now),
        )
        .limit(1)
    ) is not None


def teaching_session(db: Session, booking, *, exclude_record_id: int | None = None) -> tuple[str, bool]:
    """Serialize payroll eligibility for bookings sharing an instructor and slot."""
    db.scalar(select(Instructor.id).where(Instructor.id == booking.instructor_id).with_for_update())
    def utc(value):
        return (value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)).isoformat()
    key = f"{booking.instructor_id}:{utc(booking.start_at)}:{utc(booking.end_at)}"
    query = select(TeachingRecord.id).where(TeachingRecord.session_key == key, TeachingRecord.payable.is_(True))
    if exclude_record_id is not None:
        query = query.where(TeachingRecord.id != exclude_record_id)
    return key, db.scalar(query) is None


def record_teaching_duration(
    db: Session, booking, *, actor_id: int, replace: bool = False
) -> TeachingRecord | None:
    """Persist actual completed practical instruction for payroll, idempotently."""
    if (
        getattr(booking, "kind", None) != "practical"
        or getattr(booking, "instructor_id", None) is None
        or getattr(booking, "actual_teaching_started_at", None) is None
        or getattr(booking, "actual_teaching_ended_at", None) is None
    ):
        return None
    elapsed = (
        booking.actual_teaching_ended_at - booking.actual_teaching_started_at
    ).total_seconds()
    actual_minutes = int(elapsed // 60)
    if actual_minutes <= 0:
        raise HTTPException(
            status_code=422,
            detail="Actual teaching duration must be at least one minute.",
        )

    record = db.scalar(
        select(TeachingRecord)
        .where(TeachingRecord.booking_id == booking.id)
        .with_for_update()
    )
    if record is None:
        session_key, payable = teaching_session(db, booking)
        record = TeachingRecord(
            session_key=session_key, payable=payable,
            booking_id=booking.id,
            instructor_id=booking.instructor_id,
            actual_minutes=actual_minutes,
            taught_at=booking.actual_teaching_started_at,
            recorded_by_id=actor_id,
            idempotency_key=f"booking:{booking.id}:teaching",
        )
        db.add(record)
    elif replace:
        payroll_line_exists = db.scalar(
            select(PayrollLine.id)
            .where(PayrollLine.teaching_record_id == record.id)
            .limit(1)
        )
        if payroll_line_exists is not None:
            raise HTTPException(
                status_code=409,
                detail="This lesson is already included in payroll; use a payroll adjustment instead.",
            )
        record.session_key, record.payable = teaching_session(db, booking, exclude_record_id=record.id)
        record.instructor_id = booking.instructor_id
        record.actual_minutes = actual_minutes
        record.taught_at = booking.actual_teaching_started_at
        record.recorded_by_id = actor_id
    db.flush()
    return record


def ensure_credit_account(db: Session, student_id: int, category: str) -> CreditAccount:
    """Create the lock row before a package is purchased or adjusted."""
    account = _credit_account(db, student_id, category, create=True)
    return account


def adjusted_total(db: Session, invoice: Invoice) -> Decimal:
    adjustments = db.scalar(select(func.sum(InvoiceAdjustment.amount_delta)).where(
        InvoiceAdjustment.invoice_id == invoice.id
    )) or Decimal("0.00")
    return invoice.total_amount + adjustments


def _net_paid(db: Session, invoice_id: int) -> Decimal:
    amount = db.scalar(select(func.coalesce(func.sum(
        case((Payment.kind == "refund", -Payment.amount), else_=Payment.amount)
    ), 0)).where(Payment.invoice_id == invoice_id)) or 0
    return Decimal(amount).quantize(CENT)


def _eligible_credits(invoice: Invoice, total: Decimal, paid: Decimal) -> int:
    if total <= 0 or paid >= total:
        return invoice.total_lessons
    if invoice.payment_plan != "instalment" or paid < (total / 2).quantize(CENT, rounding=ROUND_CEILING):
        return 0
    if invoice.credit_release == "full":
        return invoice.total_lessons
    return int((Decimal(invoice.total_lessons) * paid / total).to_integral_value(rounding=ROUND_FLOOR))


def require_test_payment(db: Session, student_id: int, category: str) -> None:
    """Require approved instalment balances to be settled before a test.

    Locks matching invoices for the scheduling transaction.
    """
    invoices = db.scalars(select(Invoice).where(
        Invoice.student_id == student_id, Invoice.category == category,
        Invoice.payment_plan == "instalment", Invoice.plan_approved_by_id.is_not(None),
    ).order_by(Invoice.id).with_for_update()).all()
    if any(_net_paid(db, item.id) < adjusted_total(db, item) for item in invoices):
        raise HTTPException(status_code=409, detail="Full payment is required before scheduling a driving test.")


def issue_invoice_credits(db: Session, invoice: Invoice) -> CreditLedger | None:
    """Release only newly earned credits under the immutable invoice policy."""
    invoice = db.scalar(select(Invoice).where(Invoice.id == invoice.id).with_for_update())
    if invoice is None:
        return None
    total = adjusted_total(db, invoice)
    target = _eligible_credits(invoice, total, _net_paid(db, invoice.id))
    issued = int(db.scalar(select(func.coalesce(func.sum(CreditLedger.available_delta), 0)).where(
        CreditLedger.invoice_id == invoice.id, CreditLedger.event_type == "purchase"
    )) or 0)
    # Historic invoices may predate the purchase ledger.
    if invoice.credits_issued_at is not None and issued == 0:
        return None
    count = target - issued
    if count <= 0:
        return None
    account = ensure_credit_account(db, invoice.student_id, invoice.category)
    lot = CreditLot(account_id=account.id, student_id=invoice.student_id,
        category=invoice.category, invoice_id=invoice.id, original_credits=count,
        available_credits=count, expires_at=invoice.credit_expires_at)
    db.add(lot)
    db.flush()
    ledger = CreditLedger(student_id=invoice.student_id, category=invoice.category,
        event_type="purchase", credit_lot_id=lot.id, invoice_id=invoice.id,
        available_delta=count, amount_delta=total if invoice.payment_plan == "full" else Decimal("0.00"),
        idempotency_key=f"invoice:{invoice.id}:credits:{target}",
        note=f"{count} credits issued for {invoice.invoice_number}", created_by_id=invoice.created_by_id)
    invoice.credits_issued_at = invoice.credits_issued_at or _now()
    db.add(ledger)
    db.flush()
    from app.modules.courses.bridge import sync_enrolment_credits
    sync_enrolment_credits(db, invoice)
    return ledger


def apply_credit_adjustment(
    db: Session,
    *,
    student_id: int,
    category: str,
    credits: int,
    idempotency_key: str,
    reason: str,
    actor_id: int,
    expires_at: datetime | None = None,
) -> CreditLedger:
    """Apply a staff-authorized positive or negative adjustment with audit history."""
    def previous_adjustment() -> CreditLedger | None:
        rows = db.scalars(select(CreditLedger).where(
            (CreditLedger.idempotency_key == idempotency_key)
            | CreditLedger.idempotency_key.startswith(idempotency_key + ":", autoescape=True)
        ).order_by(CreditLedger.id)).all()
        if not rows:
            return None
        matching = (
            all(row.student_id == student_id and row.category == category
                and row.event_type == "adjustment" and row.note == reason for row in rows)
            and sum(row.available_delta for row in rows) == credits
        )
        if not matching:
            raise HTTPException(status_code=409, detail="Idempotency key was already used for another credit adjustment.")
        return rows[0]

    previous = previous_adjustment()
    if previous is not None:
        return previous
    account = ensure_credit_account(db, student_id, category)
    # Recheck after serializing on the account row to make repeated staff
    # requests idempotent even when both arrive before either one commits.
    previous = previous_adjustment()
    if previous is not None:
        return previous
    now = _now()
    if credits > 0:
        lot = CreditLot(
            account_id=account.id, student_id=student_id, category=category,
            original_credits=credits, available_credits=credits, expires_at=expires_at,
        )
        db.add(lot)
        db.flush()
        ledger = CreditLedger(
            student_id=student_id, category=category, event_type="adjustment",
            credit_lot_id=lot.id, available_delta=credits, idempotency_key=idempotency_key,
            note=reason, created_by_id=actor_id,
        )
        db.add(ledger)
        try:
            db.flush()
        except IntegrityError as error:
            db.rollback()
            retry = previous_adjustment()
            if retry is not None:
                return retry
            raise HTTPException(status_code=409, detail="This credit adjustment could not be applied because of a duplicate request.") from error
        return ledger

    remaining = -credits
    lots = db.scalars(
        select(CreditLot).where(
            CreditLot.account_id == account.id,
            CreditLot.available_credits > 0,
            spendable_lot(),
            (CreditLot.expires_at.is_(None) | (CreditLot.expires_at > now)),
        ).order_by(CreditLot.expires_at.asc().nulls_last(), CreditLot.id.asc()).with_for_update()
    ).all()
    if sum(lot.available_credits for lot in lots) < remaining:
        raise HTTPException(status_code=409, detail="Adjustment exceeds the student's available credits.")
    db.flush()
    first_entry = None
    for lot in lots:
        take = min(lot.available_credits, remaining)
        if take <= 0:
            continue
        lot.available_credits -= take
        ledger = CreditLedger(
            student_id=student_id, category=category, event_type="adjustment",
            credit_lot_id=lot.id, available_delta=-take,
            idempotency_key=idempotency_key if first_entry is None else f"{idempotency_key}:{lot.id}",
            note=reason, created_by_id=actor_id,
        )
        db.add(ledger)
        first_entry = first_entry or ledger
        remaining -= take
        if remaining == 0:
            break
    try:
        db.flush()
    except IntegrityError as error:
        db.rollback()
        retry = previous_adjustment()
        if retry is not None:
            return retry
        raise HTTPException(status_code=409, detail="This credit adjustment could not be applied because of a duplicate request.") from error
    return first_entry


def reverse_refunded_credits(db: Session, invoice: Invoice, refund_amount: Decimal, actor_id: int) -> None:
    """Revoke proportional unused package credits before recording a refund."""
    if invoice.credits_issued_at is None:
        return
    total = adjusted_total(db, invoice)
    if total <= 0:
        return
    already_refunded = db.scalar(select(func.coalesce(func.sum(Payment.amount), 0)).where(
        Payment.invoice_id == invoice.id, Payment.kind == "refund"
    )) or Decimal("0.00")
    cumulative = Decimal(already_refunded) + refund_amount
    target = int((Decimal(invoice.total_lessons) * cumulative / total).to_integral_value(rounding=ROUND_FLOOR))
    already_revoked = db.scalar(select(func.coalesce(func.sum(-CreditLedger.available_delta), 0)).where(
        CreditLedger.invoice_id == invoice.id, CreditLedger.event_type == "refund_reversal"
    )) or 0
    needed = target - int(already_revoked)
    if invoice.payment_plan == "instalment":
        issued = int(db.scalar(select(func.coalesce(func.sum(CreditLedger.available_delta), 0)).where(
            CreditLedger.invoice_id == invoice.id, CreditLedger.event_type == "purchase"
        )) or 0)
        remaining_eligible = _eligible_credits(invoice, total, _net_paid(db, invoice.id) - refund_amount)
        needed = issued - int(already_revoked) - remaining_eligible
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
    from app.modules.courses.bridge import sync_enrolment_credits

    sync_enrolment_credits(db, invoice)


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
    adjustments = select(
        InvoiceAdjustment.invoice_id.label("invoice_id"),
        func.sum(InvoiceAdjustment.amount_delta).label("amount_delta"),
    ).group_by(InvoiceAdjustment.invoice_id).subquery()
    remaining = (
        Invoice.total_amount + func.coalesce(adjustments.c.amount_delta, 0)
        - func.coalesce(collected.c.paid, 0)
    )
    balance = case((remaining > 0, remaining), else_=0)
    outstanding = db.scalar(select(func.coalesce(func.sum(balance), 0)).select_from(Invoice).outerjoin(
        collected, collected.c.invoice_id == Invoice.id
    ).outerjoin(adjustments, adjustments.c.invoice_id == Invoice.id).where(
        Invoice.created_at >= start_at, Invoice.created_at < end_at
    )) or Decimal("0.00")
    return {"revenue": Decimal(revenue).quantize(CENT), "outstanding": Decimal(outstanding).quantize(CENT)}


def new_reference(prefix: str) -> str:
    """Generate a printable, nonsequential receipt/invoice reference."""
    return f"{prefix}-{_now():%Y%m%d}-{token_hex(5).upper()}"
