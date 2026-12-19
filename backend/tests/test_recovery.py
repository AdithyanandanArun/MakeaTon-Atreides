import app.main  # noqa: F401 -- register all cross-module scheduling tables
"""Focused SQLite recovery workflow tests; no shared database."""
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from app.db.base import Base
from app.modules.recovery import router as recovery
from app.modules.identity.models import Account, OperationsAccount, Role
from app.modules.instructors.models import Instructor
from app.modules.fleet.models import Vehicle
from app.modules.scheduling.models import Booking
from app.modules.scheduling.physical import PhysicalReservation
from app.modules.notifications.models import Notification
from app.modules.students.models import Student
from app.modules.documents import models as document_models  # noqa: F401
from app.modules.enquiries import models as enquiry_models  # noqa: F401
from app.modules.courses import models as course_models  # noqa: F401
from app.modules.billing import models as billing_models  # noqa: F401


@pytest.fixture
def env():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    yield seed_recovery(engine)
    engine.dispose()


def seed_recovery(engine):
    sessions = sessionmaker(engine, expire_on_commit=False)
    with sessions.begin() as db:
        db.add_all([OperationsAccount(id=i, name=str(i), role=role, active=True) for i, role in [(1,"manager"),(2,"instructor"),(3,"instructor"),(4,"student"),(5,"student")]])
        db.flush()
        db.add_all([Instructor(id=i, qualifications="A", categories=["four_wheeler"], weekdays=list(range(7)), opens="00:00", closes="23:59", leave=[], active=True) for i in (2,3)])
        db.add_all([Student(id=i, phone=str(i)) for i in (4,5)])
        db.add_all([Vehicle(id=i, plate=f"V{i}", category="four_wheeler", active=True) for i in (1,2,3)])
        start = (datetime.now(UTC) + timedelta(days=2)).replace(hour=4, minute=0, second=0, microsecond=0)
        db.add(PhysicalReservation(session_id=10, instructor_id=2, vehicle_id=1, start_at=start, end_at=start+timedelta(minutes=135), capacity=3, turn_minutes=45, turnaround_minutes=0, active=True))
        db.flush()
        db.add_all([Booking(id=i, session_id=10, student_id=student, instructor_id=2, vehicle_id=1, category="four_wheeler", start_at=start+timedelta(minutes=(i-10)*45), end_at=start+timedelta(minutes=(i-9)*45), status="confirmed", kind="trial") for i,student in [(10,4),(11,5)]])
    return sessions, start


def test_breakdown_group_approval_and_stale_conflict(env):
    sessions, start = env
    user = SimpleNamespace(id=1, role="manager")
    with sessions() as db:
        report = recovery.report(recovery.Report(kind="breakdown", vehicle_id=1, start_at=datetime.now(UTC), details="Failure"), db, user)
        case = report["id"]
        assert report["affected_booking_ids"] == [10,11]
        assert len(recovery.queue(db, user)) == 2
        with pytest.raises(HTTPException, match="learner consent"):
            recovery.approve(case, 10, recovery.Approval(vehicle_id=2, instructor_id=3, start_at=start), db, user)
        options = recovery.options(case, 10, db, user)
        assert any(o["same_time"] and o["vehicle_id"] == 2 for o in options)
    learners = {}
    with sessions() as db:
        for student_id in (4, 5):
            account_id = uuid4()
            learners[student_id] = SimpleNamespace(id=account_id, operations_id=student_id, role=Role.STUDENT)
            db.add(Account(id=account_id, operations_id=student_id, email=f"s{student_id}@example.test",
                           display_name="Student", password_hash="x", role=Role.STUDENT, active=True))
            db.get(Student, student_id).account_id = account_id
        db.commit()
        offer = recovery.propose(case, 10, recovery.ProposalInput(vehicle_id=2, instructor_id=3, start_at=start), db, user)
        for learner in learners.values():
            recovery.student_consent(offer["id"], recovery.ConsentInput(decision="accepted"), db, learner)
    with sessions.begin() as db:
        db.add(Booking(id=20, instructor_id=3, vehicle_id=2, category="four_wheeler", start_at=start, end_at=start+timedelta(minutes=30), status="confirmed", kind="test"))
    with sessions() as db:
        with pytest.raises(HTTPException) as error:
            recovery.approve(case, 10, recovery.Approval(), db, user)
        assert error.value.status_code == 409
        db.rollback()
        offer = recovery.propose(case, 10, recovery.ProposalInput(vehicle_id=3, instructor_id=2, start_at=start), db, user)
        for learner in learners.values():
            recovery.student_consent(offer["id"], recovery.ConsentInput(decision="accepted"), db, learner)
        result = recovery.approve(case, 10, recovery.Approval(), db, user)
        assert result["booking_ids"] == [10,11]
        assert recovery.queue(db, user) == []
        assert [db.get(Booking, i).vehicle_id for i in (10,11)] == [3,3]
        assert db.get(PhysicalReservation, 10).vehicle_id == 3
        assert db.get(Booking, 11).start_at == db.get(Booking, 10).end_at
        assert db.get(Vehicle, 1).active is False
        assert db.scalars(select(Notification)).all()


def test_absence_access_and_cancellation(env):
    sessions, start = env
    data = recovery.Report(kind="sickness", instructor_id=2, start_at=start-timedelta(minutes=1), end_at=start+timedelta(hours=1), details="Sick")
    with sessions() as db:
        with pytest.raises(HTTPException) as error:
            recovery.report(data, db, SimpleNamespace(id=3, role="instructor"))
        assert error.value.status_code == 403
        report = recovery.report(data, db, SimpleNamespace(id=2, role="instructor"))
        case = report["id"]
        with pytest.raises(HTTPException):
            recovery.queue(db, SimpleNamespace(id=2, role="instructor"))
        with pytest.raises(HTTPException):
            recovery.put_settings(recovery.Settings(), db, SimpleNamespace(id=1, role="staff"))
        recovery.cancel(case, 10, db, SimpleNamespace(id=1, role="staff"))
        assert all(db.get(Booking, i).status == "cancelled" for i in (10,11))
