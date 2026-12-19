"""Instalment milestones use isolated SQLite."""
from decimal import Decimal
import pytest
from fastapi import HTTPException
from sqlalchemy import func, select
from test_billing import db, _account, _booking  # noqa: F401
from app.modules.billing.models import CreditLedger, Invoice, Payment
from app.modules.billing.service import issue_invoice_credits, require_test_payment, reserve_credit, reverse_refunded_credits
from app.modules.courses.models import Course


def setup_invoice(db, *, plan="instalment", release="proportional"):
    user = _account(db)
    course = Course(name="Package", category="two_wheeler", price=Decimal("100.01"), duration_days=30, lesson_count=5, curriculum="Training", requirements="", additional=False, active=True)
    db.add(course)
    db.flush()
    invoice = Invoice(invoice_number="INV-MILESTONE", student_id=user.id, course_id=course.id, course_name=course.name, category=course.category, subtotal=Decimal("100.01"), discount_amount=Decimal("0"), total_amount=Decimal("100.01"), total_lessons=5, created_by_id=user.id, payment_plan=plan, credit_release=release, plan_approved_by_id=user.id if plan == "instalment" else None)
    db.add(invoice)
    db.flush()
    return invoice


def pay(db, invoice, amount, key):
    db.add(Payment(receipt_number=key, invoice_id=invoice.id, student_id=invoice.student_id, amount=Decimal(amount), kind="payment", method="cash", idempotency_key=key, recorded_by_id=invoice.created_by_id))
    db.flush()
    return issue_invoice_credits(db, invoice)


def test_proportional_milestones_and_test_gate(db):
    invoice = setup_invoice(db)
    assert pay(db, invoice, "50.00", "first-payment") is None
    with pytest.raises(HTTPException):
        require_test_payment(db, invoice.student_id, invoice.category)
    assert pay(db, invoice, "0.01", "second-payment").available_delta == 2
    assert issue_invoice_credits(db, invoice) is None
    assert pay(db, invoice, "50.00", "final-payment").available_delta == 3
    require_test_payment(db, invoice.student_id, invoice.category)
    assert db.scalar(select(func.sum(CreditLedger.available_delta)).where(CreditLedger.event_type == "purchase")) == 5


def test_full_credit_release_refund_is_safe(db):
    invoice = setup_invoice(db, release="full")
    assert pay(db, invoice, "50.01", "half-payment").available_delta == 5
    reverse_refunded_credits(db, invoice, Decimal("0.01"), invoice.created_by_id)
    assert db.scalar(select(func.sum(CreditLedger.available_delta)).where(CreditLedger.event_type == "refund_reversal")) == -5


def test_default_full_requires_settlement(db):
    invoice = setup_invoice(db, plan="full")
    assert pay(db, invoice, "50.01", "half-payment") is None
    assert pay(db, invoice, "50.00", "final-payment").available_delta == 5


def test_refund_cannot_revoke_reserved_credits(db):
    from app.modules.billing.models import CreditLot
    invoice = setup_invoice(db, release="full")
    pay(db, invoice, "50.01", "half-payment")
    lot = db.scalar(select(CreditLot).where(CreditLot.invoice_id == invoice.id))
    lot.available_credits -= 1
    lot.reserved_credits += 1
    db.flush()
    with pytest.raises(HTTPException) as error:
        reverse_refunded_credits(db, invoice, Decimal("0.01"), invoice.created_by_id)
    assert error.value.status_code == 409
    assert lot.available_credits == 4


def test_practical_can_be_reserved_before_balance_but_test_requires_settlement(db):
    invoice = setup_invoice(db)
    pay(db, invoice, "50.01", "joining-payment")
    practical = _booking(db, invoice.student_id)
    assert reserve_credit(db, practical).reserved_delta == 1
    with pytest.raises(HTTPException) as error:
        require_test_payment(db, invoice.student_id, invoice.category)
    assert error.value.status_code == 409

    pay(db, invoice, "50.00", "balance-payment")
    require_test_payment(db, invoice.student_id, invoice.category)
    db.add(Payment(receipt_number="refund", invoice_id=invoice.id, student_id=invoice.student_id, amount=Decimal("0.01"), kind="refund", method="cash", idempotency_key="refund", recorded_by_id=invoice.created_by_id))
    db.flush()
    with pytest.raises(HTTPException) as error:
        require_test_payment(db, invoice.student_id, invoice.category)
    assert error.value.status_code == 409


def test_test_gate_preserves_legacy_full_payment_invoices(db):
    invoice = setup_invoice(db, plan="full")
    require_test_payment(db, invoice.student_id, invoice.category)
    require_test_payment(db, invoice.student_id, "four_wheeler")
