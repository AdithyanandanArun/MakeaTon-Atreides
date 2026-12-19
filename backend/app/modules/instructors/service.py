"""Instructor eligibility shared by individual bookings and calendar projections."""
from collections import defaultdict
from datetime import UTC, time
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.modules.identity.models import OperationsAccount as Account

from .models import Instructor, InstructorAvailabilityBlock, InstructorShift

SCHOOL = ZoneInfo("Asia/Kolkata")


def _utc(value):
    return value if value.tzinfo else value.replace(tzinfo=UTC)


class InstructorCalendar:
    """Load shifts and overlapping blocks once per requested interval."""

    def __init__(self, db, start_at, end_at, instructor_id=None):
        query = select(Instructor).join(Account, Account.id == Instructor.id).where(
            Instructor.active, Account.active
        )
        if instructor_id is not None:
            query = query.where(Instructor.id == instructor_id)
        self.instructors = {row.id: row for row in db.scalars(query.order_by(Instructor.id))}
        self.shifts = defaultdict(list)
        self.blocks = defaultdict(list)
        if not self.instructors:
            return
        for shift in db.scalars(select(InstructorShift).where(
            InstructorShift.active, InstructorShift.instructor_id.in_(self.instructors)
        )):
            self.shifts[shift.instructor_id].append(shift)
        for block in db.scalars(select(InstructorAvailabilityBlock).where(
            InstructorAvailabilityBlock.instructor_id.in_(self.instructors),
            InstructorAvailabilityBlock.start_at < end_at,
            InstructorAvailabilityBlock.end_at > start_at,
        )):
            self.blocks[block.instructor_id].append((_utc(block.start_at), _utc(block.end_at)))

    def eligible(self, instructor_id, category, start_at, end_at):
        i = self.instructors.get(instructor_id)
        start, end = _utc(start_at).astimezone(SCHOOL), _utc(end_at).astimezone(SCHOOL)
        if not (i and category in i.categories and start.date() == end.date()
                and start.date().isoformat() not in i.leave):
            return False
        if any(a < end and b > start for a, b in self.blocks[instructor_id]):
            return False
        shifts = self.shifts[instructor_id]
        if shifts:
            return any(
                shift.weekday == start.weekday() and shift.category in (None, category)
                and shift.opens <= start.time() < end.time() <= shift.closes
                for shift in shifts
            )
        return (start.weekday() in i.weekdays
                and time.fromisoformat(i.opens) <= start.time() < end.time() <= time.fromisoformat(i.closes))


def eligible(db, instructor_id, category, start_at, end_at):
    calendar = InstructorCalendar(db, start_at, end_at, instructor_id)
    return calendar.eligible(instructor_id, category, start_at, end_at)
