"""Expose role-scoped invoices, cash/UPI receipts and lesson-credit operations."""
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import case, func, select

from app.api.dependencies import OperationsUser, DatabaseSession
from app.modules.billing.models import CreditAccount, CreditLedger, CreditLot, Invoice, Payment
from app.modules.billing.schemas import CreditAdjustment, InvoiceCreate, InvoiceRead, PaymentCreate, PaymentRead, RefundCreate
from app.modules.billing.service import (
    apply_credit_adjustment,
    ensure_credit_account,
    issue_invoice_credits,
    new_reference,
    reverse_refunded_credits,
    summary,
    _is_unexpired,
)
from app.modules.identity.models import OperationsAccount as Account

router = APIRouter(prefix="/billing", tags=["billing"])
STAFF_ROLES = {"manager", "staff"}


def _staff(user) -> None:
    if user.role not in STAFF_ROLES:
        raise HTTPException(status_code=403, detail="Billing administration is limited to staff.")


def _student_scope(user, student_id: int | None) -> int | None:
    if user.role == "student":
        if student_id is not None and student_id != user.id:
            raise HTTPException(status_code=403, detail="Students can only view their own billing records.")
        return user.id
    if user.role not in STAFF_ROLES:
        raise HTTPException(status_code=403, detail="Billing records are not available for this role.")
    return student_id


def _invoice_paid(db, invoice_id: int) -> Decimal:
    """Return net collected after refunds for refund limits and settlement state."""
    paid = db.scalar(select(func.coalesce(func.sum(
        case((Payment.kind == "refund", -Payment.amount), else_=Payment.amount)
    ), 0)).where(Payment.invoice_id == invoice_id)) or Decimal("0.00")
    return Decimal(paid).quantize(Decimal("0.01"))


def _invoice_collected(db, invoice_id: int) -> Decimal:
    """Return gross received; a refund does not turn a paid invoice into a new debt."""
    paid = db.scalar(select(func.coalesce(func.sum(Payment.amount), 0)).where(
        Payment.invoice_id == invoice_id, Payment.kind == "payment"
    )) or Decimal("0.00")
    return Decimal(paid).quantize(Decimal("0.01"))


def _invoice_dict(db, invoice: Invoice) -> dict:
    values = InvoiceRead.model_validate(invoice).model_dump(mode="json")
    values["paid_amount"] = str(_invoice_collected(db, invoice.id))
    values["outstanding_amount"] = str(max(invoice.total_amount - _invoice_collected(db, invoice.id), Decimal("0.00")))
    return values


@router.get("/summary")
def get_summary(
    db: DatabaseSession,
    user: OperationsUser,
    start_at: datetime = Query(),
    end_at: datetime = Query(),
) -> dict[str, Decimal]:
    _staff(user)
    return summary(db, start_at, end_at)


@router.get("/overview")
def overview(db: DatabaseSession, user: OperationsUser, student_id: int | None = Query(default=None, gt=0)) -> dict:
    scoped_student_id = _student_scope(user, student_id)
    invoice_query = select(Invoice).order_by(Invoice.created_at.desc(), Invoice.id.desc())
    payment_query = select(Payment).order_by(Payment.paid_at.desc(), Payment.id.desc())
    ledger_query = select(CreditLedger).order_by(CreditLedger.created_at.desc(), CreditLedger.id.desc())
    account_query = select(CreditAccount)
    if scoped_student_id is not None:
        invoice_query = invoice_query.where(Invoice.student_id == scoped_student_id)
        payment_query = payment_query.where(Payment.student_id == scoped_student_id)
        ledger_query = ledger_query.where(CreditLedger.student_id == scoped_student_id)
        account_query = account_query.where(CreditAccount.student_id == scoped_student_id)
    invoices = db.scalars(invoice_query.limit(100)).all()
    payments = db.scalars(payment_query.limit(100)).all()
    ledger = db.scalars(ledger_query.limit(100)).all()
    accounts = db.scalars(account_query).all()
    balances = []
    now = datetime.now(timezone.utc)
    for account in accounts:
        lots = db.scalars(select(CreditLot).where(CreditLot.account_id == account.id)).all()
        balances.append({
            "student_id": account.student_id,
            "category": account.category,
            "available": sum(lot.available_credits for lot in lots if _is_unexpired(lot.expires_at, now)),
            "reserved": sum(lot.reserved_credits for lot in lots),
            "used": sum(lot.used_credits for lot in lots),
        })
    return {
        "invoices": [_invoice_dict(db, invoice) for invoice in invoices],
        "payments": [PaymentRead.model_validate(payment).model_dump(mode="json") for payment in payments],
        "balances": balances,
        "credit_history": [
            {"id": entry.id, "student_id": entry.student_id, "category": entry.category,
             "event_type": entry.event_type, "available_delta": entry.available_delta,
             "reserved_delta": entry.reserved_delta, "used_delta": entry.used_delta,
             "amount_delta": str(entry.amount_delta), "note": entry.note, "created_at": entry.created_at}
            for entry in ledger
        ],
    }


@router.post("/invoices", response_model=InvoiceRead, status_code=201)
def create_invoice(payload: InvoiceCreate, db: DatabaseSession, user: OperationsUser) -> dict:
    _staff(user)
    from app.modules.courses.models import Course

    course = db.get(Course, payload.course_id)
    if course is None or not course.active:
        raise HTTPException(status_code=404, detail="Course not found.")
    student = db.get(Account, payload.student_id)
    if student is None or student.role != "student":
        raise HTTPException(status_code=404, detail="Student account not found.")
    category = payload.category if course.category == "combined" else course.category
    if category not in {"two_wheeler", "four_wheeler"} or course.lesson_count <= 0 or Decimal(course.price) <= 0:
        raise HTTPException(status_code=422, detail="Course must have a valid category, positive price and at least one lesson.")
    if payload.credit_expires_at is not None and payload.credit_expires_at <= datetime.now(timezone.utc):
        raise HTTPException(status_code=422, detail="Credit expiry must be in the future.")
    lesson_price = (Decimal(course.price) / max(course.lesson_count, 1)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    subtotal = (Decimal(course.price) + lesson_price * payload.additional_lessons).quantize(Decimal("0.01"))
    if payload.discount_amount > subtotal:
        raise HTTPException(status_code=422, detail="Discount cannot exceed the invoice subtotal.")
    total = subtotal - payload.discount_amount
    if total <= 0:
        raise HTTPException(status_code=422, detail="Invoice total must be greater than zero.")
    invoice = Invoice(
        invoice_number=new_reference("INV"),
        student_id=payload.student_id,
        course_id=course.id,
        course_name=course.name,
        category=category,
        subtotal=subtotal,
        discount_amount=payload.discount_amount,
        total_amount=total,
        total_lessons=course.lesson_count + payload.additional_lessons,
        due_at=payload.due_at,
        credit_expires_at=payload.credit_expires_at,
        notes=payload.notes,
        status="unpaid",
        created_by_id=user.id,
    )
    db.add(invoice)
    ensure_credit_account(db, payload.student_id, category)
    db.flush()
    db.commit()
    return invoice


@router.get("/invoices")
def list_invoices(db: DatabaseSession, user: OperationsUser, student_id: int | None = Query(default=None, gt=0)) -> list[dict]:
    scoped_student_id = _student_scope(user, student_id)
    query = select(Invoice).order_by(Invoice.created_at.desc(), Invoice.id.desc()).limit(100)
    if scoped_student_id is not None:
        query = query.where(Invoice.student_id == scoped_student_id)
    return [_invoice_dict(db, invoice) for invoice in db.scalars(query).all()]


@router.post("/invoices/{invoice_id}/payments", response_model=PaymentRead, status_code=201)
def record_payment(invoice_id: int, payload: PaymentCreate, db: DatabaseSession, user: OperationsUser) -> Payment:
    _staff(user)
    existing = db.scalar(select(Payment).where(Payment.idempotency_key == payload.idempotency_key))
    if existing is not None:
        if (existing.invoice_id != invoice_id or existing.kind != "payment"
                or existing.amount != payload.amount or existing.method != payload.method
                or existing.reference != payload.reference):
            raise HTTPException(status_code=409, detail="Idempotency key was already used for another transaction.")
        return existing
    invoice = db.scalar(select(Invoice).where(Invoice.id == invoice_id).with_for_update())
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found.")
    existing = db.scalar(select(Payment).where(Payment.idempotency_key == payload.idempotency_key))
    if existing is not None:
        if (existing.invoice_id != invoice_id or existing.kind != "payment"
                or existing.amount != payload.amount or existing.method != payload.method
                or existing.reference != payload.reference):
            raise HTTPException(status_code=409, detail="Idempotency key was already used for another transaction.")
        return existing
    if payload.amount > invoice.total_amount - _invoice_collected(db, invoice.id):
        raise HTTPException(status_code=409, detail="Payment exceeds the invoice balance.")
    payment = Payment(
        receipt_number=new_reference("RCT"), invoice_id=invoice.id, student_id=invoice.student_id,
        amount=payload.amount.quantize(Decimal("0.01")), kind="payment", method=payload.method,
        idempotency_key=payload.idempotency_key, reference=payload.reference, recorded_by_id=user.id,
    )
    db.add(payment)
    db.flush()
    gross_paid = _invoice_collected(db, invoice.id)
    invoice.status = "paid" if gross_paid >= invoice.total_amount else "partially_paid"
    issue_invoice_credits(db, invoice)
    db.flush()
    db.commit()
    return payment


@router.post("/invoices/{invoice_id}/refunds", response_model=PaymentRead, status_code=201)
def refund_payment(invoice_id: int, payload: RefundCreate, db: DatabaseSession, user: OperationsUser) -> Payment:
    if user.role != "manager":
        raise HTTPException(status_code=403, detail="Only managers can record refunds.")
    existing = db.scalar(select(Payment).where(Payment.idempotency_key == payload.idempotency_key))
    if existing is not None:
        if (existing.invoice_id != invoice_id or existing.kind != "refund"
                or existing.amount != payload.amount or existing.method != payload.method
                or existing.reference != payload.reference):
            raise HTTPException(status_code=409, detail="Idempotency key was already used for another transaction.")
        return existing
    invoice = db.scalar(select(Invoice).where(Invoice.id == invoice_id).with_for_update())
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found.")
    existing = db.scalar(select(Payment).where(Payment.idempotency_key == payload.idempotency_key))
    if existing is not None:
        if (existing.invoice_id != invoice_id or existing.kind != "refund"
                or existing.amount != payload.amount or existing.method != payload.method
                or existing.reference != payload.reference):
            raise HTTPException(status_code=409, detail="Idempotency key was already used for another transaction.")
        return existing
    if payload.amount > _invoice_paid(db, invoice.id):
        raise HTTPException(status_code=409, detail="Refund exceeds the amount paid.")
    reverse_refunded_credits(db, invoice, payload.amount, user.id)
    refund = Payment(
        receipt_number=new_reference("REF"), invoice_id=invoice.id, student_id=invoice.student_id,
        amount=payload.amount.quantize(Decimal("0.01")), kind="refund", method=payload.method,
        idempotency_key=payload.idempotency_key, reference=payload.reference, recorded_by_id=user.id,
    )
    db.add(refund)
    db.flush()
    invoice.status = "refunded" if _invoice_paid(db, invoice.id) == 0 else "partially_refunded"
    db.flush()
    db.commit()
    return refund


@router.get("/payments")
def list_payments(db: DatabaseSession, user: OperationsUser, student_id: int | None = Query(default=None, gt=0)) -> list[dict]:
    scoped_student_id = _student_scope(user, student_id)
    query = select(Payment).order_by(Payment.paid_at.desc(), Payment.id.desc()).limit(100)
    if scoped_student_id is not None:
        query = query.where(Payment.student_id == scoped_student_id)
    return [PaymentRead.model_validate(item).model_dump(mode="json") for item in db.scalars(query).all()]


@router.get("/payments/{payment_id}/receipt")
def get_receipt(payment_id: int, db: DatabaseSession, user: OperationsUser) -> dict:
    scoped_student_id = _student_scope(user, None)
    payment = db.get(Payment, payment_id)
    if payment is None or (scoped_student_id is not None and payment.student_id != scoped_student_id):
        raise HTTPException(status_code=404, detail="Receipt not found.")
    invoice = db.get(Invoice, payment.invoice_id)
    return {
        "receipt_number": payment.receipt_number,
        "invoice_number": invoice.invoice_number,
        "student_id": payment.student_id,
        "amount": str(payment.amount),
        "kind": payment.kind,
        "method": payment.method,
        "reference": payment.reference,
        "paid_at": payment.paid_at,
        "recorded_by_id": payment.recorded_by_id,
    }


@router.post("/credits/adjustments", status_code=201)
def adjust_credits(payload: CreditAdjustment, db: DatabaseSession, user: OperationsUser) -> dict:
    if user.role != "manager":
        raise HTTPException(status_code=403, detail="Only managers can adjust lesson credits.")
    student = db.get(Account, payload.student_id)
    if student is None or student.role != "student":
        raise HTTPException(status_code=404, detail="Student account not found.")
    entry = apply_credit_adjustment(
        db, student_id=payload.student_id, category=payload.category,
        credits=payload.credits, idempotency_key=payload.idempotency_key,
        reason=payload.reason, actor_id=user.id, expires_at=payload.expires_at,
    )
    db.commit()
    return {"id": entry.id, "student_id": entry.student_id, "category": entry.category,
            "available_delta": entry.available_delta, "event_type": entry.event_type,
            "idempotency_key": entry.idempotency_key}
