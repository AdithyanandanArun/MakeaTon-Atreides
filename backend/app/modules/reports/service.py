"""Build date-bounded operational summaries from their source records."""

from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP

from fastapi import HTTPException
from sqlalchemy import case, extract, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.billing import service as billing_service
from app.modules.billing.models import InvoiceLine
from app.modules.reports import staffpay
from app.modules.billing.models import (
    InstructorRate, Invoice, Payment, PaymentAllocation, PayrollAdjustment, PayrollLine, PayrollPayment, PayrollRun,
    TeachingRecord,
)
from app.modules.identity.models import OperationsAccount as Account
from app.modules.instructors.models import Instructor
from app.modules.instructors.service import SCHOOL
from app.modules.licensing.models import Application as LicenceApplication, TestAttempt
from app.modules.reports.models import Expense
from app.modules.scheduling.models import Booking
from app.modules.students.models import Student
from app.modules.fleet.models import Incident, Vehicle, VehicleCost
from app.modules.fleet.plus import Reimbursement

CENT = Decimal("0.01")
DELIVERED_STATUSES = ("attended", "completed")
SCHEDULED_STATUSES = ("confirmed", "attended", "completed", "no_show")
LESSON_KINDS = ("trial", "practical", "test")


def validate_range(start_at: datetime, end_at: datetime) -> None:
    if start_at >= end_at:
        raise HTTPException(status_code=422, detail="start_at must be earlier than end_at.")


def _month_key(value) -> tuple[int, int]:
    return int(value[0]), int(value[1])


def _school_time(value: datetime) -> datetime:
    """Normalize a report boundary to the school's calendar timezone."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc).astimezone(SCHOOL)
    return value.astimezone(SCHOOL)


def _months_in_range(start_at: datetime, end_at: datetime) -> list[tuple[int, int]]:
    start_at, end_at = _school_time(start_at), _school_time(end_at)
    year, month = start_at.year, start_at.month
    months = []
    while (year, month) <= (end_at.year, end_at.month):
        # end_at is exclusive; do not include its month if it is exactly the
        # first instant of that month.
        if not (year == end_at.year and month == end_at.month and
                end_at.day == 1 and end_at.hour == end_at.minute == end_at.second == 0
                and end_at.microsecond == 0):
            months.append((year, month))
        if month == 12:
            year, month = year + 1, 1
        else:
            month += 1
    return months


def _month_columns(db: Session, column):
    """Extract calendar buckets in the school timezone on supported DBs."""
    if db.get_bind().dialect.name == "sqlite":
        local_column = func.datetime(column, "+330 minutes")
    else:
        local_column = func.timezone("Asia/Kolkata", column)
    return extract("year", local_column), extract("month", local_column)


def _add_monthly_values(db: Session, monthly: dict, *, column, fields: dict, where) -> None:
    year, month = _month_columns(db, column)
    statement = select(year, month, *fields.values()).where(*where).group_by(year, month)
    for row in db.execute(statement):
        key = _month_key(row[:2])
        if key not in monthly:
            continue
        for offset, field in enumerate(fields):
            monthly[key][field] = int(row[offset + 2] or 0)


def _report_duration_hours(db: Session):
    """Return a portable summed-duration expression for PostgreSQL and SQLite tests."""
    if db.get_bind().dialect.name == "sqlite":
        return (func.julianday(Booking.end_at) - func.julianday(Booking.start_at)) * 24
    return extract("epoch", Booking.end_at - Booking.start_at) / 3600


def _utilization(db: Session, start_at: datetime, end_at: datetime, *, vehicles: bool):
    duration = _report_duration_hours(db)
    scheduled_hours = func.sum(case(
        (Booking.status.in_(SCHEDULED_STATUSES), duration), else_=0
    ))
    delivered_hours = func.sum(case(
        (Booking.status.in_(DELIVERED_STATUSES), duration), else_=0
    ))
    booking_count = func.sum(case(
        (Booking.status.in_(SCHEDULED_STATUSES), 1), else_=0
    ))
    base_filter = (
        Booking.start_at >= start_at,
        Booking.start_at < end_at,
        Booking.status != "cancelled",
    )

    if vehicles:
        rows = db.execute(
            select(
                Vehicle.id,
                Vehicle.plate,
                Vehicle.category,
                booking_count,
                scheduled_hours,
                delivered_hours,
            )
            .join(Booking, Booking.vehicle_id == Vehicle.id)
            .where(*base_filter)
            .group_by(Vehicle.id, Vehicle.plate, Vehicle.category)
            .order_by(Vehicle.plate)
        )
        return [
            {
                "vehicle_id": row[0],
                "plate": row[1],
                "category": row[2],
                "booking_count": int(row[3] or 0),
                "scheduled_hours": round(float(row[4] or 0), 2),
                "delivered_hours": round(float(row[5] or 0), 2),
            }
            for row in rows
        ]

    rows = db.execute(
        select(
            Instructor.id,
            Account.name,
            booking_count,
            scheduled_hours,
            delivered_hours,
        )
        .join(Account, Account.id == Instructor.id)
        .join(Booking, Booking.instructor_id == Instructor.id)
        .where(*base_filter)
        .group_by(Instructor.id, Account.name)
        .order_by(Account.name, Instructor.id)
    )
    return [
        {
            "instructor_id": row[0],
            "instructor_name": row[1],
            "booking_count": int(row[2] or 0),
            "scheduled_hours": round(float(row[3] or 0), 2),
            "delivered_hours": round(float(row[4] or 0), 2),
        }
        for row in rows
    ]


def _instructor_performance(db: Session, start_at: datetime, end_at: datetime):
    rows = db.execute(
        select(Booking.instructor_id, Account.name, Booking.status, func.count(Booking.id))
        .join(Account, Account.id == Booking.instructor_id)
        .where(
            Booking.instructor_id.is_not(None),
            Booking.student_id.is_not(None),
            Booking.kind.in_(LESSON_KINDS),
            Booking.start_at >= start_at,
            Booking.start_at < end_at,
        )
        .group_by(Booking.instructor_id, Account.name, Booking.status)
        .order_by(Account.name, Booking.instructor_id)
    )
    instructors = {}
    for instructor_id, name, status, count in rows:
        record = instructors.setdefault(instructor_id, {
            "instructor_id": instructor_id,
            "instructor_name": name,
            "attended": 0,
            "completed": 0,
            "cancelled": 0,
            "no_show": 0,
            "confirmed": 0,
        })
        if status in record:
            record[status] = int(count)
    results = []
    for record in instructors.values():
        delivered = record["attended"] + record["completed"]
        terminal = delivered + record["cancelled"] + record["no_show"]
        results.append({
            **record,
            "attendance_rate": round(delivered * 100 / terminal, 2) if terminal else None,
        })
    return results


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _rate_for(db: Session, instructor_id: int, taught_at: datetime) -> InstructorRate | None:
    candidates = db.scalars(select(InstructorRate).where(
        InstructorRate.instructor_id == instructor_id,
        InstructorRate.effective_from <= taught_at,
    ).order_by(InstructorRate.effective_from.desc(), InstructorRate.id.desc())).all()
    for rate in candidates:
        if rate.effective_to is None or _utc(rate.effective_to) > _utc(taught_at):
            return rate
    return None


def create_instructor_rate(db: Session, *, instructor_id: int, hourly_rate: Decimal, effective_from: datetime, actor_id: int):
    """Add a new effective-dated rate while keeping adjacent history intact."""
    rates = db.scalars(select(InstructorRate).where(
        InstructorRate.instructor_id == instructor_id
    ).order_by(InstructorRate.effective_from, InstructorRate.id)).all()
    effective_from = _utc(effective_from)
    next_rate = next((rate for rate in rates if _utc(rate.effective_from) > effective_from), None)
    if any(_utc(rate.effective_from) == effective_from for rate in rates):
        raise HTTPException(status_code=409, detail="A compensation rate already starts at this time.")
    previous_rates = [rate for rate in rates if _utc(rate.effective_from) < effective_from]
    previous = previous_rates[-1] if previous_rates else None
    if previous:
        previous.effective_to = effective_from
    rate = InstructorRate(
        instructor_id=instructor_id, hourly_rate=hourly_rate, effective_from=effective_from,
        effective_to=next_rate.effective_from if next_rate else None, created_by_id=actor_id,
    )
    db.add(rate)
    db.flush()
    return rate


def record_teaching(db: Session, *, booking_id: int, actual_minutes: int, idempotency_key: str, actor_id: int):
    """Record only delivered lesson time; scheduled duration is never substituted."""
    existing = db.scalar(select(TeachingRecord).where(TeachingRecord.idempotency_key == idempotency_key))
    if existing is not None:
        if existing.booking_id != booking_id or existing.actual_minutes != actual_minutes:
            raise HTTPException(status_code=409, detail="Idempotency key was already used for another teaching record.")
        return existing
    booking = db.get(Booking, booking_id)
    if booking is None:
        raise HTTPException(status_code=404, detail="Booking not found.")
    if booking.instructor_id is None or booking.kind not in LESSON_KINDS or booking.status not in DELIVERED_STATUSES:
        raise HTTPException(status_code=409, detail="Actual teaching can only be recorded for an attended or completed lesson with an instructor.")
    already_recorded = db.scalar(select(TeachingRecord).where(TeachingRecord.booking_id == booking_id))
    if already_recorded is not None:
        if already_recorded.actual_minutes == actual_minutes:
            return already_recorded
        raise HTTPException(status_code=409, detail="Actual duration is already recorded for this lesson.")
    session_key, payable = billing_service.teaching_session(db, booking)
    manager = db.get(Account, actor_id)
    approving = manager is not None and manager.role in ("manager", "owner")
    record = TeachingRecord(
        booking_id=booking.id, instructor_id=booking.instructor_id,
        actual_minutes=actual_minutes, taught_at=booking.start_at,
        recorded_by_id=actor_id, idempotency_key=idempotency_key,
        session_key=session_key, payable=payable,
        approved_by_id=actor_id if approving else None,
        approved_at=datetime.now(timezone.utc) if approving else None,
    )
    db.add(record)
    try:
        db.flush()
    except IntegrityError as error:
        db.rollback()
        retry = db.scalar(select(TeachingRecord).where(
            (TeachingRecord.idempotency_key == idempotency_key)
            | (TeachingRecord.booking_id == booking_id)
        ))
        if retry is not None and retry.booking_id == booking_id and retry.actual_minutes == actual_minutes:
            return retry
        raise HTTPException(status_code=409, detail="The lesson teaching record conflicts with another request.") from error
    return record


def approve_teaching(db: Session, record_id: int, actor_id: int) -> TeachingRecord:
    """Manager sign-off on instructor hours; unapproved hours are never paid."""
    record = db.scalar(select(TeachingRecord).where(TeachingRecord.id == record_id).with_for_update())
    if record is None:
        raise HTTPException(status_code=404, detail="Teaching record not found.")
    if record.approved_at is None:
        record.approved_by_id, record.approved_at = actor_id, datetime.now(timezone.utc)
        db.flush()
    return record


def create_payroll_run(db: Session, *, start_at: datetime, end_at: datetime, idempotency_key: str, actor_id: int):
    validate_range(start_at, end_at)
    if start_at.utcoffset() is None or end_at.utcoffset() is None:
        raise HTTPException(status_code=422, detail="Payroll period values must include timezone offsets.")
    start_at, end_at = _utc(start_at), _utc(end_at)
    existing = db.scalar(select(PayrollRun).where(PayrollRun.idempotency_key == idempotency_key))
    if existing is not None:
        if _utc(existing.start_at) != start_at or _utc(existing.end_at) != end_at:
            raise HTTPException(status_code=409, detail="Idempotency key was already used for another payroll period.")
        return existing
    records = db.scalars(select(TeachingRecord).where(
        TeachingRecord.taught_at >= start_at, TeachingRecord.taught_at < end_at,
        TeachingRecord.payable.is_(True), TeachingRecord.approved_at.is_not(None),
    ).order_by(TeachingRecord.taught_at, TeachingRecord.id)).all()
    existing_lines = db.scalars(select(PayrollLine).where(
        PayrollLine.teaching_record_id.in_([record.id for record in records])
    )).all() if records else []
    if existing_lines:
        raise HTTPException(status_code=409, detail="One or more teaching records are already included in a payroll run.")
    prepared = []
    for record in records:
        rate = _rate_for(db, record.instructor_id, record.taught_at)
        if rate is None:
            raise HTTPException(status_code=409, detail=f"No effective compensation rate for instructor {record.instructor_id} at {record.taught_at.isoformat()}.")
        amount = (Decimal(record.actual_minutes) * rate.hourly_rate / Decimal("60")).quantize(CENT, rounding=ROUND_HALF_UP)
        if amount <= 0:
            raise HTTPException(status_code=409, detail="Teaching duration does not produce a payable amount.")
        prepared.append((record, rate, amount))
    run = PayrollRun(
        start_at=start_at, end_at=end_at, status="draft",
        idempotency_key=idempotency_key, created_by_id=actor_id,
    )
    db.add(run)
    try:
        db.flush()
    except IntegrityError as error:
        db.rollback()
        retry = db.scalar(select(PayrollRun).where(PayrollRun.idempotency_key == idempotency_key))
        if retry is not None and _utc(retry.start_at) == start_at and _utc(retry.end_at) == end_at:
            return retry
        raise HTTPException(status_code=409, detail="Idempotency key was already used for another payroll run.") from error
    for record, rate, amount in prepared:
        db.add(PayrollLine(
            run_id=run.id, teaching_record_id=record.id, booking_id=record.booking_id,
            instructor_id=record.instructor_id, actual_minutes=record.actual_minutes,
            hourly_rate=rate.hourly_rate, amount=amount,
        ))
    try:
        db.flush()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(status_code=409, detail="One or more teaching records were already included in payroll.") from error
    return run


def payroll_run_detail(db: Session, run_id: int) -> dict:
    run = db.get(PayrollRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Payroll run not found.")
    lines = db.scalars(select(PayrollLine).where(PayrollLine.run_id == run.id).order_by(PayrollLine.id)).all()
    adjustments = db.scalars(select(PayrollAdjustment).where(PayrollAdjustment.run_id == run.id).order_by(PayrollAdjustment.id)).all()
    payments = db.scalars(select(PayrollPayment).where(PayrollPayment.run_id == run.id).order_by(PayrollPayment.id)).all()
    instructor_ids = sorted({line.instructor_id for line in lines} | {item.instructor_id for item in adjustments if item.instructor_id is not None} | {item.instructor_id for item in payments})
    totals = []
    for instructor_id in instructor_ids:
        base = sum((line.amount for line in lines if line.instructor_id == instructor_id), Decimal("0.00"))
        adjustment_total = sum((item.amount_delta for item in adjustments if item.instructor_id == instructor_id), Decimal("0.00"))
        paid = sum((item.amount for item in payments if item.instructor_id == instructor_id), Decimal("0.00"))
        totals.append({
            "instructor_id": instructor_id, "teaching_minutes": sum(line.actual_minutes for line in lines if line.instructor_id == instructor_id),
            "lesson_amount": str(base.quantize(CENT)), "adjustments": str(adjustment_total.quantize(CENT)),
            "paid": str(paid.quantize(CENT)),
            "due": str(max((base + adjustment_total - paid).quantize(CENT), Decimal("0.00"))),
        })
    total_due = sum((Decimal(row["due"]) for row in totals), Decimal("0.00"))
    total_paid = sum((item.amount for item in payments), Decimal("0.00"))
    total_amount = sum((line.amount for line in lines), Decimal("0.00")) + sum((item.amount_delta for item in adjustments), Decimal("0.00"))
    return {
        "id": run.id, "start_at": run.start_at, "end_at": run.end_at, "status": run.status,
        "idempotency_key": run.idempotency_key, "created_at": run.created_at,
        "totals": {"teaching_minutes": sum(line.actual_minutes for line in lines), "lesson_amount": str(sum((line.amount for line in lines), Decimal("0.00")).quantize(CENT)),
                   "adjustments": str(sum((item.amount_delta for item in adjustments), Decimal("0.00")).quantize(CENT)),
                   "payable": str(total_amount.quantize(CENT)), "paid": str(total_paid.quantize(CENT)), "due": str(total_due.quantize(CENT))},
        "instructors": totals,
        "lines": [{"id": line.id, "booking_id": line.booking_id, "instructor_id": line.instructor_id,
                   "actual_minutes": line.actual_minutes, "hourly_rate": str(line.hourly_rate), "amount": str(line.amount)} for line in lines],
        "adjustments": [{"id": item.id, "instructor_id": item.instructor_id, "amount_delta": str(item.amount_delta), "reason": item.reason} for item in adjustments],
        "payments": [{"id": item.id, "instructor_id": item.instructor_id, "amount": str(item.amount), "method": item.method,
                      "reference": item.reference, "paid_at": item.paid_at} for item in payments],
    }


def add_payroll_adjustment(db: Session, *, run_id: int, instructor_id: int, amount_delta: Decimal, reason: str, idempotency_key: str, actor_id: int):
    existing = db.scalar(select(PayrollAdjustment).where(PayrollAdjustment.idempotency_key == idempotency_key))
    if existing is not None:
        if existing.run_id != run_id or existing.instructor_id != instructor_id or existing.amount_delta != amount_delta or existing.reason != reason:
            raise HTTPException(status_code=409, detail="Idempotency key was already used for another payroll adjustment.")
        return existing
    run = db.scalar(select(PayrollRun).where(PayrollRun.id == run_id).with_for_update())
    if run is None:
        raise HTTPException(status_code=404, detail="Payroll run not found.")
    if run.status == "paid":
        raise HTTPException(status_code=409, detail="Paid payroll runs are immutable.")
    detail = payroll_run_detail(db, run_id)
    current = next((row for row in detail["instructors"] if row["instructor_id"] == instructor_id), None)
    if current is None:
        raise HTTPException(status_code=404, detail="Instructor is not included in this payroll run.")
    if Decimal(current["due"]) + amount_delta < 0:
        raise HTTPException(status_code=409, detail="Adjustment cannot make payroll due negative or reverse an already-paid amount.")
    adjustment = PayrollAdjustment(
        run_id=run_id, instructor_id=instructor_id, amount_delta=amount_delta,
        reason=reason.strip(), idempotency_key=idempotency_key, created_by_id=actor_id,
    )
    db.add(adjustment)
    try:
        db.flush()
    except IntegrityError as error:
        db.rollback()
        retry = db.scalar(select(PayrollAdjustment).where(PayrollAdjustment.idempotency_key == idempotency_key))
        if retry is not None and retry.run_id == run_id and retry.instructor_id == instructor_id \
                and retry.amount_delta == amount_delta and retry.reason == reason:
            return retry
        raise HTTPException(status_code=409, detail="Idempotency key was already used for another payroll adjustment.") from error
    return adjustment


def record_payroll_payment(db: Session, *, run_id: int, instructor_id: int, amount: Decimal, method: str, reference: str | None, idempotency_key: str, actor_id: int):
    existing = db.scalar(select(PayrollPayment).where(PayrollPayment.idempotency_key == idempotency_key))
    if existing is not None:
        if (existing.run_id != run_id or existing.instructor_id != instructor_id or existing.amount != amount
                or existing.method != method or existing.reference != reference):
            raise HTTPException(status_code=409, detail="Idempotency key was already used for another payroll payment.")
        return existing
    run = db.scalar(select(PayrollRun).where(PayrollRun.id == run_id).with_for_update())
    if run is None:
        raise HTTPException(status_code=404, detail="Payroll run not found.")
    detail = payroll_run_detail(db, run_id)
    instructor = next((row for row in detail["instructors"] if row["instructor_id"] == instructor_id), None)
    if instructor is None:
        raise HTTPException(status_code=404, detail="Instructor is not included in this payroll run.")
    if amount > Decimal(instructor["due"]):
        raise HTTPException(status_code=409, detail="Payroll payment exceeds the instructor's remaining due.")
    payment = PayrollPayment(
        run_id=run_id, instructor_id=instructor_id, amount=amount,
        method=method, reference=reference, idempotency_key=idempotency_key,
        recorded_by_id=actor_id,
    )
    db.add(payment)
    try:
        db.flush()
    except IntegrityError as error:
        db.rollback()
        retry = db.scalar(select(PayrollPayment).where(PayrollPayment.idempotency_key == idempotency_key))
        if retry is not None and retry.run_id == run_id and retry.instructor_id == instructor_id \
                and retry.amount == amount and retry.method == method and retry.reference == reference:
            return retry
        raise HTTPException(status_code=409, detail="Idempotency key was already used for another payroll payment.") from error
    updated = payroll_run_detail(db, run_id)
    run.status = "paid" if Decimal(updated["totals"]["due"]) == 0 else "partial"
    db.flush()
    return payment


def payroll_accrual_summary(db: Session, start_at: datetime, end_at: datetime) -> dict:
    """Accrue teaching at frozen run amounts, then estimate only unposted lessons.

    A run-level correction is recognized once, on the first teaching date of
    that instructor in that run. This keeps adjacent custom ranges additive.
    """
    applicable_rate = select(InstructorRate.hourly_rate).where(
        InstructorRate.instructor_id == TeachingRecord.instructor_id,
        InstructorRate.effective_from <= TeachingRecord.taught_at,
        InstructorRate.effective_to.is_(None) | (InstructorRate.effective_to > TeachingRecord.taught_at),
    ).order_by(InstructorRate.effective_from.desc(), InstructorRate.id.desc()).limit(1).scalar_subquery()
    rows = db.execute(
        select(TeachingRecord.actual_minutes, PayrollLine.amount, applicable_rate)
        .outerjoin(PayrollLine, PayrollLine.teaching_record_id == TeachingRecord.id)
        .where(TeachingRecord.taught_at >= start_at, TeachingRecord.taught_at < end_at,
               TeachingRecord.payable.is_(True), TeachingRecord.approved_at.is_not(None))
    )
    payable = Decimal("0.00")
    missing_rate_count = 0
    for minutes, frozen, rate in rows:
        if frozen is not None:
            payable += frozen
        elif rate is None:
            missing_rate_count += 1
        else:
            payable += (Decimal(minutes) * rate / Decimal("60")).quantize(CENT, rounding=ROUND_HALF_UP)
    first_lesson = (
        select(PayrollLine.run_id, PayrollLine.instructor_id, func.min(TeachingRecord.taught_at).label("first_at"))
        .join(TeachingRecord, TeachingRecord.id == PayrollLine.teaching_record_id)
        .group_by(PayrollLine.run_id, PayrollLine.instructor_id)
        .subquery()
    )
    payable += db.scalar(
        select(func.sum(PayrollAdjustment.amount_delta))
        .join(first_lesson, (first_lesson.c.run_id == PayrollAdjustment.run_id)
              & (first_lesson.c.instructor_id == PayrollAdjustment.instructor_id))
        .where(first_lesson.c.first_at >= start_at, first_lesson.c.first_at < end_at)
    ) or Decimal("0.00")
    paid = db.scalar(select(func.coalesce(func.sum(PayrollPayment.amount), 0)).where(
        PayrollPayment.paid_at >= start_at, PayrollPayment.paid_at < end_at
    )) or Decimal("0.00")
    return {"payroll_due": payable.quantize(CENT), "payroll_paid": Decimal(paid).quantize(CENT),
            "payroll_missing_rate_count": missing_rate_count}


def _cash_line_attribution(db: Session, start_at: datetime, end_at: datetime) -> dict:
    """Attribute cash receipts/refunds to invoice lines using recorded allocations.

    Existing receipts without allocation rows fall back to their invoice_id and
    are counted as missing allocation data. An allocation mismatch is surfaced
    rather than silently treating an unallocated amount as a fee or tax.
    """
    payments = db.scalars(select(Payment).where(
        Payment.paid_at >= start_at, Payment.paid_at < end_at,
    ).order_by(Payment.id)).all()
    if not payments:
        return {
            "by_line": [], "tax_collected": Decimal("0.00"),
            "government_fees_collected": Decimal("0.00"),
            "school_fee_collections": Decimal("0.00"), "other_collections": Decimal("0.00"),
            "unclassified_collections": Decimal("0.00"),
            "allocation_missing_count": 0, "allocation_mismatch_count": 0,
            "allocation_variance": Decimal("0.00"),
        }

    payment_ids = [payment.id for payment in payments]
    allocations = db.scalars(select(PaymentAllocation).where(
        PaymentAllocation.payment_id.in_(payment_ids),
    ).order_by(PaymentAllocation.id)).all()
    allocations_by_payment = defaultdict(list)
    for allocation in allocations:
        allocations_by_payment[allocation.payment_id].append(allocation)

    cash_by_invoice = defaultdict(lambda: Decimal("0.00"))
    allocation_missing_count = 0
    allocation_mismatch_count = 0
    allocation_variance = Decimal("0.00")
    for payment in payments:
        rows = allocations_by_payment.get(payment.id, [])
        sign = Decimal("-1.00") if payment.kind == "refund" else Decimal("1.00")
        if not rows:
            allocation_missing_count += 1
            cash_by_invoice[payment.invoice_id] += sign * Decimal(payment.amount)
            continue
        allocated = sum((Decimal(row.amount) for row in rows), Decimal("0.00"))
        if allocated != Decimal(payment.amount):
            allocation_mismatch_count += 1
            allocation_variance += sign * (Decimal(payment.amount) - allocated)
        assigned = Decimal("0.00")
        for index, row in enumerate(rows):
            amount = Decimal(row.amount)
            if allocated != Decimal(payment.amount):
                if index == len(rows) - 1:
                    amount = Decimal(payment.amount) - assigned
                else:
                    amount = (Decimal(payment.amount) * amount / allocated).quantize(
                        CENT, rounding=ROUND_DOWN,
                    )
                    assigned += amount
            cash_by_invoice[row.invoice_id] += sign * amount

    invoices = {
        invoice.id: invoice
        for invoice in db.scalars(select(Invoice).where(Invoice.id.in_(cash_by_invoice)))
    }
    lines_by_invoice = defaultdict(list)
    lines = db.scalars(select(InvoiceLine).where(
        InvoiceLine.invoice_id.in_(cash_by_invoice),
    ).order_by(InvoiceLine.invoice_id, InvoiceLine.id)).all()
    for line in lines:
        lines_by_invoice[line.invoice_id].append(line)

    grouped = defaultdict(lambda: {
        "gross_collections": Decimal("0.00"),
        "base_collections": Decimal("0.00"),
        "tax_collections": Decimal("0.00"),
    })
    classified = Decimal("0.00")
    for invoice_id, cash in cash_by_invoice.items():
        invoice = invoices.get(invoice_id)
        invoice_lines = lines_by_invoice.get(invoice_id, [])
        denominator = Decimal(invoice.total_amount) if invoice else Decimal("0.00")
        if not invoice_lines or denominator <= 0:
            continue
        assigned = Decimal("0.00")
        for index, line in enumerate(invoice_lines):
            line_total = Decimal(line.total_amount)
            if index == len(invoice_lines) - 1:
                line_cash = cash - assigned
            else:
                line_cash = (cash * line_total / denominator).quantize(CENT, rounding=ROUND_DOWN)
                assigned += line_cash
            line_tax = (line_cash * Decimal(line.tax_amount) / line_total).quantize(
                CENT, rounding=ROUND_HALF_UP
            ) if line_total else Decimal("0.00")
            key = (line.kind, line.description, line.tax_treatment, str(line.tax_rate))
            grouped[key]["gross_collections"] += line_cash
            grouped[key]["tax_collections"] += line_tax
            grouped[key]["base_collections"] += line_cash - line_tax
            classified += line_cash

    rows = [{
        "kind": key[0], "description": key[1], "tax_treatment": key[2], "tax_rate": key[3],
        **{field: amount.quantize(CENT) for field, amount in values.items()},
    } for key, values in sorted(grouped.items())]
    tax_collected = sum((row["tax_collections"] for row in rows), Decimal("0.00"))
    government_fees_collected = sum((row["base_collections"] for row in rows if row["kind"] == "government_fee"), Decimal("0.00"))
    school_fee_collections = sum((row["base_collections"] for row in rows if row["kind"] == "school_fee"), Decimal("0.00"))
    other_collections = sum((row["base_collections"] for row in rows if row["kind"] == "other"), Decimal("0.00"))
    net_payments = sum((Decimal(payment.amount) * (-1 if payment.kind == "refund" else 1) for payment in payments), Decimal("0.00"))
    return {
        "by_line": rows,
        "tax_collected": tax_collected.quantize(CENT),
        "government_fees_collected": government_fees_collected.quantize(CENT),
        "school_fee_collections": school_fee_collections.quantize(CENT),
        "other_collections": other_collections.quantize(CENT),
        "unclassified_collections": (net_payments - classified).quantize(CENT),
        "allocation_missing_count": allocation_missing_count,
        "allocation_mismatch_count": allocation_mismatch_count,
        "allocation_variance": allocation_variance.quantize(CENT),
    }


def summary(db: Session, start_at: datetime, end_at: datetime) -> dict:
    """Reconcile analytics and financial totals to students, bookings and billing."""
    validate_range(start_at, end_at)
    monthly = {
        key: {
            "month": f"{key[0]:04d}-{key[1]:02d}",
            "enrollments": 0,
            "attendance": 0,
            "completions": 0,
            "cancellations": 0,
            "trial_conversions": 0,
            "test_attempts": 0,
            "test_passes": 0,
            "test_outcomes": 0,
            "first_attempt_passes": 0,
            "first_attempt_outcomes": 0,
        }
        for key in _months_in_range(start_at, end_at)
    }

    _add_monthly_values(
        db,
        monthly,
        column=Student.enrolled_at,
        fields={
            "enrollments": func.count(Student.id),
            "trial_conversions": func.sum(case((Student.trial_at.is_not(None), 1), else_=0)),
        },
        where=(Student.enrolled_at >= start_at, Student.enrolled_at < end_at),
    )
    _add_monthly_values(
        db,
        monthly,
        column=Student.test_at,
        fields={
            "test_attempts": func.count(Student.id),
            "test_passes": func.sum(case((Student.test_result == "pass", 1), else_=0)),
            "test_outcomes": func.sum(case((Student.test_result.in_(("pass", "fail")), 1), else_=0)),
        },
        where=(Student.test_at >= start_at, Student.test_at < end_at),
    )

    year, month = _month_columns(db, Booking.start_at)
    booking_rows = db.execute(
        select(
            year,
            month,
            func.sum(case((Booking.status.in_(DELIVERED_STATUSES), 1), else_=0)),
            func.sum(case((Booking.status == "completed", 1), else_=0)),
            func.sum(case((Booking.status == "cancelled", 1), else_=0)),
        )
        .where(
            Booking.student_id.is_not(None),
            Booking.kind.in_(LESSON_KINDS),
            Booking.start_at >= start_at,
            Booking.start_at < end_at,
        )
        .group_by(year, month)
    )
    for row in booking_rows:
        key = _month_key(row[:2])
        if key in monthly:
            monthly[key]["attendance"] = int(row[2] or 0)
            monthly[key]["completions"] = int(row[3] or 0)
            monthly[key]["cancellations"] = int(row[4] or 0)

    first_attempt_year, first_attempt_month = _month_columns(db, TestAttempt.starts_at)
    first_attempt_rows = db.execute(
        select(
            first_attempt_year,
            first_attempt_month,
            func.sum(case((TestAttempt.outcome == "passed", 1), else_=0)),
            func.count(TestAttempt.id),
        )
        .join(LicenceApplication, LicenceApplication.id == TestAttempt.application_id)
        .where(
            TestAttempt.number == 1,
            TestAttempt.outcome.in_(("passed", "failed")),
            TestAttempt.starts_at >= start_at,
            TestAttempt.starts_at < end_at,
        )
        .group_by(first_attempt_year, first_attempt_month)
    )
    for row in first_attempt_rows:
        key = _month_key(row[:2])
        if key in monthly:
            monthly[key]["first_attempt_passes"] = int(row[2] or 0)
            monthly[key]["first_attempt_outcomes"] = int(row[3] or 0)

    month_rows = list(monthly.values())
    totals = {
        field: sum(row[field] for row in month_rows)
        for field in (
            "enrollments", "attendance", "completions", "cancellations",
            "trial_conversions", "test_attempts", "test_passes", "test_outcomes",
            "first_attempt_passes", "first_attempt_outcomes",
        )
    }
    totals["test_pass_rate"] = (
        round(totals["test_passes"] * 100 / totals["test_outcomes"], 2)
        if totals["test_outcomes"] else None
    )
    totals["first_attempt_pass_rate"] = (
        round(totals["first_attempt_passes"] * 100 / totals["first_attempt_outcomes"], 2)
        if totals["first_attempt_outcomes"] else None
    )
    for row in month_rows:
        row["test_pass_rate"] = (
            round(row["test_passes"] * 100 / row["test_outcomes"], 2)
            if row["test_outcomes"] else None
        )
        row["first_attempt_pass_rate"] = (
            round(row["first_attempt_passes"] * 100 / row["first_attempt_outcomes"], 2)
            if row["first_attempt_outcomes"] else None
        )

    billing = billing_service.summary(db, start_at, end_at)
    expenses = db.scalar(
        select(func.coalesce(func.sum(Expense.amount), 0)).where(
            Expense.incurred_at >= start_at,
            Expense.incurred_at < end_at,
        )
    ) or Decimal("0.00")
    expense_categories = [{
        "category": row[0], "amount": Decimal(row[1] or 0).quantize(CENT), "count": int(row[2] or 0),
    } for row in db.execute(
        select(Expense.category, func.sum(Expense.amount), func.count(Expense.id))
        .where(Expense.incurred_at >= start_at, Expense.incurred_at < end_at)
        .group_by(Expense.category).order_by(Expense.category)
    )]
    reimbursement_rows = [{
        "category": row[0], "amount": Decimal(row[1] or 0).quantize(CENT), "count": int(row[2] or 0),
    } for row in db.execute(
        select(Reimbursement.category, func.sum(Reimbursement.amount), func.count(Reimbursement.id))
        .where(Reimbursement.status == "reimbursed", Reimbursement.reimbursed_at >= start_at,
               Reimbursement.reimbursed_at < end_at)
        .group_by(Reimbursement.category).order_by(Reimbursement.category)
    )]
    reimbursements_paid = sum((row["amount"] for row in reimbursement_rows), Decimal("0.00"))
    payroll = payroll_accrual_summary(db, start_at, end_at)
    staff_pay = staffpay.staff_accrual(db, start_at, end_at)
    instructor_due, instructor_paid = payroll["payroll_due"], payroll["payroll_paid"]
    payroll["payroll_due"] += staff_pay["due"]
    payroll["payroll_paid"] += staff_pay["paid"]
    payroll["payroll_missing_rate_count"] += staff_pay["missing_rate_count"]
    revenue = Decimal(billing["revenue"]).quantize(CENT)
    expenses = Decimal(expenses).quantize(CENT)
    payroll_due = Decimal(payroll["payroll_due"]).quantize(CENT)
    payroll_paid = Decimal(payroll["payroll_paid"]).quantize(CENT)
    revenue_by_course = [
        {"course_name": row[0], "source": row[1], "collections": Decimal(row[2] or 0).quantize(CENT)}
        for row in db.execute(
            select(
                Invoice.course_name,
                Invoice.source,
                func.sum(case((Payment.kind == "refund", -Payment.amount), else_=Payment.amount)),
            )
            .join(Payment, Payment.invoice_id == Invoice.id)
            .where(Payment.paid_at >= start_at, Payment.paid_at < end_at)
            .group_by(Invoice.course_name, Invoice.source)
            .order_by(Invoice.course_name, Invoice.source)
        )
    ]
    cash_lines = _cash_line_attribution(db, start_at, end_at)
    gross_collections = db.scalar(select(func.coalesce(func.sum(Payment.amount), 0)).where(
        Payment.kind == "payment", Payment.paid_at >= start_at, Payment.paid_at < end_at,
    )) or Decimal("0.00")
    refunds = db.scalar(select(func.coalesce(func.sum(Payment.amount), 0)).where(
        Payment.kind == "refund", Payment.paid_at >= start_at, Payment.paid_at < end_at,
    )) or Decimal("0.00")
    financials = {
        "revenue": revenue,
        "gross_collections": Decimal(gross_collections).quantize(CENT),
        "refunds": Decimal(refunds).quantize(CENT),
        "net_collections": revenue,
        "outstanding": Decimal(billing["outstanding"]).quantize(CENT),
        "expenses": expenses,
        "payroll_due": payroll_due,
        "payroll_paid": payroll_paid,
        "reimbursements_paid": reimbursements_paid.quantize(CENT),
        "school_fee_collections": cash_lines["school_fee_collections"],
        "other_collections": cash_lines["other_collections"],
        "tax_collected": cash_lines["tax_collected"],
        "government_fees_collected": cash_lines["government_fees_collected"],
        "unclassified_collections": cash_lines["unclassified_collections"],
        "net_income": (revenue - cash_lines["tax_collected"] - cash_lines["government_fees_collected"]
                       - expenses - payroll_paid).quantize(CENT),
        # Cash basis: collected revenue less recorded operating expenses and actual payroll payouts.
        "profitability": (revenue - expenses - payroll_paid).quantize(CENT),
    }

    vehicle_cost_rows = db.execute(
        select(
            Vehicle.id, Vehicle.plate, Vehicle.category, Expense.category,
            func.sum(Expense.amount), func.count(Expense.id),
        )
        .join(VehicleCost, VehicleCost.vehicle_id == Vehicle.id)
        .join(Expense, Expense.id == VehicleCost.expense_id)
        .where(Expense.incurred_at >= start_at, Expense.incurred_at < end_at)
        .group_by(Vehicle.id, Vehicle.plate, Vehicle.category, Expense.category)
        .order_by(Vehicle.plate, Expense.category)
    )
    vehicle_costs = [{
        "vehicle_id": row[0], "plate": row[1], "category": row[2],
        "expense_category": row[3], "amount": Decimal(row[4] or 0).quantize(CENT),
        "count": int(row[5] or 0),
    } for row in vehicle_cost_rows]
    reliability = {}
    incidents = db.execute(
        select(Incident, Vehicle.plate)
        .join(Vehicle, Vehicle.id == Incident.vehicle_id)
        .where(Incident.created_at < end_at, (Incident.resolved_at.is_(None) | (Incident.resolved_at > start_at)))
        .order_by(Incident.created_at)
    )
    for incident, plate in incidents:
        item = reliability.setdefault(incident.vehicle_id, {
            "vehicle_id": incident.vehicle_id, "plate": plate, "breakdowns": 0,
            "downtime_hours": 0.0,
        })
        if incident.created_at >= start_at:
            item["breakdowns"] += 1
        downtime_start = max(_utc(incident.created_at), _utc(start_at))
        downtime_end = min(_utc(incident.resolved_at) if incident.resolved_at else _utc(end_at), _utc(end_at))
        if downtime_end > downtime_start:
            item["downtime_hours"] += (downtime_end - downtime_start).total_seconds() / 3600
    reliability_rows = [{**item, "downtime_hours": round(item["downtime_hours"], 2)} for item in reliability.values()]

    money = lambda v: Decimal(v or 0).quantize(CENT)
    net = case((Payment.kind == "refund", -Payment.amount), else_=Payment.amount)
    paid_in_range = (Payment.paid_at >= start_at, Payment.paid_at < end_at)
    issued = (Invoice.created_at >= start_at, Invoice.created_at < end_at)
    line_sums = (func.sum(InvoiceLine.base_amount), func.sum(InvoiceLine.tax_amount), func.sum(InvoiceLine.total_amount))
    breakdowns = {
        "by_service": [{"service": r[0], "category": r[1], "collections": money(r[2])} for r in db.execute(
            select(Invoice.course_name, Invoice.category, func.sum(net)).join(Payment, Payment.invoice_id == Invoice.id)
            .where(*paid_in_range).group_by(Invoice.course_name, Invoice.category).order_by(Invoice.course_name, Invoice.category))],
        "by_method": [{"method": r[0], "collections": money(r[1])} for r in db.execute(
            select(Payment.method, func.sum(net)).where(*paid_in_range).group_by(Payment.method).order_by(Payment.method))],
        "by_learner": [{"student_id": r[0], "student_name": r[1], "collections": money(r[2])} for r in db.execute(
            select(Payment.student_id, Account.name, func.sum(net)).join(Account, Account.id == Payment.student_id)
            .where(*paid_in_range).group_by(Payment.student_id, Account.name).order_by(Account.name, Payment.student_id))],
        # Invoice-line views are by issue date (accrual), unlike the cash-basis collections above.
        "collections_by_line": cash_lines["by_line"],
        "tax": [{"kind": r[0], "description": r[1], "treatment": r[2], "rate": str(r[3]),
                 "taxable": money(r[4]), "tax": money(r[5])} for r in db.execute(
            select(InvoiceLine.kind, InvoiceLine.description, InvoiceLine.tax_treatment, InvoiceLine.tax_rate,
                   func.sum(InvoiceLine.base_amount), func.sum(InvoiceLine.tax_amount))
            .join(Invoice, Invoice.id == InvoiceLine.invoice_id).where(*issued)
            .group_by(InvoiceLine.kind, InvoiceLine.description, InvoiceLine.tax_treatment, InvoiceLine.tax_rate)
            .order_by(InvoiceLine.kind, InvoiceLine.description, InvoiceLine.tax_treatment, InvoiceLine.tax_rate))],
        "fees": [{"kind": r[0], "description": r[1], "base": money(r[2]), "tax": money(r[3]),
                  "total": money(r[4]), "count": int(r[5] or 0)} for r in db.execute(
            select(InvoiceLine.kind, InvoiceLine.description, *line_sums, func.count(InvoiceLine.id))
            .join(Invoice, Invoice.id == InvoiceLine.invoice_id).where(*issued)
            .group_by(InvoiceLine.kind, InvoiceLine.description)
            .order_by(InvoiceLine.kind, InvoiceLine.description))],
        "expense_categories": expense_categories,
        "reimbursements": reimbursement_rows,
        "payroll": {
            "instructor": {"due": instructor_due, "paid": instructor_paid},
            "staff": {"due": staff_pay["due"], "paid": staff_pay["paid"]},
        },
    }

    return {
        "start_at": start_at,
        "end_at": end_at,
        "breakdowns": breakdowns,
        "totals": totals,
        "financials": financials,
        "revenue_by_course": revenue_by_course,
        "vehicle_costs": vehicle_costs,
        "vehicle_reliability": reliability_rows,
        "financial_basis": {
            "revenue": "Cash collections less refunds, by payment date",
            "outstanding": "Invoice amounts less gross allocated payments and adjustments, by invoice issue date",
            "expenses": "Recorded expenses, by incurred date",
            "payroll_due": "Accrued teaching at frozen payroll amounts or applicable rates, with adjustments on the first instructor lesson in each run",
            "payroll_paid": "Recorded payroll payouts, by payout date",
            "profitability": "Cash-basis revenue less recorded expenses and payroll payouts",
            "gross_collections": "Successful receipts before refunds, by payment date",
            "refunds": "Recorded refunds, by payment date",
            "school_fee_collections": "School-fee line base amounts attributed to receipts net of refunds; tax excluded",
            "other_collections": "Other invoice-line base amounts attributed to receipts net of refunds; tax excluded",
            "tax_collected": "Tax portion attributed to receipt allocations, net of refunds, by payment date; rounded proportionally across invoice lines",
            "government_fees_collected": "Government-fee line base amounts attributed to receipt allocations, net of refunds, by payment date; tax is reported separately",
            "reimbursements_paid": "Approved reimbursement claims marked paid, by reimbursement date; their linked Expense is already included once in expenses by incurred date",
            "net_income": "Net collections less allocated tax and government-fee pass-throughs, recorded expenses by incurred date, and payroll payouts by payment date; reimbursement expenses are not deducted twice",
            "unclassified_collections": "Net collections not attributed to invoice lines; includes legacy invoices without line snapshots",
            "payment_allocation_variance": "Signed receipt amount less recorded allocation total for payments in the selected period",
        },
        "data_quality": {
            "payroll_missing_rate_count": payroll["payroll_missing_rate_count"],
            "payment_allocation_missing_count": cash_lines["allocation_missing_count"],
            "payment_allocation_mismatch_count": cash_lines["allocation_mismatch_count"],
            "payment_allocation_variance": cash_lines["allocation_variance"],
        },
        "monthly": month_rows,
        "instructor_performance": _instructor_performance(db, start_at, end_at),
        "utilization": {
            "instructors": _utilization(db, start_at, end_at, vehicles=False),
            "vehicles": _utilization(db, start_at, end_at, vehicles=True),
        },
    }


def list_expenses(
    db: Session, start_at: datetime, end_at: datetime, limit: int | None = 500
):
    validate_range(start_at, end_at)
    statement = (
        select(Expense)
        .where(Expense.incurred_at >= start_at, Expense.incurred_at < end_at)
        .order_by(Expense.incurred_at.desc(), Expense.id.desc())
    )
    if limit is not None:
        statement = statement.limit(limit)
    return db.scalars(statement).all()


def create_expense(db: Session, payload, actor_id: int) -> Expense:
    expense = Expense(
        category=payload.category.strip(),
        description=payload.description.strip(),
        amount=payload.amount,
        incurred_at=payload.incurred_at,
        created_by_id=actor_id,
    )
    db.add(expense)
    db.flush()
    return expense
