"""V2 scheduling contracts for capacity, instructor availability and journeys."""

from datetime import UTC, date, datetime, time, timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.modules.billing.service import record_teaching_duration
from app.modules.instructors import service as instructor_service
from app.modules.identity.models import OperationsAccount
from app.modules.instructors.models import Instructor, InstructorAvailabilityBlock, InstructorShift
from app.modules.scheduling import service
from app.modules.scheduling.api import router as scheduling_router
from app.modules.scheduling.schemas import (
    BookingJourneyUpdate,
    BookingReallocationBatch,
    TeachingTimeCorrection,
)


class FakeSession:
    def __init__(self):
        self.added = []
        self.flushes = 0

    def add(self, row):
        self.added.append(row)

    def flush(self):
        self.flushes += 1


@pytest.mark.parametrize(("kind", "category", "refresher", "minutes"), [
    ("practical", "two_wheeler", False, 30),
    ("practical", "four_wheeler", False, 45),
    ("practical", "four_wheeler", True, 60),
    ("trial", "two_wheeler", False, 60),
    ("test", "four_wheeler", False, 60),
])
def test_default_booking_durations(monkeypatch, kind, category, refresher, minutes):
    monkeypatch.setattr(service, "settings_for", lambda db: service.DEFAULT_SETTINGS)
    assert service.duration_for(None, kind, category, refresher) == minutes


def test_journey_lifecycle_records_actual_teaching_times_and_events(monkeypatch):
    db = FakeSession()
    actor = SimpleNamespace(id=8, role="instructor")
    start = datetime.now(UTC)
    monkeypatch.setattr(service, "settings_for", lambda db: service.DEFAULT_SETTINGS)
    booking = SimpleNamespace(
        id=31,
        student_id=12,
        instructor_id=8,
        vehicle_id=4,
        route_id=2,
        category="two_wheeler",
        start_at=start,
        end_at=start + timedelta(minutes=60),
        status="confirmed",
        journey_state="scheduled",
        kind="trial",
        note=None,
    )
    events = []
    monkeypatch.setattr(
        service, "_event", lambda _db, event_type, *_a, **_kw: events.append(event_type)
    )

    for state in ("en_route", "arrived", "in_progress", "completed"):
        service.record_journey_update(
            db, booking, actor, BookingJourneyUpdate(state=state)
        )

    assert booking.journey_state == "completed"
    assert booking.status == "completed"
    assert booking.actual_teaching_started_at is not None
    assert booking.actual_teaching_ended_at > booking.actual_teaching_started_at
    assert [row.event_type for row in db.added] == [
        "en_route", "arrived", "in_progress", "completed"
    ]
    assert events.count("lesson.completed") == 1


def test_journey_requires_monotonic_states_and_paired_coordinates():
    with pytest.raises(ValidationError):
        BookingJourneyUpdate(state="en_route", latitude=18.5)

    booking = SimpleNamespace(
        id=1,
        student_id=2,
        instructor_id=3,
        status="confirmed",
        journey_state="scheduled",
        kind="trial",
        note=None,
    )
    with pytest.raises(HTTPException) as error:
        service.record_journey_update(
            FakeSession(),
            booking,
            SimpleNamespace(id=3, role="instructor"),
            BookingJourneyUpdate(state="arrived"),
        )
    assert error.value.status_code == 409


def test_bulk_reallocation_contract_rejects_duplicate_ids_and_half_intervals():
    with pytest.raises(ValidationError):
        BookingReallocationBatch(
            bookings=[{"booking_id": 9}, {"booking_id": 9}]
        )
    with pytest.raises(ValidationError):
        BookingReallocationBatch(
            bookings=[{"booking_id": 9, "start_at": datetime.now(UTC)}]
        )


def test_teaching_records_use_actual_minutes_and_idempotency_reference():
    db = FakeSession()
    db.scalar = lambda _query: None
    start = datetime(2026, 1, 2, 8, 3, tzinfo=UTC)
    booking = SimpleNamespace(
        id=22,
        kind="practical",
        instructor_id=7,
        start_at=start,
        end_at=start + timedelta(minutes=45),
        actual_teaching_started_at=start,
        actual_teaching_ended_at=start + timedelta(minutes=37, seconds=40),
    )

    record = record_teaching_duration(db, booking, actor_id=99)

    assert record.actual_minutes == 37
    assert record.taught_at == start
    assert record.recorded_by_id == 99
    assert record.idempotency_key == "booking:22:teaching"


def test_instructor_shifts_and_partial_blocks_gate_eligibility():
    weekday = date(2026, 1, 5).weekday()
    start = datetime(2026, 1, 5, 4, 30, tzinfo=UTC)
    end = start + timedelta(minutes=45)
    instructor = Instructor(
        qualifications="Qualified",
        id=7,
        active=True,
        categories=["four_wheeler"],
        weekdays=[0, 1, 2, 3, 4, 5, 6],
        opens="06:00",
        closes="20:00",
        leave=[],
    )
    account = OperationsAccount(id=7, name="Coach", role="instructor", active=True)
    shift = InstructorShift(
        id=1,
        instructor_id=7,
        weekday=weekday,
        opens=time(9),
        closes=time(12),
        category="four_wheeler",
        active=True,
    )

    engine = create_engine("sqlite://")
    for model in (OperationsAccount, Instructor, InstructorShift, InstructorAvailabilityBlock):
        model.__table__.create(engine)
    with Session(engine) as db:
        db.add_all([account, instructor, shift])
        assert instructor_service.eligible(db, 7, "four_wheeler", start, end)
        assert not instructor_service.eligible(db, 7, "two_wheeler", start, end)
        assert not instructor_service.eligible(
            db, 7, "four_wheeler", start + timedelta(hours=2), end + timedelta(hours=2)
        )
        db.add(InstructorAvailabilityBlock(
            instructor_id=7, start_at=start + timedelta(minutes=30), end_at=end
        ))
        assert not instructor_service.eligible(db, 7, "four_wheeler", start, end)
        assert instructor_service.eligible(db, 7, "four_wheeler", end, end + timedelta(minutes=30))


def test_scheduling_v2_routes_are_mounted_on_the_module_router():
    app = FastAPI()
    app.include_router(scheduling_router, prefix="/api/v1")
    paths = app.openapi()["paths"]
    assert "/api/v1/scheduling/capacity" in paths
    assert "/api/v1/scheduling/reallocation" in paths
    assert "/api/v1/scheduling/bookings/{booking_id}/alternatives" in paths
    assert "/api/v1/scheduling/bookings/{booking_id}/journey" in paths
    assert "/api/v1/scheduling/bookings/{booking_id}/teaching-times" in paths
