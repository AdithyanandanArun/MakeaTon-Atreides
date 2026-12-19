"""Concurrent Monday morning demand against real PostgreSQL constraints."""
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, time, timedelta
from threading import Barrier
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from app.modules.billing.models import CreditAccount, CreditLedger, CreditLot
from app.modules.fleet.models import Vehicle
from app.modules.identity.models import OperationsAccount
from app.modules.instructors.models import Instructor, InstructorAvailabilityBlock
from app.modules.licensing import service as licensing
from app.modules.licensing.schemas import Eligibility
from app.modules.scheduling import (
    policy,  # noqa: F401 - register policy before schema creation
    service,
)
from app.modules.scheduling.models import Booking, WaitlistEntry
from app.modules.scheduling.schemas import BookingCreate, WaitlistCreate
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_scheduling import _seed_scheduling_data

pytest_plugins = ["test_scheduling"]


def test_monday_peak(isolated_postgres, monkeypatch):
    monkeypatch.setattr(licensing, "practical_eligibility", lambda *a, **kw: Eligibility(eligible=True))
    zone = ZoneInfo("Asia/Kolkata")
    today = datetime.now(zone).date()
    monday = today + timedelta(days=(7 - today.weekday()) % 7 or 7)
    start = datetime.combine(monday, time(7), tzinfo=zone).astimezone(UTC)
    end = start + timedelta(minutes=45)

    with Session(isolated_postgres) as db:
        manager, students, coaches, vehicle, route = _seed_scheduling_data(db, extra_resources=15)
        for coach_id in coaches[10:]:
            db.delete(db.get(Instructor, coach_id))
        for coach_id in coaches[:10]:
            db.get(Instructor, coach_id).categories = ["four_wheeler"]
        db.add(InstructorAvailabilityBlock(instructor_id=coaches[9], start_at=start,
                                          end_at=end + timedelta(hours=3), reason="Sick"))
        vehicle.category = "four_wheeler"
        vehicles = [vehicle] + [Vehicle(category="four_wheeler", active=True, plate=f"PEAK-{i}") for i in range(11)]
        db.add_all(vehicles)
        route.categories = ["four_wheeler"]
        route.duration_minutes = 45
        db.flush()
        maintenance_id = vehicle.id
        db.add(Booking(vehicle_id=maintenance_id, category="four_wheeler", kind="maintenance",
                       status="confirmed", start_at=start, end_at=end + timedelta(hours=3)))
        for sid in students:
            account = CreditAccount(student_id=sid, category="four_wheeler")
            db.add(account)
            db.flush()
            db.add(CreditLot(account_id=account.id, student_id=sid, category="four_wheeler",
                             original_credits=1, available_credits=1))
        actor = SimpleNamespace(id=manager.id, role="manager")
        route_id = route.id
        db.commit()

    ready = Barrier(15, timeout=30)
    def reserve(index):
        with Session(isolated_postgres) as db:
            db.connection()
            ready.wait()
            try:
                service.create_booking(db, actor, BookingCreate(
                    student_id=students[index], instructor_id=coaches[index % 9], route_id=route_id,
                    category="four_wheeler", kind="practical", start_at=start, end_at=end,
                    pickup="School", dropoff="Campus"))
                db.commit()
                return students[index], None
            except HTTPException as exc:
                db.rollback()
                return students[index], (exc.status_code, exc.detail)

    with ThreadPoolExecutor(max_workers=15) as pool:
        results = list(pool.map(reserve, range(15)))
    rejected = {sid for sid, error in results if error}
    assert len(rejected) == 6, results
    assert all(error[0] == 409 for _, error in results if error)
    with Session(isolated_postgres) as db:
        bookings = db.scalars(select(Booking).where(Booking.kind == "practical")).all()
        assert len(bookings) == 9
        assert len({b.student_id for b in bookings}) == len({b.instructor_id for b in bookings}) == len({b.vehicle_id for b in bookings}) == 9
        assert all(b.vehicle_id != maintenance_id and b.instructor_id != coaches[9] for b in bookings)
        ledger = db.scalars(select(CreditLedger).where(CreditLedger.event_type == "reserve")).all()
        assert len(ledger) == len({row.booking_id for row in ledger}) == 9
        lots = {lot.student_id: lot for lot in db.scalars(select(CreditLot))}
        assert all((lots[sid].available_credits, lots[sid].reserved_credits, lots[sid].used_credits) ==
                   ((1, 0, 0) if sid in rejected else (0, 1, 0)) for sid in students)
        with pytest.raises(HTTPException, match="instructor is unavailable") as sick:
            service.create_booking(db, actor, BookingCreate(
                student_id=next(iter(rejected)), instructor_id=coaches[9], route_id=route_id,
                category="four_wheeler", kind="practical", start_at=start, end_at=end,
                pickup="School", dropoff="Campus"))
        assert sick.value.status_code == 409
        db.rollback()
        for sid in rejected:
            alternatives = service.list_availability(db, student_id=sid, category="four_wheeler", kind="practical",
                                                     range_start=start, range_end=start + timedelta(hours=6))
            assert alternatives and all(slot.start_at >= end for slot in alternatives)
            service.create_waitlist_entry(db, db.get(OperationsAccount, sid), WaitlistCreate(
                category="four_wheeler", kind="practical", date_from=monday, date_to=monday,
                route_id=route_id, pickup="School", dropoff="Campus"))
        db.commit()
        assert len(db.scalars(select(WaitlistEntry).where(WaitlistEntry.status == "waiting")).all()) == 6
