"""Billing uses immutable course-enrolment purchase terms and credit lots."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.dependencies import operations_user as current_user
from app.db.base import Base
from app.db.session import get_db
from app.modules.billing.api import router as billing_router
from app.modules.billing.models import CheckoutOrder
from app.modules.billing.models import (
    BillingSettings,
    CreditAccount,
    CreditLedger,
    CreditLot,
    Invoice,
    InvoiceAdjustment,
    InvoiceLine,
    Payment,
    PaymentAllocation,
)
from app.modules.billing.service import reserve_credit, settle_credit
from app.modules.courses.models import Course, CourseEnrolment, CourseVersion
from app.modules.fleet.models import Vehicle
from app.modules.identity.models import OperationsAccount
from app.modules.instructors.models import Instructor
from app.modules.routes.models import Route
from app.modules.scheduling.models import Booking
from app.modules.students.models import Student


@pytest.fixture
def bridge_client():
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    tables = [
        OperationsAccount.__table__,
        Student.__table__,
        Course.__table__,
        CourseVersion.__table__,
        CourseEnrolment.__table__,
        Instructor.__table__,
        Route.__table__,
        Vehicle.__table__,
        Booking.__table__,
        Invoice.__table__,
        InvoiceLine.__table__,
        Payment.__table__,
        PaymentAllocation.__table__,
        InvoiceAdjustment.__table__, CheckoutOrder.__table__,
        BillingSettings.__table__,
        CreditAccount.__table__,
        CreditLot.__table__,
        CreditLedger.__table__,
    ]
    Base.metadata.create_all(engine, tables=tables)
    db = Session(engine, expire_on_commit=False)
    manager = OperationsAccount(
        id=1, name="Manager", email="manager@example.test", role="manager", active=True
    )
    learner = OperationsAccount(
        id=2, name="Learner", email="learner@example.test", role="student", active=True
    )
    other_learner = OperationsAccount(
        id=3, name="Other learner", email="other@example.test", role="student", active=True
    )
    db.add_all([manager, learner, other_learner])
    db.flush()
    course = Course(
        id=1,
        name="Current catalogue name",
        category="four_wheeler",
        price=Decimal("180.00"),
        duration_days=60,
        lesson_count=8,
        curriculum="Updated curriculum",
        requirements="Updated requirements",
        additional=False,
        active=False,
    )
    version = CourseVersion(
        id=1,
        course_id=course.id,
        version=1,
        name="Original City Package",
        category="four_wheeler",
        price=Decimal("100.00"),
        pricing_unit="package",
        duration_days=30,
        lesson_count=4,
        vehicle_categories=["four_wheeler"],
        lesson_types=[{
            "type": "practical", "count": 4, "duration_minutes": 45,
            "vehicle_category": "four_wheeler",
        }],
        included_services=["Home pickup"],
        theory_components=[],
        simulator_sessions=0,
        prerequisites=[],
        curriculum_items=[],
        curriculum="Original curriculum",
        requirements="Original terms",
    )
    db.add_all([
        Student(id=learner.id, phone="9000000000"),
        Student(id=other_learner.id, phone="9000000001"),
        course,
        version,
        Vehicle(id=1, category="four_wheeler", active=True, plate="MH-01-FG-0001"),
    ])
    db.flush()
    enrolment = CourseEnrolment(
        id=1,
        student_id=learner.id,
        course_id=course.id,
        course_version_id=version.id,
        vehicle_categories=["four_wheeler"],
        purchased_price=Decimal("100.00"),
        purchased_terms={
            "course_name": "Original City Package",
            "course_version": 1,
            "price": "100.00",
            "lesson_count": 4,
            "vehicle_categories": ["four_wheeler"],
            "included_services": ["Home pickup"],
        },
        credits_total={"four_wheeler:practical": 4, "theory": 2},
        credits_remaining={"four_wheeler:practical": 4, "theory": 2},
        status="active",
        created_by_id=manager.id,
    )
    db.add(enrolment)
    db.commit()

    app = FastAPI()
    app.include_router(billing_router)

    def database():
        yield db

    app.dependency_overrides[get_db] = database
    app.dependency_overrides[current_user] = lambda: manager
    try:
        with TestClient(app) as client:
            yield client, db, learner.id, other_learner.id
    finally:
        app.dependency_overrides.clear()
        db.close()
        Base.metadata.drop_all(engine, tables=list(reversed(tables)))
        engine.dispose()


def test_enrolment_invoice_freezes_purchase_and_only_grants_paid_credits(bridge_client):
    client, db, learner_id, other_learner_id = bridge_client
    payload = {
        "student_id": learner_id,
        "course_id": 1,
        "enrolment_id": 1,
        "category": "four_wheeler",
    }
    created = client.post("/billing/invoices", json=payload)
    assert created.status_code == 201, created.text
    invoice = created.json()
    assert invoice["enrolment_id"] == 1
    assert invoice["course_name"] == "Original City Package"
    assert Decimal(invoice["subtotal"]) == Decimal("100.00")
    assert invoice["total_lessons"] == 4
    assert invoice["status"] == "unpaid"
    assert db.scalar(select(CreditLot.id).where(CreditLot.invoice_id == invoice["id"])) is None
    booking = Booking(
        student_id=learner_id,
        instructor_id=None,
        vehicle_id=1,
        route_id=None,
        category="four_wheeler",
        start_at=datetime.now(timezone.utc) + timedelta(days=1),
        end_at=datetime.now(timezone.utc) + timedelta(days=1, minutes=45),
        status="confirmed",
        kind="practical",
    )
    db.add(booking)
    db.flush()
    with pytest.raises(HTTPException) as unpaid_error:
        reserve_credit(db, booking)
    assert unpaid_error.value.status_code == 409

    wrong_owner = client.post("/billing/invoices", json={
        **payload, "student_id": other_learner_id,
    })
    assert wrong_owner.status_code == 409
    wrong_category = client.post("/billing/invoices", json={
        **payload, "category": "two_wheeler",
    })
    assert wrong_category.status_code == 422
    assert client.post("/billing/invoices", json=payload).status_code == 409

    invoice_id = invoice["id"]
    partial = client.post(f"/billing/invoices/{invoice_id}/payments", json={
        "amount": "40.00", "method": "cash", "idempotency_key": "bridge-partial-payment",
    })
    assert partial.status_code == 201, partial.text
    assert db.scalar(select(CreditLot.id).where(CreditLot.invoice_id == invoice_id)) is None

    settled = client.post(f"/billing/invoices/{invoice_id}/payments", json={
        "amount": "60.00", "method": "upi", "idempotency_key": "bridge-final-payment",
    })
    assert settled.status_code == 201, settled.text
    lot = db.scalar(select(CreditLot).where(CreditLot.invoice_id == invoice_id))
    assert lot is not None and lot.available_credits == 4
    enrolment = db.get(CourseEnrolment, 1)
    assert enrolment.credits_remaining == {"four_wheeler:practical": 4, "theory": 2}
    assert db.scalar(select(CreditLedger.id).where(
        CreditLedger.invoice_id == invoice_id, CreditLedger.event_type == "purchase"
    )) is not None

    reserve_credit(db, booking)
    booking.status = "completed"
    settle_credit(db, booking)
    db.commit()
    assert lot.available_credits == 3
    assert enrolment.credits_remaining["four_wheeler:practical"] == 3

    refund = client.post(f"/billing/invoices/{invoice_id}/refunds", json={
        "amount": "25.00", "method": "upi", "idempotency_key": "bridge-refund-25",
    })
    assert refund.status_code == 201, refund.text
    assert lot.available_credits == 2
    assert enrolment.credits_remaining == {"four_wheeler:practical": 2, "theory": 2}


def test_combined_enrolment_has_one_invoice_per_selected_category(bridge_client):
    client, db, learner_id, _ = bridge_client
    enrolment = db.get(CourseEnrolment, 1)
    version = db.get(CourseVersion, 1)
    course = db.get(Course, 1)
    course.category = "combined"
    version.category = "combined"
    version.vehicle_categories = ["two_wheeler", "four_wheeler"]
    enrolment.vehicle_categories = ["two_wheeler", "four_wheeler"]
    enrolment.purchased_terms = {
        **enrolment.purchased_terms,
        "category": "combined",
        "vehicle_categories": ["two_wheeler", "four_wheeler"],
    }
    enrolment.credits_total = {
        "two_wheeler:practical": 3,
        "four_wheeler:practical": 4,
    }
    enrolment.credits_remaining = dict(enrolment.credits_total)
    db.commit()

    base_payload = {"student_id": learner_id, "course_id": course.id, "enrolment_id": enrolment.id}
    assert client.post("/billing/invoices", json=base_payload).status_code == 422

    two_wheeler = client.post("/billing/invoices", json={
        **base_payload, "category": "two_wheeler",
    })
    four_wheeler = client.post("/billing/invoices", json={
        **base_payload, "category": "four_wheeler",
    })
    assert two_wheeler.status_code == four_wheeler.status_code == 201
    assert two_wheeler.json()["total_lessons"] == 3
    assert four_wheeler.json()["total_lessons"] == 4
    assert two_wheeler.json()["id"] != four_wheeler.json()["id"]
    assert client.post("/billing/invoices", json={
        **base_payload, "category": "two_wheeler",
    }).status_code == 409



@pytest.fixture
def direct_bridge(monkeypatch):
    class DummyClient:
        def __init__(self, app):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
    monkeypatch.setitem(bridge_client.__wrapped__.__globals__, "TestClient", DummyClient)
    yield from bridge_client.__wrapped__()


def test_extra_lesson_price_and_receipt_tax_breakdown(direct_bridge):
    from app.modules.billing import api
    from app.modules.billing.schemas import BillingSettingsWrite, InvoiceCreate, PaymentCreate

    _, db, learner_id, _ = direct_bridge
    manager = db.get(OperationsAccount, 1)
    assert Decimal(api.billing_settings(db, manager)["extra_lesson_price"]) == 450
    api.update_billing_settings(BillingSettingsWrite(supplier_name="School", extra_lesson_price="525.00"), db, manager)
    invoice = api.create_invoice(InvoiceCreate.model_validate({
        "student_id": learner_id, "course_id": 1, "enrolment_id": 1,
        "additional_lessons": 2, "school_tax_treatment": "taxable", "school_tax_rate": 18,
        "additional_lines": [{"kind": "government_fee", "description": "RTO fee", "amount": "200", "tax_treatment": "non_gst"}],
    }), db, manager)
    lines = invoice["lines"]
    assert Decimal(lines[1]["base_amount"]) == 1050
    assert Decimal(lines[1]["tax_amount"]) == 189
    assert lines[2]["kind"] == "government_fee" and Decimal(lines[2]["tax_amount"]) == 0
    payment = api.record_payment(invoice["id"], PaymentCreate(amount="100", method="cash", idempotency_key="catalogue-receipt-test"), db, manager)
    assert api.get_receipt(payment.id, db, manager)["invoice_lines"] == lines
    assert api.download_receipt(payment.id, db, manager).status_code == 200
