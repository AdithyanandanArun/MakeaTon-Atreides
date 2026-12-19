"""Hosted test-mode checkout. Register ``router`` explicitly in the application.

Providers are selected per deployment; only Razorpay test keys are accepted.
Uncertain creations are recovered by receipt, amount and currency; an absent
provider result remains unresolved and requires staff investigation. Never retry
creation or infer payment from a missing or merely created provider order.
"""
import json
import os
import uuid
from decimal import Decimal
from types import SimpleNamespace

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import ForeignKey, Integer, Numeric, String, select
from sqlalchemy.orm import Mapped, mapped_column

from app.api.dependencies import DatabaseSession, OperationsUser
from app.core.config import get_settings
from app.db.base import Base
from app.modules.billing.api import _invoice_balance, _record_payment
from app.modules.billing.models import Invoice, Payment
from app.modules.billing.schemas import PaymentCreate

router = APIRouter(prefix="/billing/checkout", tags=["checkout"])


class CheckoutOrder(Base):
    __tablename__ = "billing_checkout_orders"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("billing_invoices.id"), nullable=False, index=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id"), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    provider_order_id: Mapped[str | None] = mapped_column(String(100), unique=True)
    provider_payment_id: Mapped[str | None] = mapped_column(String(100), unique=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="creating")
    payment_id: Mapped[int | None] = mapped_column(ForeignKey("billing_payments.id"))


class CreateOrder(BaseModel):
    invoice_id: int = Field(gt=0)
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    idempotency_key: uuid.UUID


class ConfirmOrder(BaseModel):
    payment_id: str = Field(min_length=1, max_length=100)
    signature: str = Field(min_length=1, max_length=512)


class RazorpayAdapter:
    name = "razorpay"

    def __init__(self):
        key, secret = os.getenv("RAZORPAY_KEY_ID", ""), os.getenv("RAZORPAY_KEY_SECRET", "")
        if not key.startswith("rzp_test_") or not secret:
            raise HTTPException(503, "Razorpay test credentials are not configured.")
        try:
            import razorpay
        except ImportError as exc:
            raise HTTPException(503, "Razorpay SDK is not installed.") from exc
        self.key = key
        self.client = razorpay.Client(auth=(key, secret))

    def create(self, order):
        return self.client.order.create({"amount": int(order.amount * 100), "currency": "INR", "receipt": order.id})["id"]

    def find_order(self, order):
        matches = []
        for skip in range(0, 10000, 100):
            page = self.client.order.all({"count": 100, "skip": skip})
            items = page.get("items")
            if not isinstance(items, list):
                raise ValueError("Invalid provider order list")
            matches.extend(item for item in items if item.get("receipt") == order.id)
            if len(items) < 100:
                break
        else:
            raise ValueError("Provider order search exceeded its limit")
        if len(matches) > 1:
            raise ValueError("Multiple provider orders match receipt")
        return matches[0] if matches else None

    def verify(self, order, payment_id, signature):
        try:
            return self.client.utility.verify_payment_signature({"razorpay_order_id": order.provider_order_id,
                "razorpay_payment_id": payment_id, "razorpay_signature": signature})
        except Exception as exc:
            from razorpay.errors import SignatureVerificationError
            if isinstance(exc, SignatureVerificationError):
                raise HTTPException(400, "Invalid payment signature.") from exc
            raise

    def verify_webhook(self, body, signature):
        secret = os.getenv("RAZORPAY_WEBHOOK_SECRET", "")
        if not secret:
            raise HTTPException(503, "Razorpay webhook secret is not configured.")
        from razorpay.errors import SignatureVerificationError
        try:
            self.client.utility.verify_webhook_signature(body, signature, secret)
        except SignatureVerificationError as exc:
            raise HTTPException(400, "Invalid webhook signature.") from exc

    def fetch(self, payment_id):
        return self.client.payment.fetch(payment_id)

    def payments(self, order):
        return self.client.order.payments(order.provider_order_id).get("items", [])


class SandboxAdapter:
    name = "sandbox"
    key = None

    def __init__(self):
        if get_settings().app_env.lower() != "development":
            raise HTTPException(503, "Sandbox checkout is restricted to development.")

    def create(self, order):
        return "sandbox_" + order.id

    def find_order(self, order):
        return {"id": "sandbox_" + order.id, "receipt": order.id,
                "amount": int(order.amount * 100), "currency": "INR", "status": "created"}

    def verify(self, order, payment_id, signature):
        if signature != "development-only" or payment_id != "sandbox_" + order.id:
            raise HTTPException(400, "Invalid sandbox confirmation.")
        return True

    def fetch(self, payment_id):
        return None  # Synthesised only from a verified development confirmation.

    def payments(self, order):
        return []


@router.get("/mode")
def checkout_mode(user: OperationsUser):
    if user.role not in {"student", "staff", "manager", "owner"}:
        raise HTTPException(403, "Checkout is not available for this role.")
    try:
        return {"mode": get_adapter().name}
    except HTTPException as exc:
        if exc.status_code != 503:
            raise
        return {"mode": "manual"}


def get_adapter(name=None):
    selected = name or os.getenv("CHECKOUT_PROVIDER", "manual")
    if selected == "sandbox":
        return SandboxAdapter()
    if selected == "razorpay":
        return RazorpayAdapter()
    raise HTTPException(503, "Checkout provider is unavailable.")


def visible_invoice(db, invoice_id, user, lock=False):
    query = select(Invoice).where(Invoice.id == invoice_id)
    if lock:
        query = query.with_for_update()
    invoice = db.scalar(query)
    if not invoice or (user.role == "student" and invoice.student_id != user.id):
        raise HTTPException(404, "Invoice not found.")
    if user.role not in {"student", "staff", "manager", "owner"}:
        raise HTTPException(403, "Checkout is not available for this role.")
    return invoice


def view(order, adapter=None):
    return {"id": order.id, "invoice_id": order.invoice_id, "amount": str(order.amount),
            "status": order.status, "provider": order.provider, "provider_order_id": order.provider_order_id,
            "payment_id": order.payment_id, "key_id": getattr(adapter, "key", None)}


def recover_creation(db, order, adapter):
    # An absent result is not proof that an in-flight creation failed.
    found = adapter.find_order(order)
    if found is None:
        return order
    if (found.get("receipt") != order.id or found.get("amount") != int(order.amount * 100)
            or found.get("currency") != "INR" or not isinstance(found.get("id"), str)
            or not found["id"] or found.get("status") not in {"created", "attempted", "paid"}):
        raise HTTPException(409, "Provider order does not match the checkout request.")
    locked = db.scalar(select(CheckoutOrder).where(CheckoutOrder.id == order.id)
                       .with_for_update().execution_options(populate_existing=True))
    if locked.status == "creating":
        locked.provider_order_id = found["id"]
        locked.status = "pending"
        db.commit()
    elif locked.provider_order_id != found["id"]:
        raise HTTPException(409, "Provider order conflicts with the checkout request.")
    return locked


@router.post("/orders", status_code=201)
def create_order(payload: CreateOrder, db: DatabaseSession, user: OperationsUser):
    invoice = visible_invoice(db, payload.invoice_id, user, lock=True)
    order_id = str(payload.idempotency_key)
    existing = db.get(CheckoutOrder, order_id)
    if existing:
        if existing.invoice_id != invoice.id or existing.amount != payload.amount or existing.actor_id != user.id:
            raise HTTPException(409, "Order key already used.")
        adapter = get_adapter(existing.provider)
        if existing.status == "creating":
            try:
                existing = recover_creation(db, existing, adapter)
            except HTTPException:
                raise
            except Exception as exc:
                db.rollback()
                raise HTTPException(503, "Order creation is being checked; retry later.") from exc
        return view(existing, adapter)
    if invoice.status in {"refunded", "partially_refunded"} or payload.amount > _invoice_balance(db, invoice):
        raise HTTPException(409, "Amount exceeds the payable invoice balance.")
    if db.scalar(select(CheckoutOrder.id).where(CheckoutOrder.invoice_id == invoice.id,
                   CheckoutOrder.status.in_(["creating", "pending"]))):
        raise HTTPException(409, "An order is already pending for this invoice.")
    adapter = get_adapter()
    order = CheckoutOrder(id=order_id, invoice_id=invoice.id, actor_id=user.id,
                          amount=payload.amount, provider=adapter.name, status="creating")
    db.add(order)
    db.commit()  # Preserve uncertain creation before making an external call.
    try:
        order.provider_order_id = adapter.create(order)
        order.status = "pending"
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(503, "Order creation is uncertain; contact staff for reconciliation.") from exc
    return view(order, adapter)


def settle(db, order, payment):
    if payment.get("status") != "captured":
        return
    order = db.scalar(select(CheckoutOrder).where(CheckoutOrder.id == order.id).with_for_update())
    if (payment.get("order_id") != order.provider_order_id or payment.get("currency") != "INR"
            or payment.get("amount") != int(order.amount * 100) or payment.get("method") not in {"upi", "card"}
            or not isinstance(payment.get("id"), str) or not payment["id"]):
        raise HTTPException(409, "Provider payment does not match the order.")
    pid = payment["id"]
    if order.status == "paid":
        if order.provider_payment_id != pid:
            raise HTTPException(409, "Order already paid with another payment.")
        return
    other = db.scalar(select(CheckoutOrder).where(CheckoutOrder.provider_payment_id == pid,
                                                   CheckoutOrder.id != order.id))
    if other:
        raise HTTPException(409, "Payment already belongs to another order.")
    result = _record_payment(order.invoice_id, PaymentCreate(amount=order.amount, method=payment["method"],
        idempotency_key="checkout:" + order.id, reference=pid), db,
        SimpleNamespace(id=order.actor_id, role="staff"), commit=False)
    order.provider_payment_id, order.payment_id, order.status = pid, result.id, "paid"
    db.commit()


@router.post("/webhooks/razorpay")
async def razorpay_webhook(request: Request, db: DatabaseSession):
    signature = request.headers.get("X-Razorpay-Signature")
    if not signature:
        raise HTTPException(400, "Missing webhook signature.")
    body = await request.body()
    adapter = get_adapter("razorpay")
    try:
        decoded = body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise HTTPException(400, "Invalid webhook payload.") from exc
    adapter.verify_webhook(decoded, signature)
    try:
        event = json.loads(body)
        if event.get("event") != "payment.captured":
            return {"status": "ignored"}
        payment = event["payload"]["payment"]["entity"]
        if not isinstance(payment, dict) or not isinstance(payment.get("order_id"), str):
            raise ValueError("Invalid payment")
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise HTTPException(400, "Invalid webhook payload.") from exc
    order = db.scalar(select(CheckoutOrder).where(
        CheckoutOrder.provider == "razorpay", CheckoutOrder.provider_order_id == payment["order_id"]))
    if not order:
        raise HTTPException(404, "Checkout order not found.")
    if payment.get("status") != "captured":
        raise HTTPException(400, "Webhook payment is not captured.")
    settle(db, order, payment)
    return {"status": "paid"}


@router.post("/orders/{order_id}/confirm")
def confirm(order_id: str, payload: ConfirmOrder, db: DatabaseSession, user: OperationsUser):
    order = db.get(CheckoutOrder, order_id)
    if not order:
        raise HTTPException(404, "Order not found.")
    visible_invoice(db, order.invoice_id, user)
    adapter = get_adapter(order.provider)
    if order.status == "paid":
        if order.provider_payment_id != payload.payment_id:
            raise HTTPException(409, "Order already paid with another payment.")
        return view(order, adapter)
    if not order.provider_order_id:
        raise HTTPException(409, "Order creation needs reconciliation.")
    try:
        if not adapter.verify(order, payload.payment_id, payload.signature):
            raise HTTPException(400, "Invalid payment signature.")
        payment = adapter.fetch(payload.payment_id)
        if order.provider == "sandbox":
            payment = {"id": payload.payment_id, "order_id": order.provider_order_id,
                       "amount": int(order.amount * 100), "currency": "INR", "status": "captured", "method": "upi"}
        settle(db, order, payment)
    except HTTPException:
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(503, "Provider unavailable; order remains pending.") from exc
    return view(db.get(CheckoutOrder, order_id), adapter)


def reconcile_due(db):
    """Reconcile pending orders; return counts and leave failures pending for retry."""
    ids = list(db.scalars(select(CheckoutOrder.id).where(CheckoutOrder.status.in_(["creating", "pending"]))))
    counts = {"checked": 0, "paid": 0, "errors": 0}
    for order_id in ids:
        try:
            order = db.get(CheckoutOrder, order_id)
            adapter = get_adapter(order.provider)
            counts["checked"] += 1
            if order.status == "creating":
                order = recover_creation(db, order, adapter)
                if order.status == "creating":
                    continue
            for payment in adapter.payments(order):
                if payment.get("status") == "captured":
                    settle(db, order, payment)
                    counts["paid"] += 1
                    break
        except Exception:
            db.rollback()
            counts["errors"] += 1
    return counts


@router.post("/reconcile")
def reconcile(db: DatabaseSession, user: OperationsUser):
    if user.role not in {"staff", "manager", "owner"}:
        raise HTTPException(403, "Staff access required.")
    return reconcile_due(db)
