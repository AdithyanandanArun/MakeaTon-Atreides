"""Recovery endpoints; mounted by the application orchestrator at /api/v1."""
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import AwareDatetime, BaseModel, Field, model_validator
from sqlalchemy import func, select, update

from app.api.dependencies import CurrentUser, DatabaseSession, OperationsUser, staff
from app.modules.audit.service import record_change
from app.modules.fleet.models import Vehicle
from app.modules.fleet.service import eligible_vehicle, open_incident
from app.modules.identity.models import Account, OperationsAccount, Role
from app.modules.instructors.models import Instructor, InstructorAvailabilityBlock
from app.modules.scheduling.policy import get_policy
from app.modules.instructors.service import eligible
from app.modules.notifications.service import notify_student
from app.modules.scheduling.models import Booking, SchedulingEvent
from app.modules.scheduling.service import _validate_window, cancel_booking, commit_or_conflict
from app.modules.routes.service import revoke_home_approvals_for_booking
from app.modules.licensing.models import TestAttempt
from app.modules.students.models import Student
from .models import RecoveryCase, RecoveryProposal, RecoveryProposalSeat, RecoverySettings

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
    # Legacy payload values are accepted so old clients receive a useful server
    # response, but this boolean is never treated as learner consent.
    learner_confirmation: bool = False
    vehicle_id: int | None = None
    instructor_id: int | None = None
    start_at: AwareDatetime | None = None


class ProposalInput(BaseModel):
    vehicle_id: int = Field(gt=0)
    instructor_id: int | None = Field(default=None, gt=0)
    start_at: AwareDatetime


class TransferInput(BaseModel):
    target_session_id: int = Field(gt=0)


class ConsentInput(BaseModel):
    decision: Literal["accepted", "declined"]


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
    q = select(Booking).where(Booking.status.in_(ACTIVE), (Booking.session_id == key) | ((Booking.id == key) & (Booking.session_id.is_(None)))).order_by(Booking.start_at, Booking.id)
    if lock:
        q = q.with_for_update().execution_options(populate_existing=True)
    result = list(db.scalars(q))
    if (not result
            or any((b.session_id or b.id) != key for b in result)
            or len({b.vehicle_id for b in result}) != 1
            or len({b.instructor_id for b in result}) != 1
            or len({b.category for b in result}) != 1
            or len({b.kind for b in result}) != 1
            or any(b.status not in ACTIVE
                   or (case.vehicle_id is not None and b.vehicle_id != case.vehicle_id)
                   or (case.instructor_id is not None and b.instructor_id != case.instructor_id)
                   for b in result)):
        raise HTTPException(409, "The session changed; refresh recovery.")
    return result


def _proposal_seats(db, proposal, *, lock=False):
    query = select(RecoveryProposalSeat).where(
        RecoveryProposalSeat.proposal_id == proposal.id
    ).order_by(RecoveryProposalSeat.booking_id)
    if lock:
        query = query.with_for_update()
    return list(db.scalars(query))


def _snapshot_matches(proposal, rows, seats):
    """Require exactly the same occupied session seats and source assignment."""
    if {seat.booking_id for seat in seats} != {row.id for row in rows}:
        return False
    by_booking = {seat.booking_id: seat for seat in seats}
    first = rows[0]
    if (proposal.session_id != (first.session_id or first.id)
            or proposal.original_vehicle_id != first.vehicle_id
            or proposal.original_instructor_id != first.instructor_id
            or utc(proposal.original_start_at) != utc(first.start_at)):
        return False
    return all(
        by_booking[row.id].student_id == row.student_id
        and by_booking[row.id].original_vehicle_id == row.vehicle_id
        and by_booking[row.id].original_instructor_id == row.instructor_id
        and utc(by_booking[row.id].original_start_at) == utc(row.start_at)
        and utc(by_booking[row.id].original_end_at) == utc(row.end_at)
        for row in rows
    )


def _mark_stale(db, proposal, message):
    proposal.status = "stale"
    proposal.resolved_at = datetime.now(UTC)
    record_change(db, db.info.get("actor_id"), "recovery.proposal_stale",
                  "recovery_proposal", proposal.id)
    commit_or_conflict(db)
    raise HTTPException(409, message)


def _active_proposal(db, case_id, session_id, *, lock=False):
    query = select(RecoveryProposal).where(
        RecoveryProposal.case_id == case_id,
        RecoveryProposal.session_id == session_id,
        RecoveryProposal.status.in_(("pending", "declined", "stale")),
    ).order_by(RecoveryProposal.id.desc())
    if lock:
        query = query.with_for_update()
    return db.scalars(query).first()


def _proposal_payload(db, proposal, *, include_seats):
    seats = _proposal_seats(db, proposal)
    changed = [seat for seat in seats if seat.decision != "not_required"]
    payload = {
        "id": proposal.id,
        "case_id": proposal.case_id,
        "session_id": proposal.session_id,
        "status": proposal.status,
        "target_session_id": proposal.target_session_id,
        "vehicle_id": proposal.vehicle_id,
        "instructor_id": proposal.instructor_id,
        "start_at": proposal.start_at,
        "required_consents": len(changed),
        "accepted_consents": sum(seat.decision == "accepted" for seat in changed),
        "pending_consents": sum(seat.decision == "pending" for seat in changed),
        "declined_consents": sum(seat.decision == "declined" for seat in changed),
    }
    if include_seats:
        payload["seats"] = [
            {
                "booking_id": seat.booking_id,
                "student_id": seat.student_id,
                "decision": seat.decision,
                "original_start_at": seat.original_start_at,
                "proposed_start_at": seat.proposed_start_at,
            }
            for seat in seats
        ]
    return payload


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


def _require_student(db, user):
    if user.role != Role.STUDENT:
        raise HTTPException(403, "Only the assigned learner can respond to a recovery proposal.")
    student = db.get(Student, user.operations_id)
    if not student or student.account_id != user.id:
        raise HTTPException(403, "Your learner profile is unavailable.")
    return student.id


@router.get("/student/proposals")
def student_proposals(db: DatabaseSession, user: CurrentUser):
    """List only recovery proposals for the signed-in learner's own booking seats."""
    student_id = _require_student(db, user)
    rows = db.execute(
        select(RecoveryProposalSeat, RecoveryProposal)
        .join(RecoveryProposal, RecoveryProposal.id == RecoveryProposalSeat.proposal_id)
        .where(
            RecoveryProposalSeat.student_id == student_id,
            RecoveryProposalSeat.decision.in_(("pending", "accepted", "declined")),
            RecoveryProposal.status.in_(("pending", "declined")),
        )
        .order_by(RecoveryProposal.created_at.desc(), RecoveryProposal.id.desc())
    ).all()
    result = []
    for seat, proposal in rows:
        case = db.get(RecoveryCase, proposal.case_id)
        result.append({
            "proposal_id": proposal.id,
            "case_id": proposal.case_id,
            "case_kind": case.kind if case else "disruption",
            "status": proposal.status,
            "decision": seat.decision,
            "from": {
                "vehicle_id": seat.original_vehicle_id,
                "instructor_id": seat.original_instructor_id,
                "start_at": seat.original_start_at,
                "end_at": seat.original_end_at,
            },
            "to": {
                "vehicle_id": proposal.vehicle_id,
                "instructor_id": proposal.instructor_id,
                "start_at": seat.proposed_start_at,
                "end_at": seat.proposed_end_at,
            },
            "created_at": proposal.created_at,
        })
    return result


@router.post("/student/proposals/{proposal_id}/consent")
def student_consent(proposal_id: int, data: ConsentInput, db: DatabaseSession, user: CurrentUser):
    """Capture one immutable, account-attributed response for the learner's seat."""
    student_id = _require_student(db, user)
    proposal = db.get(RecoveryProposal, proposal_id)
    if not proposal:
        raise HTTPException(404, "Recovery proposal not found.")
    seat = db.scalar(select(RecoveryProposalSeat).where(
        RecoveryProposalSeat.proposal_id == proposal.id,
        RecoveryProposalSeat.student_id == student_id,
    ))
    if not seat:
        raise HTTPException(404, "Recovery proposal not found for this learner.")
    case = case_or_404(db, proposal.case_id)
    rows = group(db, case, seat.booking_id, lock=True)
    seats = _proposal_seats(db, proposal, lock=True)
    if not _snapshot_matches(proposal, rows, seats):
        _mark_stale(db, proposal, "The session changed; the school must prepare a new proposal.")

    proposal = db.scalar(select(RecoveryProposal).where(
        RecoveryProposal.id == proposal_id
    ).with_for_update())
    seat = db.scalar(select(RecoveryProposalSeat).where(
        RecoveryProposalSeat.proposal_id == proposal_id,
        RecoveryProposalSeat.booking_id == seat.booking_id,
        RecoveryProposalSeat.student_id == student_id,
    ).with_for_update())
    if proposal.status != "pending":
        raise HTTPException(409, "This proposal is no longer accepting responses.")
    if seat.decision != "pending":
        raise HTTPException(409, "Your response has already been recorded.")

    now = datetime.now(UTC)
    seat.decision = data.decision
    seat.responded_at = now
    seat.responded_by_account_id = user.id
    if data.decision == "declined":
        proposal.status = "declined"
        proposal.resolved_at = now
    record_change(db, db.info.get("actor_id"), f"recovery.consent_{data.decision}",
                  "recovery_proposal", proposal.id)
    commit_or_conflict(db)
    return {"proposal_id": proposal.id, "decision": seat.decision, "status": proposal.status}


@router.get("/cases/{case_id}/bookings/{booking_id}/proposal")
def current_proposal(case_id: int, booking_id: int, db: DatabaseSession, user: OperationsUser):
    staff(user)
    case = case_or_404(db, case_id)
    rows = group(db, case, booking_id)
    proposal = _active_proposal(db, case.id, rows[0].session_id or rows[0].id)
    return _proposal_payload(db, proposal, include_seats=True) if proposal else None


@router.post("/cases/{case_id}/bookings/{booking_id}/proposals", status_code=201)
def propose(case_id: int, booking_id: int, data: ProposalInput,
            db: DatabaseSession, user: OperationsUser):
    staff(user)
    case = case_or_404(db, case_id)
    rows = group(db, case, booking_id, lock=True)
    first = rows[0]
    session_id = first.session_id or first.id
    shift = utc(data.start_at) - utc(first.start_at)
    proposed_starts = {row.id: utc(row.start_at) + shift for row in rows}
    changed = any(
        row.vehicle_id != data.vehicle_id
        or row.instructor_id != data.instructor_id
        or proposed_starts[row.id] != utc(row.start_at)
        for row in rows
    )

    if changed:
        for row in rows:
            if row.student_id is None:
                continue
            student = db.get(Student, row.student_id)
            account = db.get(Account, student.account_id) if student and student.account_id else None
            if not account or not account.active or account.role != Role.STUDENT or account.operations_id != row.student_id:
                raise HTTPException(409, "Every affected learner needs an active student account to consent digitally.")

    available(db, rows, data.vehicle_id, data.instructor_id, data.start_at, lock=True)

    # A session can have only one active recovery offer, even when two cases
    # are reported against it before the first offer is resolved.
    for previous in db.scalars(select(RecoveryProposal).where(
        RecoveryProposal.session_id == session_id,
        RecoveryProposal.status.in_(("pending", "declined")),
    ).with_for_update()):
        previous.status = "superseded"
        previous.resolved_at = datetime.now(UTC)

    proposal = RecoveryProposal(
        case_id=case.id,
        session_id=session_id,
        original_vehicle_id=first.vehicle_id,
        original_instructor_id=first.instructor_id,
        original_start_at=utc(first.start_at),
        original_end_at=utc(first.end_at),
        vehicle_id=data.vehicle_id,
        instructor_id=data.instructor_id,
        start_at=utc(data.start_at),
        status="pending",
        created_by_id=user.id,
    )
    db.add(proposal)
    db.flush()
    for row in rows:
        proposed_start = proposed_starts[row.id]
        proposed_end = utc(row.end_at) + shift
        seat_changed = (
            row.vehicle_id != data.vehicle_id
            or row.instructor_id != data.instructor_id
            or proposed_start != utc(row.start_at)
        )
        db.add(RecoveryProposalSeat(
            proposal_id=proposal.id,
            booking_id=row.id,
            student_id=row.student_id,
            original_vehicle_id=row.vehicle_id,
            original_instructor_id=row.instructor_id,
            original_start_at=utc(row.start_at),
            original_end_at=utc(row.end_at),
            proposed_start_at=proposed_start,
            proposed_end_at=proposed_end,
            decision="pending" if seat_changed and row.student_id is not None else "not_required",
        ))
    db.flush()
    recipients = sorted({row.student_id for row in rows if row.student_id is not None})
    for recipient in recipients:
        notify_student(db, recipient, "lesson_booking", "Review a lesson change",
                       f"Your school proposed a change for lesson session #{session_id}. Review it in your recovery page.")
    record_change(db, db.info.get("actor_id"), "recovery.proposed", "recovery_proposal", proposal.id)
    commit_or_conflict(db)
    return _proposal_payload(db, proposal, include_seats=True)


def _transfer_target(db, row, target_id, *, lock=False):
    from app.modules.scheduling.physical import PhysicalReservation
    from app.modules.scheduling.service import _booking_conflict, _check_physical_window, _guard_provisional, _matching_preferences, _route_service, _validate_student, _validate_window
    if row.status != "confirmed" or row.journey_state != "scheduled" or row.student_id is None or row.kind not in ("trial", "practical") or utc(row.start_at) <= datetime.now(UTC):
        raise HTTPException(409, "Only a future scheduled learner lesson can be transferred.")
    if target_id == (row.session_id or row.id):
        raise HTTPException(409, "Choose a different session.")
    if lock:
        db.execute(update(PhysicalReservation).where(PhysicalReservation.session_id == target_id, PhysicalReservation.active.is_(True)).values(active=PhysicalReservation.active))
    reservation = db.get(PhysicalReservation, target_id, populate_existing=True)
    if not reservation or not reservation.active or reservation.capacity <= 1:
        raise HTTPException(409, "Shared session is no longer available.")
    seats = list(db.scalars(select(Booking).where(func.coalesce(Booking.session_id, Booking.id) == target_id, Booking.status.in_(ACTIVE)).order_by(Booking.id)))
    if not seats or any(s.status != "confirmed" or (s.kind, s.category, s.route_id, s.vehicle_id, s.instructor_id) != (row.kind, row.category, row.route_id, reservation.vehicle_id, reservation.instructor_id) for s in seats):
        raise HTTPException(409, "Shared session is incompatible.")
    if any(s.student_id == row.student_id for s in seats) or len(seats) >= reservation.capacity:
        raise HTTPException(409, "No compatible seat is available.")
    if utc(row.end_at) - utc(row.start_at) != timedelta(minutes=reservation.turn_minutes):
        raise HTTPException(409, "The destination must preserve the driving duration.")
    start = utc(reservation.teaching_start_at or db.scalar(select(func.min(Booking.start_at)).where(
        func.coalesce(Booking.session_id, Booking.id) == target_id)))
    occupied = {utc(s.start_at) for s in seats}
    turn = next((start + timedelta(minutes=i * (reservation.turn_minutes + reservation.turnaround_minutes)) for i in range(reservation.capacity) if start + timedelta(minutes=i * (reservation.turn_minutes + reservation.turnaround_minutes)) not in occupied), None)
    if turn is None:
        raise HTTPException(409, "No compatible seat is available.")
    end = turn + timedelta(minutes=reservation.turn_minutes)
    if end > utc(reservation.end_at) or turn <= datetime.now(UTC):
        raise HTTPException(409, "Shared session is no longer available.")
    _validate_window(start, start + timedelta(minutes=reservation.turn_minutes), row.kind, db, row.category)
    _validate_student(db, row.student_id, row.kind, row.category, turn, lock=lock, omit_booking_id=row.id)
    if row.kind == "practical":
        _guard_provisional(db, row.student_id, row.category)
    if _booking_conflict(db, student_id=row.student_id, start_at=turn, end_at=end, omit_booking_id=row.id):
        raise HTTPException(409, "The learner has another session at that time.")
    preferences, preferred_time = _matching_preferences(db, row.student_id, turn, end)
    if preferences.mismatches(reservation.vehicle_id, reservation.instructor_id, preferred_time):
        raise HTTPException(409, "The shared session does not match the learner's preferences.")
    _check_physical_window(db, start, start + timedelta(minutes=reservation.capacity * reservation.turn_minutes + (reservation.capacity - 1) * reservation.turnaround_minutes), row.category)
    if reservation.instructor_id is None or not eligible(db, reservation.instructor_id, row.category, utc(reservation.start_at), utc(reservation.end_at)):
        raise HTTPException(409, "The instructor is unavailable.")
    if not db.scalar(select(Vehicle.id).where(Vehicle.id == reservation.vehicle_id, Vehicle.category == row.category, eligible_vehicle(utc(reservation.end_at)))):
        raise HTTPException(409, "The vehicle is unavailable.")
    _route_service()(db, row.route_id, row.category, row.pickup, row.dropoff, minutes=reservation.turn_minutes)
    return reservation, turn, end


@router.get("/cases/{case_id}/bookings/{booking_id}/transfer-options")
def transfer_options(case_id: int, booking_id: int, db: DatabaseSession, user: OperationsUser):
    staff(user)
    from app.modules.scheduling.physical import PhysicalReservation
    rows = group(db, case_or_404(db, case_id), booking_id)
    row = next(r for r in rows if r.id == booking_id)
    result = []
    for target_id in db.scalars(select(PhysicalReservation.session_id).where(PhysicalReservation.active.is_(True), PhysicalReservation.capacity > 1, PhysicalReservation.start_at > datetime.now(UTC)).order_by(PhysicalReservation.start_at)):
        try:
            target, turn, end = _transfer_target(db, row, target_id)
        except HTTPException:
            continue
        result.append({"session_id": target_id, "start_at": turn, "end_at": end, "vehicle_id": target.vehicle_id, "instructor_id": target.instructor_id})
    return result


@router.post("/cases/{case_id}/bookings/{booking_id}/transfer-proposals", status_code=201)
def propose_transfer(case_id: int, booking_id: int, data: TransferInput, db: DatabaseSession, user: OperationsUser):
    staff(user)
    case = case_or_404(db, case_id)
    rows = group(db, case, booking_id, lock=True)
    row = next(r for r in rows if r.id == booking_id)
    student = db.get(Student, row.student_id) if row.student_id else None
    account = db.get(Account, student.account_id) if student and student.account_id else None
    if not account or not account.active or account.role != Role.STUDENT or account.operations_id != row.student_id:
        raise HTTPException(409, "The learner needs an active student account to consent digitally.")
    target, turn, end = _transfer_target(db, row, data.target_session_id, lock=True)
    key = row.session_id or row.id
    for previous in db.scalars(select(RecoveryProposal).where(RecoveryProposal.session_id == key, RecoveryProposal.status.in_(("pending", "declined"))).with_for_update()):
        previous.status, previous.resolved_at = "superseded", datetime.now(UTC)
    first = rows[0]
    proposal = RecoveryProposal(case_id=case.id, session_id=key, target_session_id=data.target_session_id, original_vehicle_id=first.vehicle_id, original_instructor_id=first.instructor_id, original_start_at=first.start_at, original_end_at=first.end_at, vehicle_id=target.vehicle_id, instructor_id=target.instructor_id, start_at=turn, status="pending", created_by_id=user.id)
    db.add(proposal)
    db.flush()
    for source in rows:
        db.add(RecoveryProposalSeat(proposal_id=proposal.id, booking_id=source.id, student_id=source.student_id, original_vehicle_id=source.vehicle_id, original_instructor_id=source.instructor_id, original_start_at=source.start_at, original_end_at=source.end_at, proposed_start_at=turn if source.id == row.id else source.start_at, proposed_end_at=end if source.id == row.id else source.end_at, decision="pending" if source.id == row.id else "not_required"))
    db.flush()
    notify_student(db, row.student_id, "lesson_booking", "Review a lesson change", "Your school proposed a transfer to a shared lesson. Review it in your recovery page.")
    record_change(db, db.info.get("actor_id"), "recovery.proposed", "recovery_proposal", proposal.id)
    commit_or_conflict(db)
    return _proposal_payload(db, proposal, include_seats=True)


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
    candidates.sort(key=lambda c: (not c["reserve"], not c["same_time"], c["minutes_later"], c["instructor_id"] != first.instructor_id, c["vehicle_id"] != first.vehicle_id, c["vehicle_id"], c["instructor_id"] or 0))
    return candidates[:50]


@router.post("/cases/{case_id}/bookings/{booking_id}/approve")
def approve(case_id: int, booking_id: int, data: Approval, db: DatabaseSession, user: OperationsUser):
    staff(user)
    case = case_or_404(db, case_id)
    rows = group(db, case, booking_id, lock=True)
    first = rows[0]
    proposal = _active_proposal(db, case.id, first.session_id or first.id, lock=True)
    if not proposal or proposal.status != "pending":
        raise HTTPException(409, "Prepare a proposal and obtain learner consent before approving.")
    seats = _proposal_seats(db, proposal, lock=True)
    if not _snapshot_matches(proposal, rows, seats):
        _mark_stale(db, proposal, "The session changed; prepare a new proposal.")
    if any(seat.decision not in ("accepted", "not_required") for seat in seats):
        raise HTTPException(409, "Every affected learner must accept the proposal before approving.")
    if ((data.vehicle_id is not None and data.vehicle_id != proposal.vehicle_id)
            or (data.instructor_id is not None and data.instructor_id != proposal.instructor_id)
            or (data.start_at is not None and utc(data.start_at) != utc(proposal.start_at))):
        raise HTTPException(409, "The approval does not match the accepted proposal.")
    if proposal.target_session_id is not None:
        seat = next((s for s in seats if s.decision == "accepted"), None)
        if seat is None:
            raise HTTPException(409, "The learner must accept the transfer.")
        row = next(r for r in rows if r.id == seat.booking_id)
        target, turn, end = _transfer_target(db, row, proposal.target_session_id, lock=True)
        if (target.vehicle_id != proposal.vehicle_id or target.instructor_id != proposal.instructor_id or turn != utc(seat.proposed_start_at) or end != utc(seat.proposed_end_at)):
            _mark_stale(db, proposal, "The destination changed; prepare a new proposal.")
        from app.modules.scheduling.physical import PhysicalReservation
        old_session = row.session_id or row.id
        old = {"session_id": old_session, "vehicle_id": row.vehicle_id, "instructor_id": row.instructor_id, "start_at": utc(row.start_at).isoformat()}
        revoke_home_approvals_for_booking(db, row)
        row.session_id, row.vehicle_id, row.instructor_id, row.start_at, row.end_at = target.session_id, target.vehicle_id, target.instructor_id, turn, end
        if len(rows) == 1:
            reservation = db.get(PhysicalReservation, old_session, with_for_update=True)
            if reservation:
                reservation.active = False
        db.add(SchedulingEvent(booking_id=row.id, student_id=row.student_id, event_type="recovery.transferred", payload={"case_id": case.id, "proposal_id": proposal.id, "from": old, "session_id": target.session_id}))
        notify(db, [row], "Recovery approved", f"Your lesson was transferred to {turn.isoformat()}.")
        proposal.status, proposal.resolved_at = "applied", datetime.now(UTC)
        record_change(db, db.info.get("actor_id"), "recovery.transferred", "recovery_case", case.id)
        commit_or_conflict(db)
        return {"booking_ids": [row.id]}
    data.vehicle_id, data.instructor_id, data.start_at = proposal.vehicle_id, proposal.instructor_id, utc(proposal.start_at)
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
        reservation.teaching_start_at = utc(reservation.teaching_start_at or first.start_at) + shift
        reservation.start_at, reservation.end_at = utc(reservation.start_at) + shift, utc(reservation.end_at) + shift
    original_instructors = {r.instructor_id for r in rows if r.instructor_id}
    for row in rows:
        old = {"vehicle_id": row.vehicle_id, "instructor_id": row.instructor_id, "start_at": utc(row.start_at).isoformat()}
        revoke_home_approvals_for_booking(db, row)
        row.vehicle_id, row.instructor_id, row.start_at, row.end_at = data.vehicle_id, data.instructor_id, utc(row.start_at) + shift, utc(row.end_at) + shift
        for attempt in db.scalars(select(TestAttempt).where(TestAttempt.booking_id == row.id, TestAttempt.outcome.is_(None)).with_for_update()):
            attempt.vehicle_id = data.vehicle_id
        db.add(SchedulingEvent(booking_id=row.id, student_id=row.student_id, event_type="recovery.approved", payload={"case_id": case.id, "proposal_id": proposal.id, "from": old, "vehicle_id": data.vehicle_id, "instructor_id": data.instructor_id, "start_at": data.start_at.isoformat()}))
    notify(db, rows, "Recovery approved", f"Recovery case #{case.id}: session updated to {data.start_at.isoformat()}.")
    for iid in original_instructors - {data.instructor_id}:
        notify_student(db, iid, "lesson_booking", "Session reassigned", f"Recovery case #{case.id}: session reassigned.")
    proposal.status = "applied"
    proposal.resolved_at = datetime.now(UTC)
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
