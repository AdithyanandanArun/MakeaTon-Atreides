"""Capacity-constrained theory and simulator session reservations."""

from datetime import UTC, datetime, time, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, case, func, select, text
from sqlalchemy.dialects.postgresql import ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.api.dependencies import DatabaseSession, OperationsUser
from app.db.base import Base
from app.modules.scheduling import service
from app.modules.scheduling.models import RecurringSchedule


SpecialType = Literal["simulator", "theory"]


class SpecialSessionCapacity(Base):
    """Singleton row which serializes reservations against special resources."""

    __tablename__ = "scheduling_special_capacity"
    __table_args__ = (
        CheckConstraint("id = 1", name="singleton"),
        CheckConstraint(
            "simulator_limit > 0 AND theory_limit > 0", name="positive_limits"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    simulator_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    theory_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class SpecialSession(Base):
    """One learner's reservation of a paid simulator/theory course allowance."""

    __tablename__ = "scheduling_special_sessions"
    __table_args__ = (
        CheckConstraint(
            "session_type IN ('simulator', 'theory')", name="valid_session_type"
        ),
        CheckConstraint("end_at > start_at", name="valid_time_range"),
        CheckConstraint(
            "status IN ('reserved', 'completed', 'cancelled')", name="valid_status"
        ),
        ExcludeConstraint(
            ("student_id", "="),
            (text("tstzrange(start_at, end_at, '[)')"), "&&"),
            where=text("status = 'reserved'"),
            using="gist",
            name="excl_special_sessions_student_time",
        ).ddl_if(dialect="postgresql"),
        Index("ix_scheduling_special_type_start", "session_type", "status", "start_at"),
        Index("ix_scheduling_special_student_start", "student_id", "start_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(
        ForeignKey("students.id", ondelete="RESTRICT"), nullable=False
    )
    course_enrolment_id: Mapped[int] = mapped_column(
        ForeignKey("course_enrolments.id", ondelete="RESTRICT"), nullable=False
    )
    session_type: Mapped[str] = mapped_column(String(16), nullable=False)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="reserved", server_default="reserved"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class SpecialSessionCreate(BaseModel):
    session_type: SpecialType
    start_at: AwareDatetime
    end_at: AwareDatetime
    course_enrolment_id: int = Field(gt=0)
    student_id: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def validate_range(self):
        if self.end_at <= self.start_at:
            raise ValueError("end_at must be after start_at")
        return self


class SpecialCapacityUpdate(BaseModel):
    simulator_limit: int = Field(ge=1, le=500)
    theory_limit: int = Field(ge=1, le=500)


class SpecialSessionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    student_id: int
    course_enrolment_id: int
    session_type: str
    start_at: datetime
    end_at: datetime
    status: str
    created_at: datetime


class SpecialCapacityRead(BaseModel):
    session_type: SpecialType
    start_at: datetime
    end_at: datetime
    resource_limit: int
    reserved_capacity: int
    available_capacity: int


router = APIRouter(prefix="/scheduling/special", tags=["special sessions"])


def _staff(user: OperationsUser, *, manager: bool = False) -> None:
    allowed = ("manager",) if manager else ("manager", "staff")
    if user.role not in allowed:
        raise HTTPException(403, "Insufficient permissions.")


def _capacity_row(db, *, lock: bool = False, create: bool = False):
    query = select(SpecialSessionCapacity).where(SpecialSessionCapacity.id == 1)
    if lock:
        query = query.with_for_update()
    row = db.scalar(query)
    if row is None and create:
        row = SpecialSessionCapacity(id=1, simulator_limit=1, theory_limit=1)
        db.add(row)
        db.flush()
    return row or SpecialSessionCapacity(id=1, simulator_limit=1, theory_limit=1)


def _limit(row: SpecialSessionCapacity, session_type: str) -> int:
    return int(
        row.simulator_limit if session_type == "simulator" else row.theory_limit
    )


def _overlapping_sessions(db, session_type: str, start_at: datetime, end_at: datetime):
    return db.scalars(
        select(SpecialSession).where(
            SpecialSession.session_type == session_type,
            SpecialSession.status == "reserved",
            SpecialSession.start_at < end_at,
            SpecialSession.end_at > start_at,
        )
    ).all()


def _peak_usage(rows, start_at: datetime, end_at: datetime) -> int:
    events = []
    for row in rows:
        row_start = row.start_at
        row_end = row.end_at
        if row_start.tzinfo is None:
            row_start = row_start.replace(tzinfo=UTC)
        if row_end.tzinfo is None:
            row_end = row_end.replace(tzinfo=UTC)
        start = max(row_start, start_at)
        end = min(row_end, end_at)
        if start < end:
            # End events sort first so adjacent half-open intervals do not overlap.
            events.extend(((start, 1), (end, -1)))
    active = peak = 0
    for _at, change in sorted(events, key=lambda event: (event[0], event[1])):
        active += change
        peak = max(peak, active)
    return peak


def _validate_special_window(db, start_at: datetime, end_at: datetime) -> None:
    if start_at.tzinfo is None or end_at.tzinfo is None or end_at <= start_at:
        raise HTTPException(422, "A valid timezone-aware session window is required.")
    if end_at - start_at > timedelta(days=1):
        raise HTTPException(422, "A special session cannot exceed 24 hours.")
    settings = service.settings_for(db)
    zone = service._timezone(settings["timezone_name"])
    now = datetime.now(UTC)
    if start_at.astimezone(UTC) < now + timedelta(
        minutes=settings["minimum_notice_minutes"]
    ):
        raise HTTPException(422, "Choose a time with more advance notice.")
    if start_at.astimezone(UTC) > now + timedelta(days=settings["booking_horizon_days"]):
        raise HTTPException(422, "The requested time is beyond the booking horizon.")

    local_start, local_end = start_at.astimezone(zone), end_at.astimezone(zone)
    if local_start.date() != local_end.date():
        raise HTTPException(409, "A special session must be within one school day.")
    schedules = db.scalars(
        select(RecurringSchedule).where(RecurringSchedule.active.is_(True))
    ).all()
    day_schedules = [row for row in schedules if row.weekday == local_start.weekday()]
    windows = (
        [(row.start_time, row.end_time) for row in day_schedules]
        if day_schedules
        else ([(time(6), time(20))] if not schedules else [])
    )
    if not any(opens <= local_start.time() and local_end.time() <= closes for opens, closes in windows):
        raise HTTPException(409, "Choose a time within the school schedule.")


def _lock_student(db, student_id: int):
    from app.modules.students.models import Student

    student = db.scalar(select(Student).where(Student.id == student_id).with_for_update())
    if student is None:
        raise HTTPException(404, "Student not found.")
    return student


def _lock_enrolment(db, *, enrolment_id: int, student_id: int):
    from app.modules.courses.models import CourseEnrolment

    enrolment = db.scalar(
        select(CourseEnrolment)
        .where(
            CourseEnrolment.id == enrolment_id,
            CourseEnrolment.student_id == student_id,
        )
        .with_for_update()
    )
    if enrolment is None:
        raise HTTPException(404, "Course enrolment not found for this student.")
    if enrolment.status != "active":
        raise HTTPException(409, "The course enrolment is not active.")
    return enrolment


def _require_paid_course_allowance(db, enrolment, session_type: str) -> dict:
    """Require both the purchased allowance and a fully-settled matching invoice."""
    from app.modules.billing.models import Invoice, InvoiceAdjustment, Payment

    total = int((enrolment.credits_total or {}).get(session_type, 0))
    remaining = dict(enrolment.credits_remaining or {})
    if total <= 0 or int(remaining.get(session_type, 0)) <= 0:
        raise HTTPException(
            409, f"No {session_type} sessions remain in this course enrolment."
        )

    invoices = db.scalars(
        select(Invoice)
        .where(
            Invoice.enrolment_id == enrolment.id,
            Invoice.student_id == enrolment.student_id,
            Invoice.course_id == enrolment.course_id,
            Invoice.status == "paid",
            Invoice.credits_issued_at.is_not(None),
        )
        .order_by(Invoice.created_at.desc(), Invoice.id.desc())
        .with_for_update()
    ).all()
    for invoice in invoices:
        net_paid = db.scalar(
            select(
                func.coalesce(
                    func.sum(
                        case(
                            (Payment.kind == "refund", -Payment.amount),
                            else_=Payment.amount,
                        )
                    ),
                    0,
                )
            ).where(Payment.invoice_id == invoice.id)
        ) or 0
        adjustment_total = db.scalar(
            select(func.coalesce(func.sum(InvoiceAdjustment.amount_delta), 0)).where(
                InvoiceAdjustment.invoice_id == invoice.id
            )
        ) or 0
        if net_paid >= invoice.total_amount + adjustment_total:
            return remaining
    raise HTTPException(409, "A fully paid course invoice is required for this session.")


def create_special_session(db, user: OperationsUser, request: SpecialSessionCreate):
    if user.role == "student":
        if request.student_id is not None and request.student_id != user.id:
            raise HTTPException(403, "Students can only book special sessions for themselves.")
        student_id = user.id
    elif user.role in ("manager", "staff"):
        if request.student_id is None:
            raise HTTPException(422, "Choose a student for this special session.")
        student_id = request.student_id
    else:
        raise HTTPException(403, "This account cannot create special sessions.")

    _validate_special_window(db, request.start_at, request.end_at)
    start_at = request.start_at.astimezone(UTC)
    end_at = request.end_at.astimezone(UTC)
    _lock_student(db, student_id)
    from app.modules.identity.models import OperationsAccount
    if not db.scalar(select(OperationsAccount.active).where(OperationsAccount.id == student_id)):
        raise HTTPException(409, "A suspended student cannot reserve sessions.")
    # The singleton capacity row is the transaction lock for concurrent class
    # allocations. Migrated databases seed it before any request can reserve.
    capacities = _capacity_row(db, lock=True, create=True)
    enrolment = _lock_enrolment(
        db, enrolment_id=request.course_enrolment_id, student_id=student_id
    )
    remaining = _require_paid_course_allowance(db, enrolment, request.session_type)

    if service._booking_conflict(
        db,
        student_id=student_id,
        start_at=start_at,
        end_at=end_at,
    ):
        raise HTTPException(409, "The student already has an overlapping booking or session.")

    overlaps = _overlapping_sessions(
        db, request.session_type, start_at, end_at
    )
    if _peak_usage(overlaps, start_at, end_at) >= _limit(
        capacities, request.session_type
    ):
        raise HTTPException(409, f"No {request.session_type} resource is available then.")

    remaining[request.session_type] = int(remaining[request.session_type]) - 1
    enrolment.credits_remaining = remaining
    row = SpecialSession(
        student_id=student_id,
        course_enrolment_id=enrolment.id,
        session_type=request.session_type,
        start_at=start_at,
        end_at=end_at,
        status="reserved",
    )
    db.add(row)
    db.flush()
    return row


def change_special_session_status(db, row, user: OperationsUser, status_value: str):
    if user.role == "student":
        if user.id != row.student_id:
            raise HTTPException(403, "This session is not assigned to your account.")
        if status_value != "cancelled":
            raise HTTPException(403, "Students may only cancel their own sessions.")
    elif user.role in ("manager", "staff"):
        pass
    else:
        raise HTTPException(403, "This account cannot update special sessions.")
    if status_value == "completed" and user.role not in ("manager", "staff"):
        raise HTTPException(403, "Only staff may complete a special session.")
    if row.status == status_value:
        return row
    if row.status != "reserved":
        raise HTTPException(409, "Only a reserved special session can be updated.")

    start = row.start_at if row.start_at.tzinfo else row.start_at.replace(tzinfo=UTC)
    if status_value == "completed" and start > datetime.now(UTC):
        raise HTTPException(409, "A future session cannot be completed.")
    if user.role == "student" and start <= datetime.now(UTC):
        raise HTTPException(409, "A session that has started cannot be cancelled.")
    _lock_student(db, row.student_id)
    _capacity_row(db, lock=True, create=True)
    row.status = status_value
    if status_value == "cancelled":
        from app.modules.courses.models import CourseEnrolment

        enrolment = db.scalar(
            select(CourseEnrolment)
            .where(CourseEnrolment.id == row.course_enrolment_id)
            .with_for_update()
        )
        if enrolment is not None and enrolment.status == "active":
            total = int((enrolment.credits_total or {}).get(row.session_type, 0))
            remaining = dict(enrolment.credits_remaining or {})
            remaining[row.session_type] = min(
                total, int(remaining.get(row.session_type, 0)) + 1
            )
            enrolment.credits_remaining = remaining
    db.flush()
    return row


@router.get("/capacity", response_model=SpecialCapacityRead)
def special_capacity(
    db: DatabaseSession,
    user: OperationsUser,
    session_type: SpecialType,
    start_at: AwareDatetime,
    end_at: AwareDatetime,
):
    if user.role not in ("student", "manager", "staff"):
        raise HTTPException(403, "This account cannot view special-session capacity.")
    _validate_special_window(db, start_at, end_at)
    start_at = start_at.astimezone(UTC)
    end_at = end_at.astimezone(UTC)
    capacities = _capacity_row(db)
    overlapping = _overlapping_sessions(db, session_type, start_at, end_at)
    limit = _limit(capacities, session_type)
    used = _peak_usage(overlapping, start_at, end_at)
    return SpecialCapacityRead(
        session_type=session_type,
        start_at=start_at,
        end_at=end_at,
        resource_limit=limit,
        reserved_capacity=used,
        available_capacity=max(0, limit - used),
    )


@router.put("/capacity", response_model=dict)
def update_special_capacity(
    request: SpecialCapacityUpdate, db: DatabaseSession, user: OperationsUser
):
    _staff(user, manager=True)
    row = _capacity_row(db, lock=True, create=True)
    now = datetime.now(UTC)
    active = db.scalars(
        select(SpecialSession).where(SpecialSession.status == "reserved")
    ).all()
    for session_type, new_limit in (
        ("simulator", request.simulator_limit),
        ("theory", request.theory_limit),
    ):
        sessions = [item for item in active if item.session_type == session_type]
        if _peak_usage(sessions, now, datetime.max.replace(tzinfo=UTC)) > new_limit:
            raise HTTPException(
                409, f"The {session_type} limit cannot be lower than existing reservations."
            )
    row.simulator_limit = request.simulator_limit
    row.theory_limit = request.theory_limit
    db.flush()
    service.commit_or_conflict(db)
    return {
        "simulator_limit": row.simulator_limit,
        "theory_limit": row.theory_limit,
        "updated_at": row.updated_at,
    }


@router.post(
    "/sessions", response_model=SpecialSessionRead, status_code=status.HTTP_201_CREATED
)
def create_session(
    request: SpecialSessionCreate, db: DatabaseSession, user: OperationsUser
):
    row = create_special_session(db, user, request)
    service.commit_or_conflict(db)
    return row


@router.get("/sessions", response_model=list[SpecialSessionRead])
def list_sessions(
    db: DatabaseSession,
    user: OperationsUser,
    start_at: AwareDatetime | None = None,
    end_at: AwareDatetime | None = None,
    session_type: SpecialType | None = None,
    student_id: int | None = Query(default=None, gt=0),
):
    if (start_at is None) != (end_at is None):
        raise HTTPException(422, "Supply both start_at and end_at.")
    if start_at is not None and end_at is not None and end_at <= start_at:
        raise HTTPException(422, "end_at must be after start_at.")
    query = select(SpecialSession)
    if user.role == "student":
        if student_id is not None and student_id != user.id:
            raise HTTPException(403, "Students can only view their own sessions.")
        query = query.where(SpecialSession.student_id == user.id)
    elif user.role in ("manager", "staff"):
        if student_id is not None:
            query = query.where(SpecialSession.student_id == student_id)
    else:
        raise HTTPException(403, "This account cannot view special sessions.")
    if start_at is not None and end_at is not None:
        query = query.where(
            SpecialSession.start_at < end_at,
            SpecialSession.end_at > start_at,
        )
    if session_type is not None:
        query = query.where(SpecialSession.session_type == session_type)
    return db.scalars(
        query.order_by(SpecialSession.start_at, SpecialSession.id).limit(200)
    ).all()


@router.post("/sessions/{session_id}/cancel", response_model=SpecialSessionRead)
def cancel_session(session_id: int, db: DatabaseSession, user: OperationsUser):
    row = db.scalar(
        select(SpecialSession).where(SpecialSession.id == session_id).with_for_update()
    )
    if row is None:
        raise HTTPException(404, "Special session not found.")
    result = change_special_session_status(db, row, user, "cancelled")
    service.commit_or_conflict(db)
    return result


@router.post("/sessions/{session_id}/complete", response_model=SpecialSessionRead)
def complete_session(session_id: int, db: DatabaseSession, user: OperationsUser):
    _staff(user)
    row = db.scalar(
        select(SpecialSession).where(SpecialSession.id == session_id).with_for_update()
    )
    if row is None:
        raise HTTPException(404, "Special session not found.")
    result = change_special_session_status(db, row, user, "completed")
    service.commit_or_conflict(db)
    return result
