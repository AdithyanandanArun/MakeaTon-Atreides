from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.modules.billing.gateway import (CheckoutOrder, ConfirmOrder, CreateOrder, confirm, create_order, reconcile_due)
from app.modules.billing.models import CreditAccount, CreditLedger, CreditLot, Invoice, InvoiceAdjustment, Payment, PaymentAllocation
from app.modules.courses.models import Course
from app.modules.identity.models import OperationsAccount
from app.modules.scheduling.models import Booking
from app.modules.routes.models import Route  # noqa: F401
from app.modules.fleet.models import Vehicle  # noqa: F401
from app.modules.instructors.models import Instructor  # noqa: F401
from app.modules.students.models import Student  # noqa: F401


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.setenv("CHECKOUT_PROVIDER", "sandbox")
    monkeypatch.setattr("app.modules.billing.gateway.get_settings", lambda: SimpleNamespace(app_env="development"))
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine, tables=[OperationsAccount.__table__, Course.__table__, Booking.__table__,
        Invoice.__table__, Payment.__table__, PaymentAllocation.__table__, InvoiceAdjustment.__table__,
        CreditAccount.__table__, CreditLot.__table__, CreditLedger.__table__, CheckoutOrder.__table__])
    with Session(engine) as db:
        user = OperationsAccount(name="Student", email="student@checkout.test", role="student", active=True)
        course = Course(name="Course", category="two_wheeler", price=Decimal("100"), duration_days=30,
                        lesson_count=2, curriculum="", requirements="", additional=False, active=True)
        db.add_all([user, course]); db.flush()
        invoice = Invoice(invoice_number="INV-CHECKOUT", student_id=user.id, course_id=course.id,
            course_name="Course", category="two_wheeler", subtotal=Decimal("100"), total_amount=Decimal("100"),
            total_lessons=2, created_by_id=user.id)
        db.add(invoice); db.commit()
        yield db, user, invoice
    engine.dispose()


def test_sandbox_partial_confirmation_is_idempotent(setup):
    from app.modules.billing.api import record_payment
    from app.modules.billing.schemas import PaymentCreate

    db, user, invoice = setup
    payload = CreateOrder(invoice_id=invoice.id, amount=Decimal("50"), idempotency_key=uuid4())
    order = create_order(payload, db, user)
    assert create_order(payload, db, user)["id"] == order["id"]
    assert create_order(payload.model_copy(update={"idempotency_key": uuid4()}), db, user)["id"] == order["id"]
    desk_payment = PaymentCreate(amount=Decimal("60"), method="cash", idempotency_key="desk-payment")
    with pytest.raises(HTTPException, match="online payment is open"):
        record_payment(invoice.id, desk_payment, db, SimpleNamespace(id=user.id, role="staff"))
    db.rollback()
    confirmation = ConfirmOrder(payment_id="sandbox_" + order["id"], signature="development-only")
    assert confirm(order["id"], confirmation, db, user)["status"] == "paid"
    assert confirm(order["id"], confirmation, db, user)["status"] == "paid"
    assert len(db.scalars(select(Payment)).all()) == 1
    assert invoice.status == "partially_paid"


def test_authorization_and_invalid_confirmation(setup):
    db, user, invoice = setup
    other = SimpleNamespace(id=user.id + 1, role="student")
    with pytest.raises(HTTPException) as error:
        create_order(CreateOrder(invoice_id=invoice.id, amount=Decimal("10"), idempotency_key=uuid4()), db, other)
    assert error.value.status_code == 404
    order = create_order(CreateOrder(invoice_id=invoice.id, amount=Decimal("10"), idempotency_key=uuid4()), db, user)
    with pytest.raises(HTTPException):
        confirm(order["id"], ConfirmOrder(payment_id="bad", signature="bad"), db, user)
    assert db.get(CheckoutOrder, order["id"]).status == "pending"
    assert reconcile_due(db)["paid"] == 0
    assert not db.scalars(select(Payment)).all()


def test_sandbox_forbidden_outside_development(monkeypatch):
    from app.modules.billing.gateway import SandboxAdapter
    monkeypatch.setattr("app.modules.billing.gateway.get_settings", lambda: SimpleNamespace(app_env="production"))
    with pytest.raises(HTTPException):
        SandboxAdapter()


def test_razorpay_webhook_verification_duplicate_and_atomic_rollback(setup, monkeypatch):
    import asyncio
    import json
    from starlette.requests import Request
    from app.modules.billing import gateway

    db, user, invoice = setup
    order = CheckoutOrder(id=str(uuid4()), invoice_id=invoice.id, actor_id=user.id,
                          amount=Decimal("50"), provider="razorpay",
                          provider_order_id="order_test", status="pending")
    db.add(order)
    db.commit()
    class Adapter:
        def verify_webhook(self, body, signature):
            if signature != "valid":
                raise HTTPException(400, "Invalid webhook signature.")
            assert isinstance(body, str)
    monkeypatch.setattr(gateway, "get_adapter", lambda name: Adapter())
    payment = {"id": "pay_test", "order_id": "order_test", "amount": 5000,
               "currency": "INR", "status": "captured", "method": "upi"}
    data = json.dumps({"event": "payment.captured", "payload": {"payment": {"entity": payment}}}).encode()
    def deliver(signature="valid"):
        async def receive():
            return {"type": "http.request", "body": data, "more_body": False}
        request = Request({"type": "http", "headers": [(b"x-razorpay-signature", signature.encode())]}, receive)
        return asyncio.run(gateway.razorpay_webhook(request, db))

    with pytest.raises(HTTPException) as error:
        deliver("invalid")
    assert error.value.status_code == 400
    assert not db.scalars(select(Payment)).all()

    original_commit = db.commit
    def failed_commit():
        raise RuntimeError("simulated transaction failure")
    monkeypatch.setattr(db, "commit", failed_commit)
    with pytest.raises(RuntimeError):
        deliver()
    db.rollback()
    assert db.get(CheckoutOrder, order.id).status == "pending"
    assert not db.scalars(select(Payment)).all()
    assert not db.scalars(select(PaymentAllocation)).all()
    assert not db.scalars(select(CreditLedger)).all()
    monkeypatch.setattr(db, "commit", original_commit)
    assert deliver() == {"status": "paid"}
    assert deliver() == {"status": "paid"}
    assert len(db.scalars(select(Payment)).all()) == 1
    assert len(db.scalars(select(PaymentAllocation)).all()) == 1
    assert not db.scalars(select(CreditLedger)).all()
    payment["id"] = "pay_other"
    data = json.dumps({"event": "payment.captured", "payload": {"payment": {"entity": payment}}}).encode()
    with pytest.raises(HTTPException) as error:
        deliver()
    assert error.value.status_code == 409


def test_uncertain_creation_can_recover_by_receipt_without_creating_or_settling_again(setup, monkeypatch):
    from app.modules.billing import gateway

    db, user, invoice = setup
    class Adapter:
        name = "razorpay"
        key = "rzp_test_fake"
        created = 0
        found = None
        def create(self, order):
            self.created += 1
            raise TimeoutError("response lost")
        def find_order(self, order):
            return self.found
        def payments(self, order):
            return []
    adapter = Adapter()
    monkeypatch.setattr(gateway, "get_adapter", lambda *args: adapter)
    payload = CreateOrder(invoice_id=invoice.id, amount=Decimal("50"), idempotency_key=uuid4())
    with pytest.raises(HTTPException) as error:
        create_order(payload, db, user)
    assert error.value.status_code == 503
    assert create_order(payload, db, user)["status"] == "creating"
    assert adapter.created == 1
    assert not db.scalars(select(Payment)).all()
    adapter.found = {"id": "order_recovered", "receipt": str(payload.idempotency_key),
                     "amount": 5000, "currency": "USD", "status": "created"}
    with pytest.raises(HTTPException) as error:
        create_order(payload, db, user)
    assert error.value.status_code == 409
    assert db.get(CheckoutOrder, str(payload.idempotency_key)).provider_order_id is None
    adapter.found["currency"] = "INR"
    recovered = create_order(payload, db, user)
    assert recovered["status"] == "pending" and recovered["provider_order_id"] == "order_recovered"
    assert adapter.created == 1
    assert not db.scalars(select(Payment)).all()


def test_reconciliation_recovers_creating_order(setup, monkeypatch):
    from app.modules.billing import gateway

    db, user, invoice = setup
    order = CheckoutOrder(id=str(uuid4()), invoice_id=invoice.id, actor_id=user.id,
                          amount=Decimal("50"), provider="razorpay", status="creating")
    db.add(order)
    db.commit()
    class Adapter:
        def find_order(self, order):
            return {"id": "order_found", "receipt": order.id, "amount": 5000,
                    "currency": "INR", "status": "created"}
        def payments(self, order):
            return []
    monkeypatch.setattr(gateway, "get_adapter", lambda *args: Adapter())
    assert reconcile_due(db) == {"checked": 1, "paid": 0, "errors": 0}
    assert db.get(CheckoutOrder, order.id).status == "pending"
    assert not db.scalars(select(Payment)).all()


def test_checkout_registered_once():
    import warnings
    from app.main import app
    from fastapi.openapi.utils import get_openapi

    with warnings.catch_warnings():
        warnings.filterwarnings("error", message="Duplicate Operation ID.*")
        schema = get_openapi(title="FirstGear", version="test", routes=app.routes)
    assert "post" in schema["paths"]["/api/v1/billing/checkout/webhooks/razorpay"]


def test_checkout_mode_defaults_to_manual_and_checks_role(setup, monkeypatch):
    from app.modules.billing.gateway import checkout_mode

    _, student, _ = setup
    assert checkout_mode(student) == {"mode": "sandbox"}
    monkeypatch.delenv("CHECKOUT_PROVIDER", raising=False)
    assert checkout_mode(student) == {"mode": "manual"}
    with pytest.raises(HTTPException) as denied:
        checkout_mode(SimpleNamespace(role="instructor"))
    assert denied.value.status_code == 403
