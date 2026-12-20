"""GST invoice snapshots, payment reconciliation, and actual-time payroll."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.dependencies import operations_user as current_user
from app.db.base import Base
from app.db.session import get_db
from app.modules.billing.api import router as billing_router
from app.modules.billing.models import CheckoutOrder
from app.modules.billing.models import (
    BillingSettings, CreditAccount, CreditLedger, CreditLot, Invoice,
    InvoiceAdjustment, InvoiceLine, Payment, PaymentAllocation,
)
from app.modules.courses.models import Course
from app.modules.fleet.models import Vehicle
from app.modules.identity.models import OperationsAccount as Account
from app.modules.instructors.models import Instructor
from app.modules.reports.api import router as reports_router
from app.modules.reports.attendance import AttendanceBreak, AttendanceSchedule
from app.modules.reports.models import Expense, StaffPayout, StaffRate, StaffTimeEntry
from app.modules.routes.models import Route
from app.modules.scheduling.models import Booking
from app.modules.students.models import Student
from app.modules.billing.models import (
    InstructorRate, PayrollAdjustment, PayrollLine, PayrollPayment, PayrollRun, TeachingRecord,
)


@pytest.fixture
def finance_client():
    engine = create_engine(
        "sqlite+pysqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    tables = [
        Account.__table__, Course.__table__, Student.__table__, Instructor.__table__,
        Route.__table__, Vehicle.__table__, Booking.__table__, Invoice.__table__,
        InvoiceLine.__table__, Payment.__table__, PaymentAllocation.__table__,
        InvoiceAdjustment.__table__, CheckoutOrder.__table__, BillingSettings.__table__, CreditAccount.__table__,
        CreditLot.__table__, CreditLedger.__table__, Expense.__table__, StaffRate.__table__, StaffPayout.__table__, StaffTimeEntry.__table__, AttendanceBreak.__table__, AttendanceSchedule.__table__,
        InstructorRate.__table__, TeachingRecord.__table__, PayrollRun.__table__,
        PayrollLine.__table__, PayrollAdjustment.__table__, PayrollPayment.__table__,
    ]
    Base.metadata.create_all(engine, tables=tables)
    db = Session(engine, expire_on_commit=False)
    manager = Account(id=1, name="Manager", email="manager@example.test", role="manager", active=True)
    db.add_all([
        manager,
        Account(id=2, name="Learner", email="learner@example.test", role="student", active=True),
        Account(id=3, name="Coach", email="coach@example.test", role="instructor", active=True),
        Account(id=4, name="Payer", email="payer@example.test", role="parent", active=True),
    ])
    db.flush()
    db.add_all([
        Course(
            id=1, name="Road Basics", category="four_wheeler", price=Decimal("100.00"),
            duration_days=30, lesson_count=2, curriculum="City", requirements="Learner permit",
            additional=False, active=True,
        ),
        Student(id=2, phone="9000000000"),
        Instructor(
            id=3, qualifications="Certified", categories=["four_wheeler"], weekdays=list(range(7)),
            opens="06:00", closes="20:00", leave=[], active=True,
        ),
        Vehicle(id=1, category="four_wheeler", active=True, plate="MH-01-FG-0001"),
        Route(
            id=1, name="City route", categories=["four_wheeler"], pickups=["School"],
            dropoffs=["School"], checkpoints=[], distance_km=5, duration_minutes=60,
            difficulty="easy", active=True,
        ),
    ])
    db.commit()
    app = FastAPI()
    app.include_router(billing_router)
    app.include_router(reports_router)

    def database():
        yield db

    app.dependency_overrides[get_db] = database
    app.dependency_overrides[current_user] = lambda: manager
    with TestClient(app) as client:
        yield client, db, app
    app.dependency_overrides.clear()
    db.close()
    engine.dispose()


def test_gst_invoice_payment_retry_adjustment_and_reconciliation(finance_client):
    client, _, app = finance_client
    configured = client.put("/billing/settings", json={
        "supplier_name": "FirstGear Pune", "supplier_gstin": "27ABCDE1234F1Z5",
        "state_code": "27", "address": "Pune, Maharashtra",
    })
    assert configured.status_code == 200, configured.text

    created = client.post("/billing/invoices", json={
        "student_id": 2, "course_id": 1, "category": "four_wheeler",
        "discount_amount": "10.00", "school_tax_rate": "18.00",
        "place_of_supply_state_code": "27", "payer_name": "Learner",
        "payer_gstin": "27ABCDE1234F1Z5",
        "payer_id": 4,
        "additional_lines": [{
            "kind": "government_fee", "description": "RTO licence fee", "amount": "30.00",
        }],
    })
    assert created.status_code == 201, created.text
    invoice = created.json()
    assert invoice["supplier_gstin"] == "27ABCDE1234F1Z5"
    assert invoice["tax_amount"] == "16.62"
    assert invoice["total_amount"] == "136.62"
    assert [line["kind"] for line in invoice["lines"]] == ["school_fee", "government_fee"]
    assert invoice["lines"][1]["tax_amount"] == "0.00"
    assert client.get(f"/billing/invoices/{invoice['id']}/document.pdf").content.startswith(b"%PDF-")
    app.dependency_overrides[current_user] = lambda: Account(
        id=4, name="Payer", email="payer@example.test", role="parent", active=True
    )
    parent_billing = client.get("/billing/overview")
    assert parent_billing.status_code == 200
    assert [item["id"] for item in parent_billing.json()["invoices"]] == [invoice["id"]]
    app.dependency_overrides[current_user] = lambda: Account(
        id=1, name="Manager", email="manager@example.test", role="manager", active=True
    )

    payment_payload = {
        "amount": "50.00", "method": "card", "idempotency_key": "gst-partial-payment-1",
        "reference": "CARD-123",
    }
    first = client.post(f"/billing/invoices/{invoice['id']}/payments", json=payment_payload)
    retry = client.post(f"/billing/invoices/{invoice['id']}/payments", json=payment_payload)
    assert first.status_code == retry.status_code == 201
    assert first.json()["id"] == retry.json()["id"]
    assert client.get(f"/billing/payments/{first.json()['id']}/receipt.pdf").content.startswith(b"%PDF-")
    assert client.post(f"/billing/invoices/{invoice['id']}/payments", json={
        **payment_payload, "amount": "49.00",
    }).status_code == 409

    adjustment_payload = {
        "amount_delta": "-5.00", "reason": "Approved fee correction",
        "idempotency_key": "invoice-correction-1",
    }
    adjustment = client.post(f"/billing/invoices/{invoice['id']}/adjustments", json=adjustment_payload)
    retried_adjustment = client.post(f"/billing/invoices/{invoice['id']}/adjustments", json=adjustment_payload)
    assert adjustment.status_code == retried_adjustment.status_code == 201
    assert adjustment.json()["id"] == retried_adjustment.json()["id"]

    now = datetime.now(UTC)
    reconciliation = client.get("/billing/reconciliation", params={
        "start_at": (now - timedelta(days=1)).isoformat(),
        "end_at": (now + timedelta(days=1)).isoformat(),
    })
    assert reconciliation.status_code == 200, reconciliation.text
    body = reconciliation.json()
    assert body["balanced"] is True
    assert body["invoices"]["tax"] == "16.62"
    assert body["invoices"]["outstanding"] == "81.62"
    assert body["payments"]["net_cash"] == "50.00"


def test_payroll_uses_actual_minutes_historical_rates_and_idempotent_payouts(finance_client):
    client, db, _ = finance_client
    now = datetime.now(UTC)
    booking = Booking(
        student_id=2, instructor_id=3, vehicle_id=1, route_id=1,
        category="four_wheeler", start_at=now, end_at=now + timedelta(hours=1),
        status="completed", kind="practical",
    )
    db.add(booking)
    db.commit()

    rate = client.post("/reports/payroll/rates", json={
        "instructor_id": 3, "hourly_rate": "600.00",
        "effective_from": (now - timedelta(days=1)).isoformat(),
    })
    assert rate.status_code == 201, rate.text
    teaching_payload = {
        "booking_id": booking.id, "actual_minutes": 35,
        "idempotency_key": "lesson-time-actual-1",
    }
    teaching = client.post("/reports/payroll/teaching", json=teaching_payload)
    teaching_retry = client.post("/reports/payroll/teaching", json=teaching_payload)
    assert teaching.status_code == teaching_retry.status_code == 201
    assert teaching.json()["id"] == teaching_retry.json()["id"]

    run_payload = {
        "start_at": (now - timedelta(hours=1)).isoformat(),
        "end_at": (now + timedelta(hours=2)).isoformat(),
        "idempotency_key": "payroll-period-actual-1",
    }
    run = client.post("/reports/payroll/runs", json=run_payload)
    retry = client.post("/reports/payroll/runs", json=run_payload)
    assert run.status_code == retry.status_code == 201
    assert run.json()["id"] == retry.json()["id"]
    assert run.json()["totals"]["teaching_minutes"] == 35
    assert run.json()["totals"]["payable"] == "350.00"
    updated_rate = client.post("/reports/payroll/rates", json={
        "instructor_id": 3, "hourly_rate": "900.00",
        "effective_from": (now + timedelta(hours=1)).isoformat(),
    })
    assert updated_rate.status_code == 201, updated_rate.text
    frozen_detail = client.get(f"/reports/payroll/runs/{run.json()['id']}").json()
    assert frozen_detail["lines"][0]["hourly_rate"] == "600.00"

    payout_payload = {
        "instructor_id": 3, "amount": "200.00", "method": "bank_transfer",
        "reference": "PAY-1", "idempotency_key": "payroll-payout-partial-1",
    }
    payout = client.post(f"/reports/payroll/runs/{run.json()['id']}/payments", json=payout_payload)
    payout_retry = client.post(f"/reports/payroll/runs/{run.json()['id']}/payments", json=payout_payload)
    assert payout.status_code == payout_retry.status_code == 201
    assert payout.json()["id"] == payout_retry.json()["id"]

    adjustment_payload = {
        "instructor_id": 3, "amount_delta": "50.00", "reason": "Approved travel adjustment",
        "idempotency_key": "payroll-travel-adjustment-1",
    }
    assert client.post(f"/reports/payroll/runs/{run.json()['id']}/adjustments", json=adjustment_payload).status_code == 201
    final_payout = client.post(f"/reports/payroll/runs/{run.json()['id']}/payments", json={
        "instructor_id": 3, "amount": "200.00", "method": "upi",
        "idempotency_key": "payroll-payout-final-1",
    })
    assert final_payout.status_code == 201, final_payout.text
    detail = client.get(f"/reports/payroll/runs/{run.json()['id']}").json()
    assert detail["status"] == "paid"
    assert detail["totals"]["payable"] == "400.00"
    assert detail["totals"]["paid"] == "400.00"
    assert detail["totals"]["due"] == "0.00"
