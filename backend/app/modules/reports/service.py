"""Build date-bounded operational summaries from their source records."""

from datetime import datetime
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import case, extract, func, select
from sqlalchemy.orm import Session

from app.modules.billing import service as billing_service
from app.modules.identity.models import OperationsAccount as Account
from app.modules.instructors.models import Instructor
from app.modules.reports.models import Expense
from app.modules.scheduling.models import Booking
from app.modules.students.models import Student
from app.modules.fleet.models import Vehicle

CENT = Decimal("0.01")
DELIVERED_STATUSES = ("attended", "completed")
SCHEDULED_STATUSES = ("confirmed", "attended", "completed", "no_show")
LESSON_KINDS = ("trial", "practical", "test")


def validate_range(start_at: datetime, end_at: datetime) -> None:
    if start_at >= end_at:
        raise HTTPException(status_code=422, detail="start_at must be earlier than end_at.")


def _month_key(value) -> tuple[int, int]:
    return int(value[0]), int(value[1])


def _months_in_range(start_at: datetime, end_at: datetime) -> list[tuple[int, int]]:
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


def _month_columns(column):
    return extract("year", column), extract("month", column)


def _add_monthly_values(db: Session, monthly: dict, *, column, fields: dict, where) -> None:
    year, month = _month_columns(column)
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

    year, month = _month_columns(Booking.start_at)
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

    month_rows = list(monthly.values())
    totals = {
        field: sum(row[field] for row in month_rows)
        for field in (
            "enrollments", "attendance", "completions", "cancellations",
            "trial_conversions", "test_attempts", "test_passes", "test_outcomes",
        )
    }
    totals["test_pass_rate"] = (
        round(totals["test_passes"] * 100 / totals["test_outcomes"], 2)
        if totals["test_outcomes"] else None
    )
    for row in month_rows:
        row["test_pass_rate"] = (
            round(row["test_passes"] * 100 / row["test_outcomes"], 2)
            if row["test_outcomes"] else None
        )

    billing = billing_service.summary(db, start_at, end_at)
    expenses = db.scalar(
        select(func.coalesce(func.sum(Expense.amount), 0)).where(
            Expense.incurred_at >= start_at,
            Expense.incurred_at < end_at,
        )
    ) or Decimal("0.00")
    revenue = Decimal(billing["revenue"]).quantize(CENT)
    expenses = Decimal(expenses).quantize(CENT)
    financials = {
        "revenue": revenue,
        "outstanding": Decimal(billing["outstanding"]).quantize(CENT),
        "expenses": expenses,
        # Cash-basis profitability: paid revenue less incurred expenses.
        "profitability": (revenue - expenses).quantize(CENT),
    }

    return {
        "start_at": start_at,
        "end_at": end_at,
        "totals": totals,
        "financials": financials,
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
