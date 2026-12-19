"""Staff punch clock, approval, rate periods, duplicate-safe payouts, shared-session instructor pay."""
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.dependencies import operations_user
from app.db.base import Base
from app.db.session import get_db
from app.modules.billing.models import (
    InstructorRate, PayrollAdjustment, PayrollLine, PayrollPayment, PayrollRun, TeachingRecord,
)
from app.modules.fleet.models import Vehicle
from app.modules.identity.models import OperationsAccount as Account
from app.modules.instructors.models import Instructor
from app.modules.reports.api import router
from app.modules.reports.attendance import AttendanceBreak, AttendanceSchedule
from app.modules.reports.models import StaffPayout, StaffRate, StaffTimeEntry
from app.modules.scheduling.models import Booking
from app.modules.routes.models import Route
from app.modules.students.models import Student
from app.modules.courses.models import Course

P = "/reports/payroll/staff"
now = lambda: datetime.now(UTC)


@pytest.fixture
def env():
    engine = create_engine("sqlite+pysqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine, tables=[t.__table__ for t in (
        Account, Course, Student, Instructor, Route, Vehicle, Booking, InstructorRate, TeachingRecord, PayrollRun,
        PayrollLine, PayrollAdjustment, PayrollPayment, StaffRate, StaffPayout, StaffTimeEntry, AttendanceBreak, AttendanceSchedule)])
    db = sessionmaker(engine, expire_on_commit=False)()
    db.add_all([Account(id=1, name="Mgr", email="m@x.t", role="manager", active=True),
                Account(id=2, name="Staff", email="s@x.t", role="staff", active=True),
                Account(id=3, name="Coach", email="c@x.t", role="instructor", active=True),
                Account(id=4, name="L1", email="l1@x.t", role="student", active=True),
                Account(id=5, name="L2", email="l2@x.t", role="student", active=True)])
    db.flush()
    db.add(Instructor(id=3, qualifications="q", categories=[], weekdays=[], opens="09:00", closes="17:00", leave=[], active=True))
    db.add_all([Vehicle(id=1, plate="A", category="four_wheeler"), Vehicle(id=2, plate="B", category="four_wheeler")])
    db.commit()
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    who = {"id": 2}
    app.dependency_overrides[operations_user] = lambda: db.get(Account, who["id"])
    client = TestClient(app)
    client.as_ = lambda uid: who.update(id=uid)
    yield client, db
    engine.dispose()


def seed_entry(db, staff_id, start, hours, status="pending"):
    e = StaffTimeEntry(staff_id=staff_id, punch_in_at=start, punch_out_at=start + timedelta(hours=hours), status=status)
    db.add(e)
    db.commit()
    return e


def test_punch_flow_includes_instructor_attendance(env):
    c, db = env
    assert c.post(f"{P}/punch-in").status_code == 201
    assert c.post(f"{P}/punch-in").status_code == 409
    out = c.post(f"{P}/punch-out").json()
    assert out["status"] == "pending" and out["minutes"] is not None
    assert c.post(f"{P}/punch-out").status_code == 409
    c.as_(3)
    assert c.post(f"{P}/punch-in").status_code == 201
    assert c.post(f"{P}/punch-out").status_code == 200
    assert {row["staff_id"] for row in c.get(f"{P}/entries").json()} == {3}


def test_missed_punch_and_overlap_block_approval_until_corrected(env):
    c, db = env
    old = now() - timedelta(hours=30)
    db.add(StaffTimeEntry(staff_id=2, punch_in_at=old, status="open"))
    db.commit()
    entry = c.get(f"{P}/entries").json()[0]
    assert entry["flags"] == ["missed_punch_out"]
    assert c.post(f"{P}/punch-out").status_code == 409
    fixed = c.post(f"{P}/entries/{entry['id']}/correction", json={
        "punch_in_at": old.isoformat(), "punch_out_at": (old + timedelta(hours=8)).isoformat(), "reason": "forgot"}).json()
    assert fixed["status"] == "pending" and fixed["original_out_at"] is None and fixed["flags"] == []
    other = seed_entry(db, 2, old + timedelta(hours=4), 2)
    c.as_(1)
    assert "overlap" in c.get(f"{P}/entries?staff_id=2").json()[0]["flags"]
    assert c.post(f"{P}/entries/{other.id}/approve").status_code == 409
    c.as_(2)
    assert c.post(f"{P}/entries/{other.id}/approve").status_code == 403
    # moving the overlapping entry clears the flag
    c.post(f"{P}/entries/{other.id}/correction", json={
        "punch_in_at": (old + timedelta(hours=9)).isoformat(), "punch_out_at": (old + timedelta(hours=10)).isoformat(), "reason": "moved"})
    c.as_(1)
    assert c.post(f"{P}/entries/{other.id}/approve").status_code == 200


def test_rate_periods_and_duplicate_safe_payout(env):
    c, db = env
    t0 = datetime(2025, 1, 1, 9, tzinfo=UTC)
    t1 = datetime(2025, 2, 1, 9, tzinfo=UTC)
    a, b, pending = seed_entry(db, 2, t0, 2), seed_entry(db, 2, t1, 1), seed_entry(db, 2, t1 + timedelta(days=1), 1)
    c.as_(1)
    for start, rate in (("2025-01-01T00:00:00Z", "100.00"), ("2025-02-01T00:00:00Z", "200.00")):
        assert c.post(f"{P}/rates", json={"staff_id": 2, "hourly_rate": rate, "effective_from": start}).status_code == 201
    # back-dated insert keeps neighbours intact
    c.post(f"{P}/rates", json={"staff_id": 2, "hourly_rate": "50.00", "effective_from": "2024-12-01T00:00:00Z"})
    assert [r["effective_to"] is None for r in c.get(f"{P}/rates?staff_id=2").json()] == [True, False, False]
    assert c.post(f"{P}/rates", json={"staff_id": 3, "hourly_rate": "1.00", "effective_from": "2025-01-01T00:00:00Z"}).status_code == 404
    for e in (a, b):
        assert c.post(f"{P}/entries/{e.id}/approve").status_code == 200
    body = {"staff_id": 2, "start_at": "2025-01-01T00:00:00Z", "end_at": "2025-03-01T00:00:00Z",
            "method": "bank_transfer", "idempotency_key": "payout-key-1"}
    first, retry = c.post(f"{P}/payouts", json=body), c.post(f"{P}/payouts", json=body)
    assert first.status_code == 201 and retry.json()["id"] == first.json()["id"]
    assert first.json()["amount"] == "400.00" and first.json()["minutes"] == 180  # 2h@100 + 1h@200
    assert c.post(f"{P}/payouts", json={**body, "idempotency_key": "payout-key-2"}).status_code == 409  # nothing left
    assert c.post(f"{P}/payouts", json={**body, "method": "cash"}).status_code == 409  # key reuse
    assert c.post(f"{P}/entries/{a.id}/correction", json={
        "punch_in_at": t0.isoformat(), "punch_out_at": (t0 + timedelta(hours=5)).isoformat(), "reason": "late edit"}).status_code == 409
    assert db.get(StaffTimeEntry, pending.id).payout_id is None
    c.as_(2)
    assert c.post(f"{P}/payouts", json=body).status_code == 403


def test_report_breakdown_includes_staff_payroll(env):
    c, db = env
    from app.modules.reports import service
    t0 = datetime(2025, 1, 1, 9, tzinfo=UTC)
    e = seed_entry(db, 2, t0, 2, "approved")
    db.add(StaffRate(staff_id=2, hourly_rate=Decimal("100.00"), effective_from=t0 - timedelta(days=1), created_by_id=1))
    db.commit()
    from app.modules.billing.models import InvoiceLine, Invoice, Payment, PaymentAllocation, InvoiceAdjustment  # noqa
    report = service.staffpay.staff_accrual(db, t0 - timedelta(days=1), t0 + timedelta(days=1))
    assert report["due"] == Decimal("200.00") and report["paid"] == Decimal("0.00")


def test_instructor_pay_needs_approval_and_counts_shared_session_once(env):
    c, db = env
    start = datetime(2025, 3, 3, 9, tzinfo=UTC)
    for i in (0, 1):
        db.add(Booking(id=10 + i, student_id=None, instructor_id=3, vehicle_id=1 + i, category="four_wheeler", start_at=start,
                       end_at=start + timedelta(hours=1), status="completed", kind="practical"))
    db.commit()
    c.as_(3)
    ids = [c.post("/reports/payroll/teaching", json={"booking_id": 10 + i, "actual_minutes": 60, "idempotency_key": f"teach-key-{i}"}).json()["id"] for i in (0, 1)]
    c.as_(1)
    c.post("/reports/payroll/rates", json={"instructor_id": 3, "hourly_rate": "600.00", "effective_from": "2025-01-01T00:00:00Z"})
    run = {"start_at": "2025-03-01T00:00:00Z", "end_at": "2025-04-01T00:00:00Z", "idempotency_key": "run-key-0001"}
    empty = c.post("/reports/payroll/runs", json=run).json()
    assert empty["lines"] == []  # instructor-entered hours are unapproved
    for rid in ids:
        assert c.post(f"/reports/payroll/teaching/{rid}/approve").status_code == 200
    paid = c.post("/reports/payroll/runs", json={**run, "idempotency_key": "run-key-0002"}).json()
    assert len(paid["lines"]) == 1 and paid["totals"]["lesson_amount"] == "600.00"
    assert sorted(r["payable"] for r in c.get("/reports/payroll/teaching").json()) == [False, True]


def test_completion_teaching_records_share_payroll_session_with_manual_entry(env):
    from app.modules.billing.service import record_teaching_duration
    from app.modules.reports.service import record_teaching

    _, db = env
    start = datetime(2025, 3, 3, 9, tzinfo=UTC)
    bookings = []
    for i, offset in enumerate((0, 0, 2)):
        begins = start + timedelta(hours=offset)
        booking = Booking(
            student_id=None, instructor_id=3, vehicle_id=1 + i % 2,
            category="four_wheeler", start_at=begins, end_at=begins + timedelta(hours=1),
            status="completed", kind="practical", actual_teaching_started_at=begins,
            actual_teaching_ended_at=begins + timedelta(minutes=45),
        )
        db.add(booking)
        bookings.append(booking)
    db.flush()
    first = record_teaching_duration(db, bookings[0], actor_id=3)
    shared = record_teaching(db, booking_id=bookings[1].id, actual_minutes=45,
                             idempotency_key="shared-session", actor_id=3)
    other = record_teaching_duration(db, bookings[2], actor_id=3)
    assert first.session_key == shared.session_key != other.session_key
    assert (first.payable, shared.payable, other.payable) == (True, False, True)
    assert record_teaching_duration(db, bookings[0], actor_id=3).id == first.id
