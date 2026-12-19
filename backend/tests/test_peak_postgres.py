"""Concurrent automatic peak allocation against PostgreSQL."""
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, time, timedelta
from threading import Barrier
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.billing.models import CreditAccount, CreditLedger, CreditLot
from app.modules.fleet.models import Vehicle
from app.modules.instructors.models import Instructor, InstructorAvailabilityBlock
from app.modules.licensing import service as licensing
from app.modules.licensing.schemas import Eligibility
from app.modules.scheduling import policy, service  # noqa: F401
from app.modules.scheduling.models import Booking
from app.modules.scheduling.physical import PhysicalReservation
from app.modules.scheduling.schemas import BookingCreate
from test_scheduling import _seed_scheduling_data

pytest_plugins = ["test_scheduling"]


def test_concurrent_automatic_peak_allocation(isolated_postgres, monkeypatch):
    monkeypatch.setattr(licensing, "practical_eligibility", lambda *a, **kw: Eligibility(eligible=True))
    zone = ZoneInfo("Asia/Kolkata")
    today = datetime.now(zone).date()
    monday = today + timedelta(days=(7 - today.weekday()) % 7 or 7)
    start = datetime.combine(monday, time(7), tzinfo=zone).astimezone(UTC)
    end = start + timedelta(minutes=45)
    with Session(isolated_postgres) as db:
        manager, students, coaches, vehicle, route = _seed_scheduling_data(db, extra_resources=15)
        for coach_id in coaches[6:]:
            db.delete(db.get(Instructor, coach_id))
        for coach_id in coaches[:6]:
            db.get(Instructor, coach_id).categories = ["four_wheeler"]
        db.add(InstructorAvailabilityBlock(
            instructor_id=coaches[5], start_at=start, end_at=start + timedelta(hours=3), reason="Sick"
        ))
        vehicle.category = "four_wheeler"
        db.add_all(Vehicle(category="four_wheeler", active=True, plate=f"AUTO-PEAK-{i}") for i in range(5))
        route.categories = ["four_wheeler"]
        route.duration_minutes = 45
        maintenance_id = vehicle.id
        db.add(Booking(vehicle_id=maintenance_id, category="four_wheeler", kind="maintenance",
                       status="confirmed", start_at=start, end_at=start + timedelta(hours=3)))
        for student_id in students:
            account = CreditAccount(student_id=student_id, category="four_wheeler")
            db.add(account)
            db.flush()
            db.add(CreditLot(account_id=account.id, student_id=student_id, category="four_wheeler",
                             original_credits=1, available_credits=1))
        actor = SimpleNamespace(id=manager.id, role="manager")
        route_id = route.id
        db.commit()

    ready = Barrier(15, timeout=30)

    def reserve(student_id):
        with Session(isolated_postgres) as db:
            db.connection()
            ready.wait()
            try:
                service.create_booking(db, actor, BookingCreate(
                    student_id=student_id, route_id=route_id, category="four_wheeler",
                    kind="practical", start_at=start, end_at=end, pickup="School", dropoff="Campus"
                ))
                db.commit()
                return None
            except HTTPException as exc:
                db.rollback()
                return (student_id, exc.status_code, exc.detail)

    with ThreadPoolExecutor(max_workers=15) as pool:
        errors = [error for error in pool.map(reserve, students) if error]
    assert not errors, errors

    with Session(isolated_postgres) as db:
        bookings = db.scalars(select(Booking).where(Booking.kind == "practical")).all()
        assert len(bookings) == len({booking.student_id for booking in bookings}) == 15
        assert all(booking.instructor_id != coaches[5] and booking.vehicle_id != maintenance_id for booking in bookings)
        reservations = db.scalars(select(PhysicalReservation)).all()
        assert len(reservations) == 5
        assert len({row.instructor_id for row in reservations}) == len({row.vehicle_id for row in reservations}) == 5
        for reservation in reservations:
            seats = [booking for booking in bookings if booking.session_id == reservation.session_id]
            assert len(seats) == 3
            assert {seat.start_at for seat in seats} == {
                start, start + timedelta(minutes=45), start + timedelta(minutes=90)
            }
            assert all((seat.instructor_id, seat.vehicle_id) == (reservation.instructor_id, reservation.vehicle_id)
                       for seat in seats)
        ledger = db.scalars(select(CreditLedger).where(CreditLedger.event_type == "reserve")).all()
        assert len(ledger) == len({row.booking_id for row in ledger}) == 15
        lots = db.scalars(select(CreditLot)).all()
        assert len(lots) == 15
        assert all((lot.available_credits, lot.reserved_credits, lot.used_credits) == (0, 1, 0) for lot in lots)
