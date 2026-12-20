"""Exercise billing balances, reservation policies and invoice accounting."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.dependencies import operations_user as current_user
from app.db.session import get_db
from app.db.base import Base
from app.modules.billing.api import router as billing_router
from app.modules.billing.models import CheckoutOrder
from app.modules.billing.models import (
    CreditAccount, CreditLedger, CreditLot, Invoice, InvoiceAdjustment, Payment,
    PaymentAllocation,
)
from app.modules.billing.service import (
    apply_credit_adjustment,
    issue_invoice_credits,
    reserve_credit,
    settle_credit,
    summary,
)
from app.modules.courses.models import Course
from app.modules.fleet.models import Vehicle
from app.modules.identity.models import OperationsAccount as Account
from app.modules.instructors.models import Instructor
from app.modules.routes.models import Route
from app.modules.scheduling.models import Booking
from app.modules.students.models import Student


@pytest.fixture
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    tables = [
        Account.__table__, Course.__table__, Booking.__table__, Invoice.__table__,
        Payment.__table__, PaymentAllocation.__table__, InvoiceAdjustment.__table__, CheckoutOrder.__table__,
        CreditAccount.__table__, CreditLot.__table__, CreditLedger.__table__,
    ]
    Base.metadata.create_all(engine, tables=tables)
    with Session(engine) as session:
        yield session
        session.rollback()
    engine.dispose()


def _account(db):
    user = Account(name="Student One", email="student@example.test", role="student", active=True)
    db.add(user)
    db.flush()
    return user


def _booking(db, student_id, *, category="two_wheeler", kind="practical"):
    booking = Booking(
        student_id=student_id, instructor_id=None, vehicle_id=1, route_id=None,
        category=category, start_at=datetime.now(timezone.utc) + timedelta(days=1),
        end_at=datetime.now(timezone.utc) + timedelta(days=1, minutes=45),
        status="confirmed", kind=kind,
    )
    db.add(booking)
    db.flush()
    return booking


def _credit_lot(db, student_id, category, count, *, expires_at=None, invoice_id=None):
    account = db.scalar(select(CreditAccount).where(
        CreditAccount.student_id == student_id, CreditAccount.category == category
    ))
    if account is None:
        account = CreditAccount(student_id=student_id, category=category)
        db.add(account)
        db.flush()
    lot = CreditLot(
        account_id=account.id, student_id=student_id, category=category,
        invoice_id=invoice_id, original_credits=count, available_credits=count,
        reserved_credits=0, used_credits=0, expires_at=expires_at,
    )
    db.add(lot)
    db.flush()
    return lot


def test_reservation_is_idempotent_and_terminal_booking_states_settle_once(db):
    student = _account(db)
    lot = _credit_lot(db, student.id, "two_wheeler", 2)
    completed = _booking(db, student.id)

    first_reservation = reserve_credit(db, completed)
    retry_reservation = reserve_credit(db, completed)
    assert retry_reservation.id == first_reservation.id
    assert (lot.available_credits, lot.reserved_credits, lot.used_credits) == (1, 1, 0)

    completed.status = "completed"
    first_settlement = settle_credit(db, completed)
    retry_settlement = settle_credit(db, completed)
    assert retry_settlement.id == first_settlement.id
    assert (lot.available_credits, lot.reserved_credits, lot.used_credits) == (1, 0, 1)

    cancelled = _booking(db, student.id)
    reserve_credit(db, cancelled)
    cancelled.status = "cancelled"
    settle_credit(db, cancelled)
    assert (lot.available_credits, lot.reserved_credits, lot.used_credits) == (1, 0, 1)

    no_show = _booking(db, student.id)
    reserve_credit(db, no_show)
    no_show.status = "no_show"
    settle_credit(db, no_show)
    assert (lot.available_credits, lot.reserved_credits, lot.used_credits) == (0, 0, 2)
    assert db.scalar(select(func.count()).select_from(CreditLedger).where(
        CreditLedger.booking_id == no_show.id
    )) == 2


def test_category_and_expiry_are_enforced_and_trials_do_not_spend(db):
    student = _account(db)
    _credit_lot(db, student.id, "two_wheeler", 1)
    _credit_lot(db, student.id, "four_wheeler", 2)
    _credit_lot(db, student.id, "two_wheeler", 1, expires_at=datetime.now(timezone.utc) - timedelta(days=1))

    trial = _booking(db, student.id, kind="trial")
    assert reserve_credit(db, trial) is None
    practical = _booking(db, student.id)
    reserve_credit(db, practical)
    competing = _booking(db, student.id)
    with pytest.raises(HTTPException) as error:
        reserve_credit(db, competing)
    assert error.value.status_code == 409

    four_wheeler = _booking(db, student.id, category="four_wheeler")
    assert reserve_credit(db, four_wheeler) is not None


def test_adjustments_are_audited_and_idempotent(db):
    student = _account(db)
    grant = apply_credit_adjustment(
        db, student_id=student.id, category="two_wheeler", credits=3,
        idempotency_key="manual-adjustment-001", reason="Service recovery",
        actor_id=student.id,
    )
    retried = apply_credit_adjustment(
        db, student_id=student.id, category="two_wheeler", credits=3,
        idempotency_key="manual-adjustment-001", reason="Service recovery",
        actor_id=student.id,
    )
    assert retried.id == grant.id
    assert db.scalar(select(func.sum(CreditLot.available_credits))) == 3
    with pytest.raises(HTTPException) as mismatched_retry:
        apply_credit_adjustment(
            db, student_id=student.id, category="two_wheeler", credits=2,
            idempotency_key="manual-adjustment-001", reason="Service recovery",
            actor_id=student.id,
        )
    assert mismatched_retry.value.status_code == 409
    with pytest.raises(HTTPException) as error:
        apply_credit_adjustment(
            db, student_id=student.id, category="two_wheeler", credits=-4,
            idempotency_key="manual-adjustment-002", reason="Correction",
            actor_id=student.id,
        )
    assert error.value.status_code == 409


def test_paid_invoice_issues_credits_once_and_summary_accounts_for_refunds(db):
    student = _account(db)
    course = Course(
        name="Two-wheeler package", category="two_wheeler", price=Decimal("100.00"),
        duration_days=60, lesson_count=8, curriculum="training", requirements="",
        additional=False, active=True,
    )
    db.add(course)
    db.flush()
    issued_at = datetime.now(timezone.utc)
    invoice = Invoice(
        invoice_number="INV-TEST-001", student_id=student.id, course_id=course.id,
        course_name=course.name, category=course.category, subtotal=Decimal("100.00"),
        discount_amount=Decimal("0.00"), total_amount=Decimal("100.00"),
        total_lessons=course.lesson_count, created_by_id=student.id,
    )
    db.add(invoice)
    db.flush()
    payment = Payment(
        receipt_number="RCT-TEST-001", invoice_id=invoice.id, student_id=student.id,
        amount=Decimal("100.00"), kind="payment", method="upi",
        idempotency_key="payment-test-0001", recorded_by_id=student.id,
    )
    db.add(payment)
    db.flush()

    issued = issue_invoice_credits(db, invoice)
    assert issued.available_delta == 8
    assert issue_invoice_credits(db, invoice) is None

    db.add(Payment(
        receipt_number="REF-TEST-001", invoice_id=invoice.id, student_id=student.id,
        amount=Decimal("20.00"), kind="refund", method="upi",
        idempotency_key="refund-test-0001", recorded_by_id=student.id,
    ))
    db.flush()
    totals = summary(db, issued_at - timedelta(days=1), issued_at + timedelta(days=1))
    assert totals == {"revenue": Decimal("80.00"), "outstanding": Decimal("0.00")}


def test_payment_and_refund_retries_create_one_transaction_and_one_credit_reversal(db):
    manager = Account(name="Manager", email="manager@example.test", role="manager", active=True)
    student = _account(db)
    course = Course(
        name="Four-wheeler package", category="four_wheeler", price=Decimal("120.00"),
        duration_days=90, lesson_count=6, curriculum="training", requirements="",
        additional=False, active=True,
    )
    db.add_all([manager, course])
    db.flush()
    invoice = Invoice(
        invoice_number="INV-API-001", student_id=student.id, course_id=course.id,
        course_name=course.name, category=course.category, subtotal=Decimal("120.00"),
        discount_amount=Decimal("0.00"), total_amount=Decimal("120.00"),
        total_lessons=course.lesson_count, created_by_id=manager.id,
    )
    db.add(invoice)
    db.flush()

    app = FastAPI()
    app.include_router(billing_router)

    def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[current_user] = lambda: manager
    payment_payload = {
        "amount": "120.00", "method": "upi", "idempotency_key": "api-payment-0001",
        "reference": "UPI-transaction-1",
    }
    refund_payload = {
        "amount": "120.00", "method": "upi", "idempotency_key": "api-refund-0001",
        "reference": "UPI-refund-1",
    }
    try:
        with TestClient(app) as client:
            first_payment = client.post(f"/billing/invoices/{invoice.id}/payments", json=payment_payload)
            retried_payment = client.post(f"/billing/invoices/{invoice.id}/payments", json=payment_payload)
            assert first_payment.status_code == retried_payment.status_code == 201
            assert first_payment.json()["id"] == retried_payment.json()["id"]

            first_refund = client.post(f"/billing/invoices/{invoice.id}/refunds", json=refund_payload)
            retried_refund = client.post(f"/billing/invoices/{invoice.id}/refunds", json=refund_payload)
            assert first_refund.status_code == retried_refund.status_code == 201
            assert first_refund.json()["id"] == retried_refund.json()["id"]
            assert db.scalar(select(func.count()).select_from(Payment).where(Payment.kind == "payment")) == 1
            assert db.scalar(select(func.count()).select_from(Payment).where(Payment.kind == "refund")) == 1
            assert db.scalar(select(func.count()).select_from(CreditLedger).where(
                CreditLedger.event_type == "refund_reversal"
            )) == 1
            credit_lot = db.scalar(select(CreditLot).where(CreditLot.invoice_id == invoice.id))
            assert credit_lot.available_credits == 0

            mismatched_retry = client.post(
                f"/billing/invoices/{invoice.id}/refunds",
                json={**refund_payload, "amount": "60.00"},
            )
            assert mismatched_retry.status_code == 409
    finally:
        app.dependency_overrides.clear()
