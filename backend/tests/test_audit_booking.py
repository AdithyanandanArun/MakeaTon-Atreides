"""Adverse scheduling cases on isolated PostgreSQL schemas, never the demo."""
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.billing.models import CreditLedger
from app.modules.billing.service import reserve_credit
from app.modules.fleet.models import DocumentRequirement
from app.modules.identity.models import OperationsAccount as Account
from app.modules.scheduling import service
from app.modules.scheduling.models import Booking
from app.modules.scheduling.schemas import (
    BookingCreate, BookingReschedule, BookingStatusUpdate, WaitlistCreate,
)
from test_billing import _credit_lot
from test_scheduling import _seed_scheduling_data, isolated_postgres  # noqa: F401


@pytest.fixture
def school(isolated_postgres):
    with Session(isolated_postgres) as db:
        manager, ids, coaches, vehicle, route = _seed_scheduling_data(db, extra_resources=3)
        start = (datetime.now(UTC) + timedelta(days=3)).replace(
            hour=3, minute=30, second=0, microsecond=0
        )
        request = BookingCreate(
            student_id=ids[0], category="two_wheeler", kind="trial",
            instructor_id=coaches[0], vehicle_id=vehicle.id, route_id=route.id,
            pickup="School", dropoff="Campus", start_at=start, end_at=start + timedelta(hours=1),
        )
        yield SimpleNamespace(db=db, manager=manager, ids=ids, coaches=coaches,
                              vehicle=vehicle, route=route, start=start, request=request)


def join_queue(s, student_id):
    return service.create_waitlist_entry(s.db, s.db.get(Account, student_id), WaitlistCreate(
        category="two_wheeler", kind="trial", date_from=s.start.date(), date_to=s.start.date(),
        route_id=s.route.id, pickup="School", dropoff="Campus",
    ))


def test_waitlist_rechecks_vehicle_and_then_accepts_once(school):
    s = school
    original = service.create_booking(s.db, s.manager, s.request)
    waiting = join_queue(s, s.ids[1])
    assert join_queue(s, s.ids[1]).id == waiting.id
    next_waiting = join_queue(s, s.ids[2])
    service.cancel_booking(s.db, original, s.manager)
    assert (waiting.status, next_waiting.status) == ("offered", "waiting")
    assert join_queue(s, s.ids[1]).id == waiting.id
    student = s.db.get(Account, s.ids[1])
    s.vehicle.active = False
    s.db.flush()
    with pytest.raises(HTTPException) as conflict:
        service.accept_waitlist_offer(s.db, waiting, student, s.vehicle.id)
    assert conflict.value.status_code in (404, 409)
    s.vehicle.active = True
    s.db.flush()
    replacement = service.accept_waitlist_offer(s.db, waiting, student, s.vehicle.id)
    assert replacement.student_id == student.id
    with pytest.raises(HTTPException) as repeated:
        service.accept_waitlist_offer(s.db, waiting, student, s.vehicle.id)
    assert repeated.value.status_code == 409


def test_declining_offer_advances_queue(school):
    s = school
    original = service.create_booking(s.db, s.manager, s.request)
    waiting = join_queue(s, s.ids[1])
    second = join_queue(s, s.ids[2])
    service.cancel_booking(s.db, original, s.manager)
    assert waiting.status == "offered"
    service.cancel_waitlist_entry(s.db, waiting, s.db.get(Account, waiting.student_id))
    assert second.status == "offered"


def test_failed_move_preserves_timetable(school):
    s = school
    original = service.create_booking(s.db, s.manager, s.request)
    target = s.request.model_copy(update=dict(student_id=s.ids[1],
        start_at=s.request.end_at, end_at=s.request.end_at + timedelta(hours=1)))
    service.create_booking(s.db, s.manager, target)
    s.db.commit()
    with pytest.raises(HTTPException) as conflict:
        service.reschedule_booking(s.db, original, s.manager, BookingReschedule(
            start_at=target.start_at, end_at=target.end_at, vehicle_id=s.vehicle.id))
    assert conflict.value.status_code == 409
    s.db.rollback()
    s.db.refresh(original)
    assert (original.status, original.start_at, original.vehicle_id) == ("confirmed", s.start, s.vehicle.id)


@pytest.mark.parametrize("seconds,school_cancel,event,available,used", [
    (10799, False, "late_cancel", 0, 1), (10800, False, "cancel_release", 1, 0),
    (10801, False, "cancel_release", 1, 0), (1, True, "cancel_release", 1, 0),
])
def test_cutoff_and_retry(school, monkeypatch, seconds, school_cancel, event, available, used):
    s = school
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return (s.start - timedelta(seconds=seconds)).astimezone(tz)
    monkeypatch.setattr(service, "datetime", Clock)
    lot = _credit_lot(s.db, s.ids[0], "two_wheeler", 1)
    lesson = Booking(**s.request.model_dump(exclude={"kind", "refresher"}), kind="practical", status="confirmed")
    s.db.add(lesson)
    s.db.flush()
    reserve_credit(s.db, lesson)
    actor = s.manager if school_cancel else s.db.get(Account, s.ids[0])
    for _ in range(2):
        service.cancel_booking(s.db, lesson, actor)
    assert (lot.available_credits, lot.reserved_credits, lot.used_credits) == (available, 0, used)
    assert list(s.db.scalars(select(CreditLedger.event_type).where(
        CreditLedger.booking_id == lesson.id).order_by(CreditLedger.id))) == ["reserve", event]


@pytest.mark.parametrize("status", ["attended", "no_show"])
def test_cannot_record_future_attendance(school, status):
    s = school
    booking = service.create_booking(s.db, s.manager, s.request)
    with pytest.raises(HTTPException) as premature:
        service.update_status(s.db, booking, s.manager, BookingStatusUpdate(status=status))
    assert premature.value.status_code == 409


def test_route_must_fit_lesson(school):
    s = school
    s.route.duration_minutes = 90
    s.db.flush()
    with pytest.raises(HTTPException) as search:
        service.list_availability(s.db, category="two_wheeler", kind="trial", range_start=s.start,
            range_end=s.request.end_at, route_id=s.route.id, pickup="School", dropoff="Campus")
    assert search.value.status_code == 422
    with pytest.raises(HTTPException) as wait:
        join_queue(s, s.ids[1])
    assert wait.value.status_code == 422
    with pytest.raises(HTTPException) as error:
        service.create_booking(s.db, s.manager, s.request)
    assert error.value.status_code in (409, 422)


def test_missing_mandatory_vehicle_document_blocks_search_and_booking(school):
    s = school
    s.db.add(DocumentRequirement(category="two_wheeler", kind="insurance", required=True))
    s.db.flush()
    assert not service.list_availability(s.db, category="two_wheeler", kind="trial",
        range_start=s.start, range_end=s.request.end_at, student_id=s.ids[0])
    with pytest.raises(HTTPException) as blocked:
        service.create_booking(s.db, s.manager, s.request)
    assert blocked.value.status_code in (404, 409)


def test_move_reopens_original_slot_for_waitlist(school):
    s = school
    original = service.create_booking(s.db, s.manager, s.request)
    waiting = join_queue(s, s.ids[1])
    service.reschedule_booking(s.db, original, s.manager, BookingReschedule(
        start_at=s.request.end_at, end_at=s.request.end_at + timedelta(hours=1),
        vehicle_id=s.vehicle.id))
    assert waiting.status == "offered"
    assert waiting.offered_start_at == s.start


def test_alternatives_reuse_trial_allowance(school):
    s = school
    original = service.create_booking(s.db, s.manager, s.request)
    search = dict(category="two_wheeler", kind="trial", range_start=s.request.end_at,
                  range_end=s.request.end_at + timedelta(hours=1), student_id=s.ids[0])
    with pytest.raises(HTTPException) as exhausted:
        service.list_availability(s.db, **search)
    assert exhausted.value.status_code == 409
    assert service.list_availability(s.db, **search, omit_booking_id=original.id)


def test_journey_scope_and_terminal_state(school):
    from app.modules.scheduling.schemas import BookingJourneyUpdate

    s = school
    lesson = service.create_booking(s.db, s.manager, s.request)
    event = BookingJourneyUpdate(state="en_route", latitude=18.52, longitude=73.85)
    for actor_id in [s.ids[0], s.coaches[1]]:
        with pytest.raises(HTTPException) as denied:
            service.record_journey_update(s.db, lesson, s.db.get(Account, actor_id), event)
        assert denied.value.status_code == 403
    with pytest.raises(HTTPException) as early:
        service.record_journey_update(s.db, lesson, s.db.get(Account, s.coaches[0]), event)
    assert early.value.status_code == 409
    service.cancel_booking(s.db, lesson, s.manager)
    with pytest.raises(HTTPException) as cancelled:
        service.record_journey_update(s.db, lesson, s.db.get(Account, s.coaches[0]), event)
    assert cancelled.value.status_code == 409


def test_batch_reassignment_swaps_busy_vehicles(school):
    from app.modules.fleet.models import Vehicle
    from app.modules.scheduling.schemas import BookingReallocationBatch

    s = school
    extra = Vehicle(category="two_wheeler", active=True, plate="TEST-EXTRA")
    s.db.add(extra)
    s.db.flush()
    one = service.create_booking(s.db, s.manager, s.request)
    two = service.create_booking(s.db, s.manager, s.request.model_copy(update={
        "student_id": s.ids[1], "instructor_id": s.coaches[1], "vehicle_id": extra.id,
    }))
    batch = BookingReallocationBatch(bookings=[
        {"booking_id": one.id, "vehicle_id": extra.id},
        {"booking_id": two.id, "vehicle_id": s.vehicle.id},
    ])
    service.reallocate_bookings(s.db, s.manager, batch)
    s.db.commit()
    assert (one.vehicle_id, two.vehicle_id) == (extra.id, s.vehicle.id)
    assert one.status == two.status == "confirmed"



def test_waitlist_rejects_nonexistent_preferred_coach(school):
    s = school
    with pytest.raises(HTTPException) as rejected:
        service.create_waitlist_entry(s.db, s.db.get(Account, s.ids[1]), WaitlistCreate(
            category="two_wheeler", kind="trial", date_from=s.start.date(), date_to=s.start.date(),
            route_id=s.route.id, pickup="School", dropoff="Campus", preferred_instructor_id=999_999,
        ))
    assert rejected.value.status_code == 422


def test_changed_instructor_notifies_both_calendars_once(school):
    from app.modules.notifications.models import Notification
    from app.modules.notifications.worker import process_events

    s = school
    booking = service.create_booking(s.db, s.manager, s.request)
    process_events(s.db)
    s.db.commit()
    service.reschedule_booking(s.db, booking, s.manager, BookingReschedule(
        start_at=s.request.end_at, end_at=s.request.end_at + timedelta(hours=1),
        instructor_id=s.coaches[1], vehicle_id=s.vehicle.id))
    for _ in range(2):
        process_events(s.db)
        s.db.commit()
    recipients = s.db.scalars(select(Notification.recipient_user_id).where(
        Notification.title == "Booking rescheduled")).all()
    assert sorted(recipients) == sorted(map(str, [s.coaches[0], s.coaches[1], s.ids[0]]))
