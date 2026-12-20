"""Report aggregation, permissions, expense accounting, and export contracts."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.dependencies import operations_user as current_user
from app.db.base import Base
from app.db.session import get_db
from app.modules.billing.models import CheckoutOrder
from app.modules.billing.models import (
    InvoiceLine,
    InstructorRate, Invoice, InvoiceAdjustment, Payment, PaymentAllocation,
    PayrollAdjustment, PayrollLine, PayrollPayment, PayrollRun, TeachingRecord,
)
from app.modules.courses.models import Course
from app.modules.fleet.models import Incident, Vehicle, VehicleCost
from app.modules.fleet.plus import Reimbursement
from app.modules.identity.models import OperationsAccount as Account
from app.modules.instructors.models import Instructor
from app.modules.licensing.models import Application as LicenceApplication, TestAttempt as LicenceTestAttempt
from app.modules.reports.api import router
from app.modules.reports.attendance import AttendanceBreak, AttendanceSchedule
from app.modules.reports.models import Expense, StaffPayout, StaffRate, StaffTimeEntry
from app.modules.routes.models import Route
from app.modules.scheduling.models import Booking
from app.modules.students.models import Student


START = datetime(2025, 3, 1, tzinfo=UTC)
END = datetime(2025, 4, 1, tzinfo=UTC)


@pytest.fixture
def reports_client():
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    tables = [
        Account.__table__,
        Course.__table__,
        Student.__table__,
        Instructor.__table__,
        Route.__table__,
        Vehicle.__table__,
        Invoice.__table__, InvoiceLine.__table__,
        Payment.__table__,
        PaymentAllocation.__table__,
        InvoiceAdjustment.__table__, CheckoutOrder.__table__,
        InstructorRate.__table__,
        TeachingRecord.__table__,
        PayrollRun.__table__,
        PayrollLine.__table__,
        PayrollAdjustment.__table__,
        PayrollPayment.__table__,
        Booking.__table__,
        Expense.__table__, StaffRate.__table__, StaffPayout.__table__, StaffTimeEntry.__table__, AttendanceBreak.__table__, AttendanceSchedule.__table__,
        LicenceApplication.__table__,
        LicenceTestAttempt.__table__,
        Incident.__table__,
        VehicleCost.__table__,
        Reimbursement.__table__,
    ]
    Base.metadata.create_all(engine, tables=tables)
    session_factory = sessionmaker(engine, expire_on_commit=False)
    db = session_factory()
    db.add_all([
        Account(id=1, name="Mina Manager", email="manager@example.test", role="manager", active=True),
        Account(id=2, name="Asha Student", email="asha@example.test", role="student", active=True),
        Account(id=3, name="Ravi Instructor", email="ravi@example.test", role="instructor", active=True),
        Account(id=4, name="Noor Student", email="noor@example.test", role="student", active=True),
        Account(id=5, name="Sam Staff", email="staff@example.test", role="staff", active=True),
    ])
    db.flush()
    db.add_all([
        Course(
            id=1, name="Starter", category="four_wheeler", price=Decimal("1000.00"),
            duration_days=30, lesson_count=10, curriculum="Basics", requirements="Learner licence",
            additional=False, active=True,
        ),
        Student(
            id=2, phone="9000000001", enrolled_at=datetime(2025, 3, 10, tzinfo=UTC),
            trial_at=datetime(2025, 3, 5, tzinfo=UTC),
            test_result="pass", test_at=datetime(2025, 3, 25, tzinfo=UTC),
        ),
        Student(
            id=4, phone="9000000002", enrolled_at=datetime(2025, 3, 20, tzinfo=UTC),
            trial_at=None,  test_result="fail",
            test_at=datetime(2025, 3, 27, tzinfo=UTC),
        ),
        LicenceApplication(id=1, student_id=2, category="four_wheeler", kind="driving", status="issued"),
        LicenceApplication(id=2, student_id=4, category="four_wheeler", kind="driving", status="issued"),
        LicenceTestAttempt(
            id=1, application_id=1, number=1, starts_at=datetime(2025, 3, 25, tzinfo=UTC),
            location="Pune", outcome="passed",
        ),
        LicenceTestAttempt(
            id=2, application_id=2, number=1, starts_at=datetime(2025, 3, 27, tzinfo=UTC),
            location="Pune", outcome="failed",
        ),
        Instructor(
            id=3, qualifications="Certified", categories=["four_wheeler"], weekdays=[0, 1, 2, 3, 4],
            opens="09:00", closes="17:00", leave=[], active=True,
        ),
        Route(
            id=1, name="Central", categories=["four_wheeler"], pickups=["Office"],
            dropoffs=["Office"], checkpoints=[], distance_km=5.0, duration_minutes=60,
            difficulty="easy", active=True,
        ),
        Vehicle(id=1, category="four_wheeler", active=True, plate="KA-01-AA-0001"),
        Invoice(
            id=1, invoice_number="INV-TEST-1", student_id=2, course_id=1,
            course_name="Starter", category="four_wheeler", subtotal=Decimal("1000.00"),
            discount_amount=Decimal("0.00"), total_amount=Decimal("1000.00"),
            total_lessons=10, status="partial", created_by_id=1,
            created_at=datetime(2025, 3, 2, tzinfo=UTC),
        ),
        Payment(
            id=1, receipt_number="REC-TEST-1", invoice_id=1, student_id=2,
            amount=Decimal("200.00"), kind="payment", method="cash",
            idempotency_key="reports-test-payment", paid_at=datetime(2025, 3, 12, tzinfo=UTC),
            recorded_by_id=1,
        ),
        Booking(
            id=1, student_id=2, instructor_id=3, vehicle_id=1, route_id=1,
            category="four_wheeler", start_at=datetime(2025, 3, 15, 9, tzinfo=UTC),
            end_at=datetime(2025, 3, 15, 11, tzinfo=UTC), status="completed", kind="practical",
        ),
        Booking(
            id=2, student_id=4, instructor_id=3, vehicle_id=1, route_id=1,
            category="four_wheeler", start_at=datetime(2025, 3, 18, 9, tzinfo=UTC),
            end_at=datetime(2025, 3, 18, 10, tzinfo=UTC), status="cancelled", kind="practical",
        ),
        Expense(
            id=1, category="Fuel", description="March training fuel", amount=Decimal("125.00"),
            incurred_at=datetime(2025, 3, 8, tzinfo=UTC), created_by_id=1,
        ),
    ])
    db.commit()
    db.close()

    app = FastAPI()
    app.include_router(router, prefix="/api/v1")

    def open_session():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = open_session
    app.dependency_overrides[current_user] = lambda: Account(
        id=1, name="Mina Manager", email="manager@example.test", role="manager", active=True
    )
    with TestClient(app) as client:
        yield client, app
    app.dependency_overrides.clear()
    engine.dispose()


def period_query():
    return (
        f"start_at={START.isoformat().replace('+00:00', 'Z')}"
        f"&end_at={END.isoformat().replace('+00:00', 'Z')}"
    )


def test_report_summary_reconciles_source_records_and_operating_metrics(reports_client):
    client, _ = reports_client
    response = client.get(f"/api/v1/reports/summary?{period_query()}")

    assert response.status_code == 200, response.text
    report = response.json()
    breakdowns = report["breakdowns"]
    revenue = Decimal(str(report["financials"]["revenue"]))
    assert sum(Decimal(str(r["collections"])) for r in breakdowns["by_method"]) == revenue
    assert sum(Decimal(str(r["collections"])) for r in breakdowns["by_learner"]) == revenue
    assert set(breakdowns) == {
        "by_service", "by_method", "by_learner", "collections_by_line", "tax", "fees",
        "expense_categories", "reimbursements", "payroll",
    }
    assert report["totals"] == {
        "enrollments": 2,
        "attendance": 1,
        "completions": 1,
        "cancellations": 1,
        "trial_conversions": 1,
        "test_attempts": 2,
        "test_passes": 1,
        "test_outcomes": 2,
        "test_pass_rate": 50.0,
        "first_attempt_passes": 1,
        "first_attempt_outcomes": 2,
        "first_attempt_pass_rate": 50.0,
    }
    assert report["monthly"][0]["month"] == "2025-03"
    assert report["monthly"][0]["attendance"] == 1
    assert report["monthly"][0]["first_attempt_pass_rate"] == 50.0
    assert {key: report["financials"][key] for key in (
        "revenue", "outstanding", "expenses", "payroll_due", "payroll_paid", "profitability",
    )} == {
        "revenue": 200.0,
        "outstanding": 800.0,
        "expenses": 125.0,
        "payroll_due": 0.0,
        "payroll_paid": 0.0,
        "profitability": 75.0,
    }
    assert report["financials"]["net_income"] == 75.0
    assert report["financials"]["unclassified_collections"] == 200.0
    assert report["revenue_by_course"] == [{"course_name": "Starter", "source": "unspecified", "collections": 200.0}]
    instructor = report["instructor_performance"][0]
    assert (instructor["completed"], instructor["cancelled"], instructor["attendance_rate"]) == (1, 1, 50.0)
    vehicle = report["utilization"]["vehicles"][0]
    assert (vehicle["booking_count"], vehicle["scheduled_hours"], vehicle["delivered_hours"]) == (1, 2.0, 2.0)


def test_expense_creation_is_manager_owner_only_and_exports_are_permission_checked(reports_client):
    client, app = reports_client
    payload = {
        "category": "Repairs",
        "description": "Brake inspection",
        "amount": "45.50",
        "incurred_at": "2025-03-22T12:00:00Z",
    }
    created = client.post("/api/v1/reports/expenses", json=payload)
    assert created.status_code == 201, created.text
    assert created.json()["created_by_id"] == 1
    listed = client.get(f"/api/v1/reports/expenses?{period_query()}")
    assert listed.status_code == 200
    assert len(listed.json()) == 2

    csv_response = client.get(f"/api/v1/reports/export.csv?{period_query()}")
    assert csv_response.status_code == 200
    assert "text/csv" in csv_response.headers["content-type"]
    assert "Trial conversions" in csv_response.text
    assert "Brake inspection" in csv_response.text

    pdf_response = client.get(f"/api/v1/reports/export.pdf?{period_query()}")
    assert pdf_response.status_code == 200
    assert pdf_response.headers["content-type"] == "application/pdf"
    assert pdf_response.content.startswith(b"%PDF-")

    app.dependency_overrides[current_user] = lambda: Account(
        id=1, name="Mina Owner", email="owner@example.test", role="owner", active=True
    )
    assert client.post("/api/v1/reports/expenses", json=payload).status_code == 201

    app.dependency_overrides[current_user] = lambda: Account(
        id=5, name="Sam Staff", email="staff@example.test", role="staff", active=True
    )
    assert client.post("/api/v1/reports/expenses", json=payload).status_code == 403
    assert client.get(f"/api/v1/reports/export.csv?{period_query()}").status_code == 200

    app.dependency_overrides[current_user] = lambda: Account(
        id=2, name="Asha Student", email="asha@example.test", role="student", active=True
    )
    assert client.get(f"/api/v1/reports/summary?{period_query()}").status_code == 403
    assert client.get(f"/api/v1/reports/export.pdf?{period_query()}").status_code == 403


def test_report_range_and_expense_input_validation(reports_client):
    client, _ = reports_client
    reversed_range = client.get(
        "/api/v1/reports/summary?start_at=2025-04-01T00:00:00Z&end_at=2025-03-01T00:00:00Z"
    )
    assert reversed_range.status_code == 422
    naive_range = client.get(
        "/api/v1/reports/summary?start_at=2025-03-01T00:00:00&end_at=2025-04-01T00:00:00Z"
    )
    assert naive_range.status_code == 422
    invalid_expense = client.post("/api/v1/reports/expenses", json={
        "category": "Fuel",
        "description": "Bad amount",
        "amount": "0",
        "incurred_at": "2025-03-22T12:00:00Z",
    })
    assert invalid_expense.status_code == 422
