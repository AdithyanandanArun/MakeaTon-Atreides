"""Read-only resource occupancy for availability and capacity. Writes always recheck live data."""
from collections import defaultdict
from datetime import UTC, timedelta

from sqlalchemy import select

from .models import Booking
from .physical import PhysicalReservation
from types import SimpleNamespace


def _utc(value):
    return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)


class Reservations:
    def __init__(self, db, start, end, student_id=None, omit_booking_id=None):
        self.days = defaultdict(list)
        self.other_sessions = []
        rows = db.execute(select(
            Booking.start_at, Booking.end_at, Booking.student_id, Booking.instructor_id,
            Booking.vehicle_id, Booking.category, Booking.kind,
        ).where(
            Booking.status.in_(("confirmed", "attended")), Booking.id != omit_booking_id,
            Booking.start_at < end, Booking.end_at > start,
        ))
        for row in rows:
            # Clip long maintenance blocks to the requested (at most 31-day) window.
            a, b = _utc(row.start_at), _utc(row.end_at)
            day = max(a, _utc(start)).date()
            last = min(b, _utc(end)).date()
            while day <= last:
                self.days[day].append((a, b, row))
                day += timedelta(days=1)
        omitted_session = None
        if omit_booking_id is not None:
            omitted = db.get(Booking, omit_booking_id)
            if omitted is not None:
                omitted_session = omitted.session_id or omitted.id
        query = select(PhysicalReservation).where(
            PhysicalReservation.active.is_(True), PhysicalReservation.start_at < end,
            PhysicalReservation.end_at > start)
        if omitted_session is not None:
            query = query.where(PhysicalReservation.session_id != omitted_session)
        for reservation in db.scalars(query):
            a, b = _utc(reservation.start_at), _utc(reservation.end_at)
            row = SimpleNamespace(student_id=None, instructor_id=reservation.instructor_id,
                                  vehicle_id=reservation.vehicle_id, category=None, kind=None)
            day, last = max(a, _utc(start)).date(), min(b, _utc(end)).date()
            while day <= last:
                self.days[day].append((a, b, row))
                day += timedelta(days=1)
        if student_id is not None:
            from .special import SpecialSession
            self.other_sessions = [(_utc(a), _utc(b)) for a, b in db.execute(
                select(SpecialSession.start_at, SpecialSession.end_at).where(
                    SpecialSession.student_id == student_id, SpecialSession.status == "reserved",
                    SpecialSession.start_at < end, SpecialSession.end_at > start,
                )
            )]

    def overlaps(self, start, end):
        # Slots are generated in UTC and can cross UTC midnight.
        rows = self.days[start.date()]
        if start.date() != end.date():
            rows = rows + [r for r in self.days[end.date()] if r[0].date() > start.date()]
        return [row for a, b, row in rows if a < end and b > start]
