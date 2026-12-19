"""Recovery endpoints; mounted by the application orchestrator at /api/v1."""
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import AwareDatetime, BaseModel, Field, model_validator
from sqlalchemy import select

from app.api.dependencies import DatabaseSession, OperationsUser, staff
from app.modules.audit.service import record_change
from app.modules.fleet.models import Vehicle
from app.modules.fleet.service import eligible_vehicle, open_incident
from app.modules.identity.models import OperationsAccount
from app.modules.instructors.models import Instructor, InstructorAvailabilityBlock, VehicleTransmission
from app.modules.scheduling.policy import get_policy
from app.modules.instructors.service import eligible
from app.modules.notifications.service import notify_student
from app.modules.scheduling.models import Booking, SchedulingEvent
from app.modules.scheduling.service import _validate_window, cancel_booking, commit_or_conflict
from app.modules.routes.service import revoke_home_approvals_for_booking
from app.modules.licensing.models import TestAttempt
from .models import RecoveryCase, RecoverySettings

router = APIRouter(prefix="/recovery", tags=["recovery"])
ACTIVE = ("confirmed", "attended")


def utc(dt):
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


class Report(BaseModel):
    kind: Literal["breakdown", "sickness", "emergency"]
    vehicle_id: int | None = None
    instructor_id: int | None = None
    start_at: AwareDatetime
    end_at: AwareDatetime | None = None
    details: str = Field(min_length=1, max_length=240)

    @model_validator(mode="after")
    def validate_resource(self):
        if self.kind == "breakdown":
            if self.vehicle_id is None or self.instructor_id is not None or self.end_at is not None:
                raise ValueError("Breakdowns require only a vehicle; the incident stays open until resolved.")
        elif self.instructor_id is None or self.vehicle_id is not None or self.end_at is None or self.end_at <= self.start_at:
            raise ValueError("Absences require an instructor and a valid end time.")
        return self


class Settings(BaseModel):
    reserve_vehicle_ids: list[int] = Field(default_factory=list, max_length=100)
    reserve_instructor_ids: list[int] = Field(default_factory=list, max_length=100)


class Approval(BaseModel):
    learner_confirmation: bool = False
    vehicle_id: int
    instructor_id: int | None = None
    start_at: AwareDatetime


def notify(db, rows, title, body):
    ids = set(db.scalars(select(OperationsAccount.id).where(OperationsAccount.active, OperationsAccount.role == "manager")))
    for row in rows:
        ids.update(i for i in (row.student_id, row.instructor_id) if i is not None)
    for recipient in ids:
        notify_student(db, recipient, "lesson_booking", title, body)


def affected(db, case):
    query = select(Booking).where(Booking.status.in_(ACTIVE), Booking.kind != "maintenance", Booking.end_at > datetime.now(UTC), Booking.end_at > case.start_at)
    if case.vehicle_id:
        query = query.where(Booking.vehicle_id == case.vehicle_id)
    else:
        query = query.where(Booking.instructor_id == case.instructor_id, Booking.start_at < case.end_at)
    return list(db.scalars(query.order_by(Booking.start_at, Booking.id)))


def group(db, case, booking_id, lock=False):
    rows = affected(db, case)
    row = next((b for b in rows if b.id == booking_id), None)
    if not row:
        raise HTTPException(404, "Affected booking not found.")
    key = row.session_id or row.id
    q = select(Booking).where(Booking.status.in_(ACTIVE), (Booking.session_id == key) | ((Booking.id == key) & (Booking.session_id.is_(None)))).order_by(Booking.id)
    if lock:
        q = q.with_for_update().execution_options(populate_existing=True)
    result = list(db.scalars(q))
    if not result or any(b.status not in ACTIVE or (case.vehicle_id is not None and b.vehicle_id != case.vehicle_id) or (case.instructor_id is not None and b.instructor_id != case.instructor_id) for b in result):
        raise HTTPException(409, "The session changed; refresh recovery.")
    return result


def available(db, rows, vehicle_id, instructor_id, start, *, lock=False):
    first = rows[0]
    start = utc(start)
    from app.modules.scheduling.service import _physical_conflict, _check_physical_window
    from app.modules.scheduling.physical import PhysicalReservation
    key = first.session_id or first.id
    reservation = db.get(PhysicalReservation, key, with_for_update=lock)
    shift = start - utc(first.start_at)
    turn_end = utc(first.end_at) + shift
    if reservation:
        start = utc(reservation.start_at) + shift
        end = utc(reservation.end_at) + shift
    else:
        end = max(utc(row.end_at) for row in rows) + shift
    if _physical_conflict(db, start, end, instructor_id, vehicle_id, key):
        raise HTTPException(409, "A replacement resource is already reserved.")
    if shift:
        _check_physical_window(db, start, end, first.category)
    start_turn = utc(first.start_at) + shift
    if shift:
        if utc(first.start_at) <= datetime.now(UTC):
            raise HTTPException(409, "An ongoing session cannot be moved to another time.")
        _validate_window(start_turn, turn_end, first.kind, db, first.category, refresher=(turn_end-start_turn == timedelta(minutes=60)))
    if lock:
        # Scheduling acquires instructor before vehicle. All allocations use these rows.
        if instructor_id is not None:
            db.scalar(select(Instructor.id).where(Instructor.id == instructor_id).with_for_update())
        db.scalar(select(Vehicle.id).where(Vehicle.id == vehicle_id).with_for_update())
    vehicle = db.scalar(select(Vehicle).where(Vehicle.id == vehicle_id, Vehicle.category == first.category, eligible_vehicle(end)).execution_options(populate_existing=True))
    if not vehicle:
        raise HTTPException(409, "Vehicle is unavailable or incompatible.")
    if first.kind in ("trial", "practical") and instructor_id is None:
        raise HTTPException(409, "An instructor is required.")
    if instructor_id is not None and not eligible(db, instructor_id, first.category, start, end):
        raise HTTPException(409, "Instructor is unavailable or incompatible.")
    from app.modules.scheduling.special import SpecialSession
    ids = [b.id for b in rows]
    conflicts = db.scalars(select(Booking).where(Booking.id.not_in(ids), Booking.status.in_(ACTIVE), Booking.start_at < end, Booking.end_at > start)).all()
    students = {b.student_id for b in rows if b.student_id is not None}
    if any(b.vehicle_id == vehicle_id or (instructor_id is not None and b.instructor_id == instructor_id) or b.student_id in students for b in conflicts):
        raise HTTPException(409, "A resource or student has another booking at this time.")
    if students and db.scalar(select(SpecialSession.id).where(SpecialSession.student_id.in_(students), SpecialSession.status == "reserved", SpecialSession.start_at < end, SpecialSession.end_at > start).limit(1)):
        raise HTTPException(409, "A student has another session at this time.")
    return end


@router.post("/reports", status_code=201)
def report(data: Report, db: DatabaseSession, user: OperationsUser):
    if user.role != "instructor":
        staff(user)
    if user.role == "instructor" and data.instructor_id is not None and data.instructor_id != user.id:
        raise HTTPException(403, "Instructors can report only their own absence.")
    if data.kind == "breakdown":
        if utc(data.start_at) > datetime.now(UTC):
            raise HTTPException(422, "A breakdown cannot start in the future.")
        if user.role == "instructor" and not db.scalar(select(Booking.id).where(Booking.instructor_id == user.id, Booking.vehicle_id == data.vehicle_id, Booking.status.in_(ACTIVE), Booking.end_at > datetime.now(UTC)).limit(1)):
            raise HTTPException(403, "Instructors may report vehicles assigned to their active or future bookings.")
        vehicle = db.get(Vehicle, data.vehicle_id, with_for_update=True)
        if not vehicle:
            raise HTTPException(404, "Vehicle not found.")
        incident = open_incident(db, vehicle, user.id, data.details, "high")
        case = RecoveryCase(kind=data.kind, vehicle_id=vehicle.id, incident_id=incident.id, start_at=datetime.now(UTC))
    else:
        instructor = db.get(Instructor, data.instructor_id, with_for_update=True)
        if not instructor:
            raise HTTPException(404, "Instructor not found.")
        block = InstructorAvailabilityBlock(instructor_id=instructor.id, start_at=data.start_at, end_at=data.end_at, reason=data.details)
        db.add(block)
        db.flush()
        case = RecoveryCase(kind=data.kind, instructor_id=instructor.id, block_id=block.id, start_at=data.start_at, end_at=data.end_at)
    db.add(case)
    db.flush()
    rows = affected(db, case)
    notify(db, rows, "Session disruption", f"Recovery case #{case.id}: {len(rows)} bookings need review.")
    record_change(db, db.info.get("actor_id"), "recovery.reported", "recovery_case", case.id)
    commit_or_conflict(db)
    return {"id": case.id, "affected_booking_ids": [r.id for r in rows]}


@router.get("/queue")
def queue(db: DatabaseSession, user: OperationsUser):
    staff(user)
    result = []
    for case in db.scalars(select(RecoveryCase).order_by(RecoveryCase.id.desc())):
        rows = affected(db, case)
        for row in rows:
            result.append({"case_id": case.id, "kind": case.kind, "booking_id": row.id, "session_id": row.session_id or row.id, "start_at": row.start_at, "end_at": row.end_at, "vehicle_id": row.vehicle_id, "instructor_id": row.instructor_id, "student_id": row.student_id})
    return result


@router.get("/settings")
def get_settings(db: DatabaseSession, user: OperationsUser):
    staff(user)
    row = db.get(RecoverySettings, 1)
    return {"reserve_vehicle_ids": row.reserve_vehicle_ids if row else [], "reserve_instructor_ids": row.reserve_instructor_ids if row else []}


@router.put("/settings")
def put_settings(data: Settings, db: DatabaseSession, user: OperationsUser):
    staff(user, manager=True)
    if len(set(data.reserve_vehicle_ids)) != len(data.reserve_vehicle_ids) or len(set(data.reserve_instructor_ids)) != len(data.reserve_instructor_ids):
        raise HTTPException(422, "Reserve IDs must be unique.")
    if len(list(db.scalars(select(Vehicle.id).where(Vehicle.id.in_(data.reserve_vehicle_ids))))) != len(data.reserve_vehicle_ids) or len(list(db.scalars(select(Instructor.id).where(Instructor.id.in_(data.reserve_instructor_ids))))) != len(data.reserve_instructor_ids):
        raise HTTPException(422, "A reserve resource does not exist.")
    row = db.get(RecoverySettings, 1, with_for_update=True)
    if not row:
        row = RecoverySettings(id=1)
        db.add(row)
    row.reserve_vehicle_ids, row.reserve_instructor_ids = data.reserve_vehicle_ids, data.reserve_instructor_ids
    record_change(db, db.info.get("actor_id"), "recovery.settings_changed", "recovery_settings", 1)
    commit_or_conflict(db)
    return data


def case_or_404(db, case_id):
    case = db.get(RecoveryCase, case_id)
    if not case:
        raise HTTPException(404, "Recovery case not found.")
    return case


@router.get("/cases/{case_id}/bookings/{booking_id}/options")
def options(case_id: int, booking_id: int, db: DatabaseSession, user: OperationsUser):
    staff(user)
    rows = group(db, case_or_404(db, case_id), booking_id)
    first = rows[0]
    settings = db.get(RecoverySettings, 1)
    policy = get_policy(db)
    reserve_v = set(settings.reserve_vehicle_ids if settings else []) | set(policy.emergency_vehicle_ids)
    reserve_i = set(settings.reserve_instructor_ids if settings else []) | set(policy.emergency_instructor_ids)
    vehicles = list(db.scalars(select(Vehicle.id).where(Vehicle.category == first.category).order_by(Vehicle.id)))
    instructors = list(db.scalars(select(Instructor.id).order_by(Instructor.id))) if first.instructor_id is not None else [None]
    # Nearby searches are bounded to the next 24 hours; same-time options always rank first.
    start = utc(first.start_at)
    candidates = []
    offsets = [0] + [n for n in range(30, 24 * 60 + 1, 30)]
    for minutes in offsets:
        candidate_start = start + timedelta(minutes=minutes)
        for iid in instructors:
            for vid in vehicles:
                try:
                    available(db, rows, vid, iid, candidate_start)
                except HTTPException:
                    continue
                candidates.append({"vehicle_id": vid, "instructor_id": iid, "start_at": candidate_start, "same_time": minutes == 0, "reserve": vid in reserve_v or iid in reserve_i, "minutes_later": minutes})
        if len(candidates) >= 50:
            break
    candidates.sort(key=lambda c: (not c["same_time"], c["minutes_later"], c["instructor_id"] != first.instructor_id, c["reserve"], c["vehicle_id"] != first.vehicle_id, c["vehicle_id"], c["instructor_id"] or 0))
    return candidates[:50]


@router.post("/cases/{case_id}/bookings/{booking_id}/approve")
def approve(case_id: int, booking_id: int, data: Approval, db: DatabaseSession, user: OperationsUser):
    staff(user)
    case = case_or_404(db, case_id)
    rows = group(db, case, booking_id, lock=True)
    first = rows[0]
    old_gear = db.get(VehicleTransmission, first.vehicle_id)
    new_gear = db.get(VehicleTransmission, data.vehicle_id)
    changed = (utc(data.start_at) != utc(first.start_at)
               or data.instructor_id != first.instructor_id
               or getattr(old_gear, "transmission", None) != getattr(new_gear, "transmission", None))
    if changed and not data.learner_confirmation:
        raise HTTPException(409, "Confirm the change with every affected learner before approving.")
    # Lock student rows as the regular and special-session booking paths do.
    from app.modules.students.models import Student
    for student_id in sorted({r.student_id for r in rows if r.student_id is not None}):
        db.scalar(select(Student.id).where(Student.id == student_id).with_for_update())
    available(db, rows, data.vehicle_id, data.instructor_id, data.start_at, lock=True)
    from app.modules.scheduling.physical import PhysicalReservation
    shift = utc(data.start_at) - utc(rows[0].start_at)
    reservation = db.get(PhysicalReservation, rows[0].session_id or rows[0].id)
    if reservation:
        reservation.vehicle_id, reservation.instructor_id = data.vehicle_id, data.instructor_id
        reservation.start_at, reservation.end_at = utc(reservation.start_at) + shift, utc(reservation.end_at) + shift
    original_instructors = {r.instructor_id for r in rows if r.instructor_id}
    for row in rows:
        old = {"vehicle_id": row.vehicle_id, "instructor_id": row.instructor_id, "start_at": utc(row.start_at).isoformat()}
        revoke_home_approvals_for_booking(db, row)
        row.vehicle_id, row.instructor_id, row.start_at, row.end_at = data.vehicle_id, data.instructor_id, utc(row.start_at) + shift, utc(row.end_at) + shift
        for attempt in db.scalars(select(TestAttempt).where(TestAttempt.booking_id == row.id, TestAttempt.outcome.is_(None)).with_for_update()):
            attempt.vehicle_id = data.vehicle_id
        db.add(SchedulingEvent(booking_id=row.id, student_id=row.student_id, event_type="recovery.approved", payload={"case_id": case.id, "learner_confirmation": data.learner_confirmation, "from": old, "vehicle_id": data.vehicle_id, "instructor_id": data.instructor_id, "start_at": data.start_at.isoformat()}))
    notify(db, rows, "Recovery approved", f"Recovery case #{case.id}: session updated to {data.start_at.isoformat()}.")
    for iid in original_instructors - {data.instructor_id}:
        notify_student(db, iid, "lesson_booking", "Session reassigned", f"Recovery case #{case.id}: session reassigned.")
    record_change(db, db.info.get("actor_id"), "recovery.approved", "recovery_case", case.id)
    commit_or_conflict(db)
    return {"booking_ids": [r.id for r in rows]}


@router.post("/cases/{case_id}/bookings/{booking_id}/cancel")
def cancel(case_id: int, booking_id: int, db: DatabaseSession, user: OperationsUser):
    staff(user)
    case = case_or_404(db, case_id)
    rows = group(db, case, booking_id, lock=True)
    if any(r.status != "confirmed" for r in rows):
        raise HTTPException(409, "Only confirmed sessions can be cancelled.")
    for row in rows:
        cancel_booking(db, row, user)
    notify(db, rows, "School cancellation", f"Recovery case #{case.id}: session cancelled by the school.")
    record_change(db, db.info.get("actor_id"), "recovery.cancelled", "recovery_case", case.id)
    commit_or_conflict(db)
    return {"booking_ids": [r.id for r in rows]}
