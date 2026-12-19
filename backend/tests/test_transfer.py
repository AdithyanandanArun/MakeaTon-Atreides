"""Consent and seat allocation for disruption transfers."""
from datetime import timedelta

import pytest
from fastapi import HTTPException

from app.modules.identity.models import OperationsAccount
from app.modules.recovery import router as recovery
from app.modules.routes.models import Route
from app.modules.scheduling.models import Booking, SchedulingSettings
from app.modules.scheduling.physical import PhysicalReservation
from app.modules.students.models import Student
from test_disrupt import setup_case
from test_recovery import env, seed_recovery  # noqa: F401
from test_scheduling import isolated_postgres  # noqa: F401


def destination(sessions, start):
    with sessions.begin() as db:
        db.add(Route(id=1, name="Route", categories=["four_wheeler"], pickups=["A"], dropoffs=["B"], checkpoints=[], distance_km=1, duration_minutes=30, difficulty="easy", active=True))
        db.flush()
        for booking_id in (10, 11):
            row = db.get(Booking, booking_id)
            row.route_id, row.pickup, row.dropoff = 1, "A", "B"
        db.add(SchedulingSettings(id=1, trial_duration_minutes=45))
        db.add(OperationsAccount(id=6, name="Other", role="student", active=True))
        db.flush()
        db.add(Student(id=6, phone="6"))
        db.add(PhysicalReservation(session_id=20, instructor_id=3, vehicle_id=2, start_at=start - timedelta(minutes=10), teaching_start_at=start, end_at=start + timedelta(minutes=135), capacity=3, turn_minutes=45, turnaround_minutes=0, active=True))
        db.flush()
        db.add(Booking(id=20, session_id=20, student_id=6, route_id=1, pickup="A", dropoff="B", instructor_id=3, vehicle_id=2, category="four_wheeler", start_at=start, end_at=start + timedelta(minutes=45), status="confirmed", kind="trial"))


def test_transfer_requires_consent_and_preserves_other_seats(env):
    sessions, start = env
    destination(sessions, start)
    case, manager, learners = setup_case(sessions)
    with sessions() as db:
        options = recovery.transfer_options(case, 10, db, manager)
        assert [o["session_id"] for o in options] == [20]
        offer = recovery.propose_transfer(case, 10, recovery.TransferInput(target_session_id=20), db, manager)
        assert offer["required_consents"] == 1
        with pytest.raises(HTTPException):
            recovery.approve(case, 10, recovery.Approval(), db, manager)
        recovery.student_consent(offer["id"], recovery.ConsentInput(decision="accepted"), db, learners[4])
        assert recovery.approve(case, 10, recovery.Approval(), db, manager)["booking_ids"] == [10]
        assert db.get(Booking, 10).session_id == 20
        assert recovery.utc(db.get(Booking, 10).start_at) == start + timedelta(minutes=45)
        assert db.get(Booking, 11).session_id == 10
        assert db.get(PhysicalReservation, 10).active
        assert db.get(Booking, 20).session_id == 20


def test_destination_seat_taken_after_consent_is_not_applied(env):
    sessions, start = env
    destination(sessions, start)
    case, manager, learners = setup_case(sessions)
    with sessions() as db:
        offer = recovery.propose_transfer(case, 10, recovery.TransferInput(target_session_id=20), db, manager)
        recovery.student_consent(offer["id"], recovery.ConsentInput(decision="accepted"), db, learners[4])
        db.add(Booking(id=21, session_id=20, student_id=5, route_id=1, pickup="A", dropoff="B", instructor_id=3, vehicle_id=2, category="four_wheeler", start_at=start + timedelta(minutes=45), end_at=start + timedelta(minutes=90), status="confirmed", kind="trial"))
        db.commit()
        with pytest.raises(HTTPException):
            recovery.approve(case, 10, recovery.Approval(), db, manager)
        assert db.get(Booking, 10).session_id == 10


def test_simultaneous_transfer_approvals_apply_once(isolated_postgres):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    sessions, start = seed_recovery(isolated_postgres)
    destination(sessions, start)
    case, manager, learners = setup_case(sessions)
    with sessions() as db:
        offer = recovery.propose_transfer(case, 10, recovery.TransferInput(target_session_id=20), db, manager)
        recovery.student_consent(offer["id"], recovery.ConsentInput(decision="accepted"), db, learners[4])
    ready = Barrier(2, timeout=15)

    def approve(_):
        with sessions() as db:
            db.connection()
            ready.wait()
            try:
                recovery.approve(case, 10, recovery.Approval(), db, manager)
                return 200
            except HTTPException as error:
                db.rollback()
                assert error.status_code in (404, 409)
                return error.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(approve, range(2))).count(200) == 1
    with sessions() as db:
        assert db.get(Booking, 10).session_id == 20
        assert db.get(Booking, 11).session_id == 10
        assert db.get(Booking, 10).start_at == start + timedelta(minutes=45)
