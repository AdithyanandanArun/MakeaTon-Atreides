"""Digital recovery consent across shared sessions."""
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from app.modules.identity.models import Account, Role
from app.modules.recovery import router as recovery
from app.modules.recovery.models import RecoveryProposal
from app.modules.scheduling.models import Booking
from app.modules.scheduling.physical import PhysicalReservation
from app.modules.students.models import Student
from test_recovery import env  # noqa: F401


def setup_case(sessions):
    accounts = {}
    with sessions() as db:
        for student_id in (4, 5):
            account_id = uuid4()
            accounts[student_id] = SimpleNamespace(id=account_id, operations_id=student_id, role=Role.STUDENT)
            db.add(Account(id=account_id, operations_id=student_id, email=f"s{student_id}@example.test", display_name="Student", password_hash="x", role=Role.STUDENT, active=True))
            db.get(Student, student_id).account_id = account_id
        db.commit()
        manager = SimpleNamespace(id=1, role="manager")
        case = recovery.report(recovery.Report(kind="breakdown", vehicle_id=1, start_at=datetime.now(UTC), details="Failure"), db, manager)["id"]
    return case, manager, accounts


def test_shared_consent_and_reserve(env):
    sessions, start = env
    case, manager, learners = setup_case(sessions)
    with sessions() as db:
        recovery.put_settings(recovery.Settings(reserve_vehicle_ids=[3]), db, manager)
        choices = recovery.options(case, 10, db, manager)
        assert choices and choices[0]["reserve"]
        offer = recovery.propose(case, 10, recovery.ProposalInput(vehicle_id=2, instructor_id=2, start_at=start), db, manager)
        assert offer["required_consents"] == 2
        with pytest.raises(HTTPException) as err:
            recovery.approve(case, 10, recovery.Approval(learner_confirmation=True), db, manager)
        assert err.value.status_code == 409
        assert len(recovery.student_proposals(db, learners[4])) == 1
        recovery.student_consent(offer["id"], recovery.ConsentInput(decision="accepted"), db, learners[4])
        with pytest.raises(HTTPException):
            recovery.student_consent(offer["id"], recovery.ConsentInput(decision="accepted"), db, learners[4])
        with pytest.raises(HTTPException):
            recovery.approve(case, 10, recovery.Approval(), db, manager)
        recovery.student_consent(offer["id"], recovery.ConsentInput(decision="accepted"), db, learners[5])
        assert recovery.approve(case, 10, recovery.Approval(), db, manager)["booking_ids"] == [10, 11]
        assert [db.get(Booking, i).vehicle_id for i in (10, 11)] == [2, 2]
        assert db.get(PhysicalReservation, 10).vehicle_id == 2
        assert db.get(RecoveryProposal, offer["id"]).status == "applied"


def test_decline_and_stale_seat(env):
    sessions, start = env
    case, manager, learners = setup_case(sessions)
    with sessions() as db:
        body = recovery.ProposalInput(vehicle_id=2, instructor_id=2, start_at=start)
        offer = recovery.propose(case, 10, body, db, manager)
        recovery.student_consent(offer["id"], recovery.ConsentInput(decision="declined"), db, learners[4])
        with pytest.raises(HTTPException):
            recovery.approve(case, 10, recovery.Approval(), db, manager)
        second = recovery.propose(case, 10, body, db, manager)
        db.get(Booking, 11).status = "cancelled"
        db.commit()
        with pytest.raises(HTTPException) as err:
            recovery.approve(case, 10, recovery.Approval(), db, manager)
        assert err.value.status_code == 409
        assert db.get(RecoveryProposal, second["id"]).status == "stale"
        assert db.get(Booking, 10).vehicle_id == 1


def test_moving_shared_session_preserves_turn_offsets(env):
    sessions, start = env
    with sessions.begin() as db:
        db.get(Booking, 10).kind = db.get(Booking, 11).kind = "practical"
    case, manager, learners = setup_case(sessions)
    with sessions() as db:
        option = next(option for option in recovery.options(case, 10, db, manager)
                      if not option["same_time"] and option["vehicle_id"] == 2 and option["instructor_id"] == 2)
        offer = recovery.propose(case, 10, recovery.ProposalInput(**{k: option[k] for k in ("vehicle_id", "instructor_id", "start_at")}), db, manager)
        for learner in learners.values():
            recovery.student_consent(offer["id"], recovery.ConsentInput(decision="accepted"), db, learner)
        recovery.approve(case, 10, recovery.Approval(), db, manager)
        first, second = db.get(Booking, 10), db.get(Booking, 11)
        reservation = db.get(PhysicalReservation, 10)
        assert first.end_at == second.start_at
        assert recovery.utc(first.start_at) == recovery.utc(option["start_at"])
        assert recovery.utc(reservation.start_at) == recovery.utc(option["start_at"])
        assert reservation.vehicle_id == 2
