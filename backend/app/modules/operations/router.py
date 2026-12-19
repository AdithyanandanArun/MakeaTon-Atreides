"""Live, read-only operational picture assembled from owning modules."""
from collections import defaultdict
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter
from sqlalchemy import func, select

from app.api.dependencies import DatabaseSession, OperationsUser, staff
from app.modules.automation.models import AutoBooking, AutoCall
from app.modules.fleet.models import Incident, Vehicle, VehicleDocument
from app.modules.identity.models import OperationsAccount
from app.modules.instructors.models import Instructor, InstructorAvailabilityBlock
from app.modules.reports.models import StaffTimeEntry
from app.modules.scheduling.models import Booking, SchedulingEvent, SchedulingSettings, WaitlistEntry
from app.modules.scheduling.physical import PhysicalReservation

router = APIRouter(prefix="/operations/today", tags=["today operations"])
ACTIVE = ("confirmed", "attended")


def aware(value):
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def bounds(db, now):
    settings = db.get(SchedulingSettings, 1)
    name = settings.timezone_name if settings else "Asia/Kolkata"
    try:
        zone = ZoneInfo(name)
    except ZoneInfoNotFoundError:
        name, zone = "Asia/Kolkata", ZoneInfo("Asia/Kolkata")
    today = now.astimezone(zone).date()
    start = datetime.combine(today, time.min, zone).astimezone(UTC)
    end = datetime.combine(today + timedelta(days=1), time.min, zone).astimezone(UTC)
    return name, today, start, end


@router.get("")
def today(db: DatabaseSession, user: OperationsUser):
    staff(user)
    now = datetime.now(UTC)
    timezone, day, start, end = bounds(db, now)
    # Capture before reading the projection so a concurrent commit triggers another refresh.
    cursor = db.scalar(select(func.max(SchedulingEvent.id))) or 0
    bookings = list(db.scalars(select(Booking).where(
        Booking.start_at < end, Booking.end_at > start,
        Booking.kind.in_(("trial", "practical")), Booking.status.in_(ACTIVE + ("completed", "no_show")),
    ).order_by(Booking.start_at, Booking.id)))
    instructors = list(db.scalars(select(Instructor).order_by(Instructor.id)))
    names = dict(db.execute(select(OperationsAccount.id, OperationsAccount.name)).all())
    vehicles = list(db.scalars(select(Vehicle).order_by(Vehicle.id)))
    incidents = list(db.scalars(select(Incident).where(Incident.resolved_at.is_(None)).order_by(Incident.id)))
    blocks = list(db.scalars(select(InstructorAvailabilityBlock).where(
        InstructorAvailabilityBlock.start_at < end, InstructorAvailabilityBlock.end_at > start
    ).order_by(InstructorAvailabilityBlock.start_at)))
    incident_vehicles = {i.vehicle_id for i in incidents}
    active_blocks = {b.instructor_id for b in blocks if aware(b.start_at) <= now < aware(b.end_at)}
    current = [b for b in bookings if b.status in ACTIVE and aware(b.start_at) <= now < aware(b.end_at)]
    physical_now = list(db.scalars(select(PhysicalReservation).where(PhysicalReservation.active.is_(True), PhysicalReservation.start_at <= now, PhysicalReservation.end_at > now)))
    busy_instructors = {b.instructor_id for b in current} | {r.instructor_id for r in physical_now}
    busy_vehicles = {b.vehicle_id for b in current} | {r.vehicle_id for r in physical_now}
    punches = list(db.scalars(select(StaffTimeEntry).where(
        StaffTimeEntry.punch_in_at < end,
        (StaffTimeEntry.punch_out_at.is_(None)) | (StaffTimeEntry.punch_out_at > start),
        StaffTimeEntry.status != "rejected",
    ).order_by(StaffTimeEntry.punch_in_at)))
    groups = defaultdict(list)
    for booking in bookings:
        groups[booking.session_id or booking.id].append(booking)
    reservations = {r.session_id: r for r in db.scalars(select(PhysicalReservation).where(
        PhysicalReservation.session_id.in_(list(groups))
    ))} if groups else {}
    lessons = []
    for key, rows in groups.items():
        first = rows[0]
        live = [r for r in rows if r.status in ACTIVE + ("completed",)]
        capacity = reservations[key].capacity if key in reservations else 1
        affected = any(r.status in ACTIVE and aware(r.end_at) > now and (
            r.vehicle_id in incident_vehicles or any(b.instructor_id == r.instructor_id and
                aware(b.start_at) < aware(r.end_at) and aware(b.end_at) > aware(r.start_at) for b in blocks)
        ) for r in rows)
        lessons.append(dict(session_id=key, start_at=first.start_at, end_at=max(r.end_at for r in rows),
            category=first.category, kind=first.kind, vehicle_id=first.vehicle_id,
            instructor_id=first.instructor_id, instructor_name=names.get(first.instructor_id),
            seats_taken=len(live), seats_total=capacity, affected=affected,
            unassigned=first.instructor_id is None,
            overdue_pickups=sum(1 for r in rows if r.status == "confirmed" and r.journey_state in ("scheduled", "en_route") and aware(r.start_at) < now)))
    waiting = list(db.scalars(select(WaitlistEntry).where(WaitlistEntry.status.in_(("waiting", "offered"))).order_by(WaitlistEntry.created_at, WaitlistEntry.id)))
    auto = list(db.scalars(select(AutoBooking).where((AutoBooking.status == "provisional") | (AutoBooking.needs_followup.is_(True))).order_by(AutoBooking.expires_at)))
    calls = list(db.scalars(select(AutoCall).where(AutoCall.status.in_(("pending", "placed", "fallback"))).order_by(AutoCall.next_attempt_at)))
    docs = list(db.scalars(select(VehicleDocument).where(VehicleDocument.current.is_(True), VehicleDocument.expires <= day + timedelta(days=30)).order_by(VehicleDocument.expires)))
    return {
        "generated_at": now, "date": day, "timezone": timezone,
        "event_cursor": cursor,
        "instructors": [dict(id=i.id, name=names.get(i.id), active=i.active, on_leave=day.isoformat() in (i.leave or []), blocked=i.id in active_blocks, busy=i.id in busy_instructors) for i in instructors],
        "vehicles": [dict(id=v.id, plate=v.plate, category=v.category, active=v.active, breakdown=v.id in incident_vehicles, busy=v.id in busy_vehicles) for v in vehicles],
        "attendance": [dict(staff_id=p.staff_id, name=names.get(p.staff_id), punch_in_at=p.punch_in_at, punch_out_at=p.punch_out_at, status=p.status) for p in punches],
        "lessons": lessons,
        "waiting_list": [dict(id=w.id, student_id=w.student_id, category=w.category, kind=w.kind, status=w.status, date_from=w.date_from, date_to=w.date_to) for w in waiting],
        "confirmations": [dict(id=a.id, booking_id=a.booking_id, student_id=a.student_id, status=a.status, expires_at=a.expires_at, needs_followup=a.needs_followup) for a in auto],
        "calls": [dict(id=c.id, auto_booking_id=c.auto_booking_id, status=c.status, next_attempt_at=c.next_attempt_at, attempts=c.attempts) for c in calls],
        "breakdowns": [dict(id=i.id, vehicle_id=i.vehicle_id, details=i.details, severity=i.severity) for i in incidents],
        "blocks": [dict(id=b.id, instructor_id=b.instructor_id, name=names.get(b.instructor_id), start_at=b.start_at, end_at=b.end_at, reason=b.reason) for b in blocks],
        "expiring_documents": [dict(id=d.id, vehicle_id=d.vehicle_id, kind=d.kind, expires=d.expires, required=d.required) for d in docs],
    }


@router.get("/events")
def events(db: DatabaseSession, user: OperationsUser, after: int = 0):
    staff(user)
    # The scheduling outbox is committed in the same transaction as its change.
    cursor = db.scalar(select(func.max(SchedulingEvent.id))) or 0
    return {"cursor": cursor, "changed": cursor > max(0, after)}
