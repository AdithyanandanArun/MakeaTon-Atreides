"""Expose role-scoped invoices, cash/UPI receipts and lesson-credit operations."""
from collections import defaultdict
from datetime import datetime, timezone
from dataclasses import dataclass
from decimal import Decimal, ROUND_FLOOR, ROUND_HALF_UP
from io import BytesIO
from html import escape

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError

from app.api.dependencies import OperationsUser, DatabaseSession
from app.modules.billing.models import (
    BillingSettings, CheckoutOrder, CreditAccount, CreditLedger, CreditLot, Invoice, InvoiceAdjustment,
    InvoiceLine, Payment, PaymentAllocation,
)
from app.modules.billing.schemas import (
    BillingSettingsWrite, CreditAdjustment, InvoiceAdjustmentCreate, InvoiceCreate,
    InvoiceLineRead, InvoiceRead, PaymentCreate, PaymentRead, RefundCreate,
)
from app.modules.billing.service import (
    adjusted_total,
    spendable_lot,
    apply_credit_adjustment,
    ensure_credit_account,
    extra_lesson_price,
    issue_invoice_credits,
    new_reference,
    reverse_refunded_credits,
    summary,
    _is_unexpired,
)
from app.modules.identity.models import OperationsAccount as Account

router = APIRouter(prefix="/billing", tags=["billing"])
STAFF_ROLES = {"manager", "staff", "owner"}


def _staff(user) -> None:
    if user.role not in STAFF_ROLES:
        raise HTTPException(status_code=403, detail="Billing administration is limited to staff.")


@dataclass(frozen=True)
class BillingScope:
    student_id: int | None = None
    payer_id: int | None = None


def _billing_scope(user, student_id: int | None) -> BillingScope:
    if user.role == "student":
        if student_id is not None and student_id != user.id:
            raise HTTPException(status_code=403, detail="Students can only view their own billing records.")
        return BillingScope(student_id=user.id)
    if user.role == "parent":
        if student_id is not None:
            raise HTTPException(status_code=403, detail="Parent billing scope is limited to invoices where this account is the named payer.")
        return BillingScope(payer_id=user.id)
    if user.role not in STAFF_ROLES:
        raise HTTPException(status_code=403, detail="Billing records are not available for this role.")
    return BillingScope(student_id=student_id)


def _invoice_scope_filter(scope: BillingScope):
    if scope.payer_id is not None:
        return Invoice.payer_id == scope.payer_id
    if scope.student_id is not None:
        return Invoice.student_id == scope.student_id
    return True


def _visible_invoice_ids(scope: BillingScope):
    return select(Invoice.id).where(_invoice_scope_filter(scope))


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
    return _invoice_rows(db, [invoice])[0]


def _invoice_rows(db, invoices):
    """Fetch lines and monetary totals in batches, independent of page size."""
    if not invoices:
        return []
    ids = [i.id for i in invoices]
    lines = defaultdict(list)
    for line in db.scalars(select(InvoiceLine).where(InvoiceLine.invoice_id.in_(ids)).order_by(InvoiceLine.id)):
        lines[line.invoice_id].append(InvoiceLineRead.model_validate(line).model_dump(mode="json"))
    paid = dict(db.execute(select(Payment.invoice_id, func.sum(Payment.amount)).where(
        Payment.invoice_id.in_(ids), Payment.kind == "payment").group_by(Payment.invoice_id)).all())
    adjustments = dict(db.execute(select(InvoiceAdjustment.invoice_id, func.sum(InvoiceAdjustment.amount_delta))
        .where(InvoiceAdjustment.invoice_id.in_(ids)).group_by(InvoiceAdjustment.invoice_id)).all())
    rows = []
    zero = Decimal("0.00")
    for invoice in invoices:
        row = InvoiceRead.model_validate(invoice).model_dump(mode="json")
        collected = paid.get(invoice.id, zero)
        delta = adjustments.get(invoice.id, zero)
        row.update(lines=lines[invoice.id], paid_amount=str(collected), adjustment_amount=str(delta),
                   outstanding_amount=str(max(invoice.total_amount + delta - collected, zero)))
        rows.append(row)
    return rows


def _invoice_balance(db, invoice: Invoice) -> Decimal:
    return max(adjusted_total(db, invoice) - _invoice_collected(db, invoice.id), Decimal("0.00"))


@router.get("/summary")
def get_summary(
    db: DatabaseSession,
    user: OperationsUser,
    start_at: datetime = Query(),
    end_at: datetime = Query(),
) -> dict[str, Decimal]:
    _staff(user)
    return summary(db, start_at, end_at)


@router.get("/settings")
def billing_settings(db: DatabaseSession, user: OperationsUser) -> dict:
    _staff(user)
    settings = db.get(BillingSettings, 1)
    if settings is None:
        return {
            "supplier_name": "FirstGear Driving School", "supplier_gstin": None,
            "state_code": None, "address": None, "extra_lesson_price": "450.00",
            "instalments_enabled": False, "instalment_credit_release": "proportional",
        }
    return {
        "supplier_name": settings.supplier_name, "supplier_gstin": settings.supplier_gstin,
        "state_code": settings.state_code, "address": settings.address,
        "extra_lesson_price": str(settings.extra_lesson_price),
        "instalments_enabled": settings.instalments_enabled, "instalment_credit_release": settings.instalment_credit_release,
    }


@router.put("/settings")
def update_billing_settings(payload: BillingSettingsWrite, db: DatabaseSession, user: OperationsUser) -> dict:
    if user.role != "manager":
        raise HTTPException(status_code=403, detail="Only managers can configure school GST details.")
    settings = db.get(BillingSettings, 1)
    if settings is None:
        settings = BillingSettings(id=1)
        db.add(settings)
    settings.supplier_name = payload.supplier_name.strip()
    settings.supplier_gstin = payload.supplier_gstin
    settings.state_code = payload.state_code
    settings.address = payload.address
    if payload.extra_lesson_price is not None:
        settings.extra_lesson_price = payload.extra_lesson_price
    if payload.instalments_enabled is not None:
        settings.instalments_enabled = payload.instalments_enabled
    if payload.instalment_credit_release is not None:
        settings.instalment_credit_release = payload.instalment_credit_release
    settings.updated_by_id = user.id
    db.commit()
    return billing_settings(db, user)


@router.get("/overview")
def overview(db: DatabaseSession, user: OperationsUser, student_id: int | None = Query(default=None, gt=0)) -> dict:
    scope = _billing_scope(user, student_id)
    invoice_query = select(Invoice).where(_invoice_scope_filter(scope)).order_by(Invoice.created_at.desc(), Invoice.id.desc())
    payment_query = select(Payment).where(Payment.invoice_id.in_(_visible_invoice_ids(scope))).order_by(Payment.paid_at.desc(), Payment.id.desc())
    ledger_query = select(CreditLedger).order_by(CreditLedger.created_at.desc(), CreditLedger.id.desc())
    account_query = select(CreditAccount)
    if scope.payer_id is not None:
        # Paying one invoice does not grant access to other lesson history.
        ledger_query = ledger_query.where(False)
        account_query = account_query.where(False)
    elif scope.student_id is not None:
        ledger_query = ledger_query.where(CreditLedger.student_id == scope.student_id)
        account_query = account_query.where(CreditAccount.student_id == scope.student_id)
    invoices = db.scalars(invoice_query.limit(100)).all()
    payments = db.scalars(payment_query.limit(100)).all()
    ledger = db.scalars(ledger_query.limit(100)).all()
    accounts = db.scalars(account_query).all()
    balances = []
    now = datetime.now(timezone.utc)
    grouped_lots = defaultdict(list)
    for lot, spendable in db.execute(select(CreditLot, spendable_lot()).where(
        CreditLot.account_id.in_(account_query.with_only_columns(CreditAccount.id))
    )):
        grouped_lots[lot.account_id].append((lot, spendable))
    for account in accounts:
        lots = grouped_lots[account.id]
        balances.append({
            "student_id": account.student_id,
            "category": account.category,
            "available": sum(lot.available_credits for lot, spendable in lots if spendable and _is_unexpired(lot.expires_at, now)),
            "reserved": sum(lot.reserved_credits for lot, _ in lots),
            "used": sum(lot.used_credits for lot, _ in lots),
        })
    return {
        "invoices": _invoice_rows(db, invoices),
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


@router.post("/invoices", status_code=201)
def create_invoice(payload: InvoiceCreate, db: DatabaseSession, user: OperationsUser) -> dict:
    _staff(user)
    from app.modules.courses.models import Course

    course = db.get(Course, payload.course_id)
    if course is None or (payload.enrolment_id is None and not course.active):
        raise HTTPException(status_code=404, detail="Course not found.")
    student = db.get(Account, payload.student_id)
    if student is None or student.role != "student":
        raise HTTPException(status_code=404, detail="Student account not found.")
    registration = None
    if payload.registration_id is not None:
        from app.modules.students.models import Registration

        if payload.enrolment_id is not None:
            raise HTTPException(422, "Use either a registration or a purchased enrolment for this invoice.")
        registration = db.get(Registration, payload.registration_id, with_for_update=True)
        if (registration is None or registration.student_id != payload.student_id
                or registration.status != "approved" or registration.course_id != course.id):
            raise HTTPException(409, "Select the approved course and student from this registration.")
        if db.scalar(select(Invoice.id).where(Invoice.registration_id == registration.id)) is not None:
            raise HTTPException(409, "This registration already has an invoice. Open it in Billing.")
    if payload.payer_id is not None and db.get(Account, payload.payer_id) is None:
        raise HTTPException(status_code=404, detail="Payer account not found.")
    enrolment = None
    if payload.enrolment_id is not None:
        from app.modules.courses.bridge import invoice_terms

        enrolment = invoice_terms(
            db,
            enrolment_id=payload.enrolment_id,
            student_id=payload.student_id,
            course_id=payload.course_id,
            category=payload.category,
        )
        duplicate = db.scalar(select(Invoice.id).where(
            Invoice.enrolment_id == payload.enrolment_id,
            Invoice.category == enrolment.category,
        ))
        if duplicate is not None:
            raise HTTPException(status_code=409, detail="This enrolment already has an invoice for that category.")
        category = enrolment.category
        course_name = enrolment.course_name
        course_price = enrolment.price
        lesson_count = enrolment.lesson_count
    else:
        from app.modules.courses.service import current_version, published_lesson_price

        category = registration.category if registration else (
            payload.category if course.category == "combined" else course.category
        )
        course_name = course.name
        course_price = Decimal(published_lesson_price(course, current_version(db, course.id))) if registration else Decimal(course.price)
        lesson_count = course.lesson_count
    if category not in {"two_wheeler", "four_wheeler"} or lesson_count <= 0 or course_price <= 0:
        raise HTTPException(status_code=422, detail="Course must have a valid category, positive price and at least one lesson.")
    if payload.credit_expires_at is not None and payload.credit_expires_at <= datetime.now(timezone.utc):
        raise HTTPException(status_code=422, detail="Credit expiry must be in the future.")
    lesson_price = extra_lesson_price(db)
    school_tax_treatment = payload.school_tax_treatment or (
        "taxable" if payload.school_tax_rate > 0 else "non_gst"
    )
    line_inputs = [{
        "kind": "school_fee", "description": course_name, "amount": course_price,
        "tax_treatment": school_tax_treatment,
        "tax_rate": payload.school_tax_rate,
    }]
    if payload.additional_lessons:
        if lesson_price <= 0:
            raise HTTPException(422, "The configured extra lesson price rounds to zero.")
        line_inputs.append({
            "kind": "school_fee", "description": "Additional driving lessons",
            "amount": lesson_price * payload.additional_lessons,
            "tax_treatment": school_tax_treatment,
            "tax_rate": payload.school_tax_rate,
        })
    line_inputs.extend({
        "kind": line.kind, "description": line.description.strip(), "amount": line.amount,
        "tax_treatment": line.tax_treatment,
        "tax_rate": line.tax_rate,
    } for line in payload.additional_lines)
    subtotal = sum((item["amount"] for item in line_inputs), Decimal("0.00")).quantize(Decimal("0.01"))
    if payload.discount_amount > subtotal:
        raise HTTPException(status_code=422, detail="Discount cannot exceed the invoice subtotal.")
    # Allocate any invoice-level discount across items proportionally so GST
    # is computed on the discounted taxable value and each line remains auditable.
    net_bases = []
    remainder = payload.discount_amount
    remaining_base = subtotal
    for item in line_inputs:
        # Apportion only what remains. A rounding residual must never exceed
        # the value of a small last item or create a negative taxable base.
        discount_share = (remainder * item["amount"] / remaining_base).quantize(
            Decimal("0.01"), rounding=ROUND_FLOOR
        )
        net_bases.append((item, item["amount"] - discount_share))
        remaining_base -= item["amount"]
        remainder -= discount_share
    line_taxes = [
        (base * item["tax_rate"] / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if item["tax_treatment"] == "taxable" else Decimal("0.00")
        for item, base in net_bases
    ]
    tax_amount = sum(line_taxes, Decimal("0.00")).quantize(Decimal("0.01"))
    total = subtotal - payload.discount_amount + tax_amount
    if total <= 0:
        raise HTTPException(status_code=422, detail="Invoice total must be greater than zero.")
    if max(subtotal, total) >= 10 ** 10:
        raise HTTPException(422, "Invoice exceeds the supported monetary range.")
    settings = db.get(BillingSettings, 1)
    if payload.payment_plan == "instalment":
        if user.role != "manager":
            raise HTTPException(status_code=403, detail="Only managers can approve instalment plans.")
        if not settings or not settings.instalments_enabled:
            raise HTTPException(status_code=409, detail="Instalment plans are not enabled.")
    invoice = Invoice(
        payment_plan=payload.payment_plan,
        credit_release=settings.instalment_credit_release if payload.payment_plan == "instalment" else "proportional",
        plan_approved_by_id=user.id if payload.payment_plan == "instalment" else None,
        invoice_number=new_reference("INV"),
        student_id=payload.student_id,
        course_id=course.id,
        enrolment_id=payload.enrolment_id,
        registration_id=payload.registration_id,
        course_name=course_name,
        category=category,
        subtotal=subtotal,
        discount_amount=payload.discount_amount,
        total_amount=total,
        tax_amount=tax_amount,
        total_lessons=lesson_count + payload.additional_lessons,
        due_at=payload.due_at,
        credit_expires_at=payload.credit_expires_at,
        notes=payload.notes,
        supplier_name=settings.supplier_name if settings else "FirstGear Driving School",
        supplier_gstin=settings.supplier_gstin if settings else None,
        supplier_state_code=settings.state_code if settings else None,
        supplier_address=settings.address if settings else None,
        place_of_supply_state_code=(
            payload.place_of_supply_state_code
            or (payload.payer_gstin[:2] if payload.payer_gstin else None)
            or (settings.state_code if settings else None)
        ),
        payer_name=payload.payer_name,
        payer_gstin=payload.payer_gstin,
        payer_id=payload.payer_id,
        source=payload.source.strip(),
        status="unpaid",
        created_by_id=user.id,
    )
    db.add(invoice)
    ensure_credit_account(db, payload.student_id, category)
    db.flush()
    for index, ((item, base), tax) in enumerate(zip(net_bases, line_taxes)):
        db.add(InvoiceLine(
            invoice_id=invoice.id, kind=item["kind"], description=item["description"],
            quantity=Decimal("1.00"), unit_amount=item["amount"],
            tax_treatment=item["tax_treatment"], tax_rate=item["tax_rate"],
            base_amount=base, tax_amount=tax, total_amount=base + tax,
        ))
    db.flush()
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        if payload.enrolment_id is not None and db.scalar(select(Invoice.id).where(
            Invoice.enrolment_id == payload.enrolment_id,
            Invoice.category == category,
        )) is not None:
            raise HTTPException(status_code=409, detail="This enrolment already has an invoice for that category.") from error
        raise
    return _invoice_dict(db, invoice)


@router.get("/invoices")
def list_invoices(db: DatabaseSession, user: OperationsUser, student_id: int | None = Query(default=None, gt=0)) -> list[dict]:
    scope = _billing_scope(user, student_id)
    query = select(Invoice).where(_invoice_scope_filter(scope)).order_by(Invoice.created_at.desc(), Invoice.id.desc()).limit(100)
    return _invoice_rows(db, db.scalars(query).all())


@router.get("/invoices/{invoice_id}")
def invoice_detail(invoice_id: int, db: DatabaseSession, user: OperationsUser) -> dict:
    scope = _billing_scope(user, None)
    invoice = db.get(Invoice, invoice_id)
    if invoice is None or not db.scalar(select(Invoice.id).where(Invoice.id == invoice_id, _invoice_scope_filter(scope))):
        raise HTTPException(status_code=404, detail="Invoice not found.")
    return _invoice_dict(db, invoice)


def _require_no_pending_checkout(db, invoice_id, checkout_order_id=None):
    pending = db.scalar(select(CheckoutOrder.id).where(
        CheckoutOrder.invoice_id == invoice_id,
        CheckoutOrder.status.in_(["creating", "pending"]),
    ))
    if pending is not None and pending != checkout_order_id:
        raise HTTPException(409, "An online payment is open for this invoice. Reconcile it before changing the balance.")


@router.post("/invoices/{invoice_id}/adjustments", status_code=201)
def adjust_invoice(invoice_id: int, payload: InvoiceAdjustmentCreate, db: DatabaseSession, user: OperationsUser) -> dict:
    if user.role != "manager":
        raise HTTPException(status_code=403, detail="Only managers can adjust invoices.")
    invoice = db.scalar(select(Invoice).where(Invoice.id == invoice_id).with_for_update())
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found.")
    # A concurrent retry can wait on this lock while the first request settles
    # the invoice. Read its key before validating the already-adjusted balance.
    existing = db.scalar(select(InvoiceAdjustment).where(InvoiceAdjustment.idempotency_key == payload.idempotency_key))
    if existing is not None:
        if existing.invoice_id != invoice_id or existing.amount_delta != payload.amount_delta or existing.reason != payload.reason:
            raise HTTPException(status_code=409, detail="Idempotency key was already used for another adjustment.")
        return {"id": existing.id, "invoice_id": existing.invoice_id, "amount_delta": str(existing.amount_delta)}
    _require_no_pending_checkout(db, invoice_id)
    if invoice.payment_plan == "instalment" and invoice.credits_issued_at is not None:
        raise HTTPException(status_code=409, detail="Cannot adjust an instalment invoice after credits are released.")
    current_total = adjusted_total(db, invoice)
    resulting_total = current_total + payload.amount_delta
    collected = _invoice_collected(db, invoice_id)
    if invoice.status in {"refunded", "partially_refunded"}:
        raise HTTPException(status_code=409, detail="Cannot reprice a refunded invoice.")
    if resulting_total >= 10 ** 10:
        raise HTTPException(422, "Adjusted invoice exceeds the supported monetary range.")
    if resulting_total < collected:
        raise HTTPException(status_code=409, detail="Adjustment cannot reduce the invoice below payments already collected.")
    adjustment = InvoiceAdjustment(
        invoice_id=invoice_id, amount_delta=payload.amount_delta.quantize(Decimal("0.01")), reason=payload.reason.strip(),
        idempotency_key=payload.idempotency_key, created_by_id=user.id,
    )
    db.add(adjustment)
    try:
        db.flush()
    except IntegrityError as error:
        db.rollback()
        retry = db.scalar(select(InvoiceAdjustment).where(InvoiceAdjustment.idempotency_key == payload.idempotency_key))
        if retry is not None and retry.invoice_id == invoice_id \
                and retry.amount_delta == payload.amount_delta and retry.reason == payload.reason:
            return {"id": retry.id, "invoice_id": retry.invoice_id, "amount_delta": str(retry.amount_delta)}
        raise HTTPException(status_code=409, detail="Idempotency key was already used for another invoice adjustment.") from error
    # Serialize an adjustment reopening a settled invoice with credit spending.
    ensure_credit_account(db, invoice.student_id, invoice.category)
    invoice.status = "paid" if resulting_total == collected else "partially_paid" if collected else "unpaid"
    issue_invoice_credits(db, invoice)
    db.commit()
    return {"id": adjustment.id, "invoice_id": invoice_id, "amount_delta": str(adjustment.amount_delta)}


@router.post("/invoices/{invoice_id}/payments", response_model=PaymentRead, status_code=201)
def record_payment(invoice_id: int, payload: PaymentCreate, db: DatabaseSession, user: OperationsUser) -> Payment:
    return _record_payment(invoice_id, payload, db, user, commit=True)


def _record_payment(invoice_id, payload, db, user, *, commit, checkout_order_id=None):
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
    _require_no_pending_checkout(db, invoice_id, checkout_order_id)
    if invoice.status in {"refunded", "partially_refunded"}:
        raise HTTPException(status_code=409, detail="Cannot collect further payments on a refunded invoice.")
    if payload.amount > _invoice_balance(db, invoice):
        raise HTTPException(status_code=409, detail="Payment exceeds the invoice balance.")
    payment = Payment(
        receipt_number=new_reference("RCT"), invoice_id=invoice.id, student_id=invoice.student_id,
        amount=payload.amount.quantize(Decimal("0.01")), kind="payment", method=payload.method,
        idempotency_key=payload.idempotency_key, reference=payload.reference, recorded_by_id=user.id,
    )
    db.add(payment)
    try:
        db.flush()
    except IntegrityError as error:
        db.rollback()
        retry = db.scalar(select(Payment).where(Payment.idempotency_key == payload.idempotency_key))
        if retry is not None and retry.invoice_id == invoice_id and retry.kind == "payment" \
                and retry.amount == payload.amount and retry.method == payload.method and retry.reference == payload.reference:
            return retry
        raise HTTPException(status_code=409, detail="Idempotency key was already used for another payment.") from error
    db.add(PaymentAllocation(payment_id=payment.id, invoice_id=invoice.id, amount=payment.amount))
    invoice.status = "paid" if _invoice_balance(db, invoice) == 0 else "partially_paid"
    issue_invoice_credits(db, invoice)
    db.flush()
    if commit:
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
    _require_no_pending_checkout(db, invoice_id)
    if payload.amount > _invoice_paid(db, invoice.id):
        raise HTTPException(status_code=409, detail="Refund exceeds the amount paid.")
    reverse_refunded_credits(db, invoice, payload.amount, user.id)
    refund = Payment(
        receipt_number=new_reference("REF"), invoice_id=invoice.id, student_id=invoice.student_id,
        amount=payload.amount.quantize(Decimal("0.01")), kind="refund", method=payload.method,
        idempotency_key=payload.idempotency_key, reference=payload.reference, recorded_by_id=user.id,
    )
    db.add(refund)
    try:
        db.flush()
    except IntegrityError as error:
        db.rollback()
        retry = db.scalar(select(Payment).where(Payment.idempotency_key == payload.idempotency_key))
        if retry is not None and retry.invoice_id == invoice_id and retry.kind == "refund" \
                and retry.amount == payload.amount and retry.method == payload.method and retry.reference == payload.reference:
            return retry
        raise HTTPException(status_code=409, detail="Idempotency key was already used for another refund.") from error
    db.add(PaymentAllocation(payment_id=refund.id, invoice_id=invoice.id, amount=refund.amount))
    invoice.status = "refunded" if _invoice_paid(db, invoice.id) == 0 else "partially_refunded"
    db.flush()
    db.commit()
    return refund


@router.get("/payments")
def list_payments(db: DatabaseSession, user: OperationsUser, student_id: int | None = Query(default=None, gt=0)) -> list[dict]:
    scope = _billing_scope(user, student_id)
    query = select(Payment).where(Payment.invoice_id.in_(_visible_invoice_ids(scope))).order_by(Payment.paid_at.desc(), Payment.id.desc()).limit(100)
    return [PaymentRead.model_validate(item).model_dump(mode="json") for item in db.scalars(query).all()]


@router.get("/payments/{payment_id}/receipt")
def get_receipt(payment_id: int, db: DatabaseSession, user: OperationsUser) -> dict:
    scope = _billing_scope(user, None)
    payment = db.get(Payment, payment_id)
    if payment is None or not db.scalar(select(Invoice.id).where(Invoice.id == payment.invoice_id, _invoice_scope_filter(scope))):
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
        "invoice_lines": _invoice_dict(db, invoice)["lines"],
    }


def _pdf_response(filename: str, elements: list) -> Response:
    output = BytesIO()
    document = SimpleDocTemplate(output, pagesize=landscape(A4), leftMargin=32, rightMargin=32, title=filename)
    document.build(elements)
    return Response(
        content=output.getvalue(), media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/invoices/{invoice_id}/document.pdf")
def download_invoice(invoice_id: int, db: DatabaseSession, user: OperationsUser) -> Response:
    scope = _billing_scope(user, None)
    invoice = db.get(Invoice, invoice_id)
    if invoice is None or not db.scalar(select(Invoice.id).where(Invoice.id == invoice_id, _invoice_scope_filter(scope))):
        raise HTTPException(status_code=404, detail="Invoice not found.")
    return invoice_pdf(db, invoice)


def invoice_pdf(db, invoice: Invoice) -> Response:
    lines = db.scalars(select(InvoiceLine).where(InvoiceLine.invoice_id == invoice.id).order_by(InvoiceLine.id)).all()
    styles = getSampleStyleSheet()
    elements = [
        Paragraph("GST Invoice / Tax Invoice (INR)", styles["Title"]),
        Paragraph(f"Invoice: {invoice.invoice_number} &nbsp;&nbsp; Issued: {invoice.created_at:%Y-%m-%d}", styles["Normal"]),
        Paragraph(f"Supplier: {escape(invoice.supplier_name or '—')} &nbsp;&nbsp; GSTIN: {escape(invoice.supplier_gstin or '—')}", styles["Normal"]),
        Paragraph(f"Address: {escape(invoice.supplier_address or '—')}", styles["Normal"]),
        Paragraph(f"Place of supply: {invoice.place_of_supply_state_code or 'Not configured'} &nbsp;&nbsp; Payer: {escape(invoice.payer_name or '—')} (account {invoice.payer_id or '—'})", styles["Normal"]),
        Spacer(1, 12),
    ]
    same_state = bool(
        invoice.supplier_state_code
        and invoice.place_of_supply_state_code
        and invoice.supplier_state_code == invoice.place_of_supply_state_code
    )
    split_available = bool(invoice.supplier_state_code and invoice.place_of_supply_state_code)
    rows = [["Item", "Type", "Tax treatment", "Taxable value", "GST", "CGST", "SGST", "IGST", "Total"]]
    for line in lines:
        cgst = (line.tax_amount / 2).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if same_state else Decimal("0.00")
        sgst = line.tax_amount - cgst if same_state else Decimal("0.00")
        igst = line.tax_amount if split_available and not same_state else Decimal("0.00")
        rows.append([
            Paragraph(escape(line.description), styles["BodyText"]), line.kind.replace("_", " "),
            f"{line.tax_treatment} ({line.tax_rate}%)", f"{line.base_amount:.2f}",
            f"{line.tax_amount:.2f}", f"{cgst:.2f}" if split_available else "—",
            f"{sgst:.2f}" if split_available else "—", f"{igst:.2f}" if split_available else "—",
            f"{line.total_amount:.2f}",
        ])
    rows.extend([
        ["", "", "Subtotal", "", "", "", "", "", f"{invoice.subtotal:.2f}"],
        ["", "", "Discount", "", "", "", "", "", f"-{invoice.discount_amount:.2f}"],
        ["", "", "Total GST", "", f"{invoice.tax_amount:.2f}", "", "", "", ""],
        ["", "", "Invoice total", "", "", "", "", "", f"{invoice.total_amount:.2f}"],
    ])
    table = Table(rows, colWidths=[135, 85, 104, 75, 65, 65, 65, 65, 92], repeatRows=1, hAlign="LEFT")
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#94a3b8")),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8), ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    elements.append(table)
    if split_available:
        tax_label = "CGST + SGST" if same_state else "IGST"
        elements.append(Paragraph(f"GST presentation: {tax_label}; component split is shown per line.", styles["Normal"]))
    else:
        elements.append(Paragraph("GST component split not shown: supplier/place-of-supply state is incomplete.", styles["Normal"]))
    return _pdf_response(f"{invoice.invoice_number}.pdf", elements)


@router.get("/payments/{payment_id}/receipt.pdf")
def download_receipt(payment_id: int, db: DatabaseSession, user: OperationsUser) -> Response:
    scope = _billing_scope(user, None)
    payment = db.get(Payment, payment_id)
    if payment is None or not db.scalar(select(Invoice.id).where(Invoice.id == payment.invoice_id, _invoice_scope_filter(scope))):
        raise HTTPException(status_code=404, detail="Receipt not found.")
    invoice = db.get(Invoice, payment.invoice_id)
    styles = getSampleStyleSheet()
    elements = [
        Paragraph("Payment Receipt" if payment.kind == "payment" else "Refund Receipt", styles["Title"]),
        Paragraph(f"Receipt: {payment.receipt_number}", styles["Normal"]),
        Paragraph(f"Invoice: {invoice.invoice_number} &nbsp;&nbsp; Student ID: {payment.student_id}", styles["Normal"]),
        Paragraph(f"Amount: INR {payment.amount:.2f} &nbsp;&nbsp; Method: {payment.method.upper()}", styles["Normal"]),
        Paragraph(f"Recorded: {payment.paid_at:%Y-%m-%d %H:%M %Z} &nbsp;&nbsp; Reference: {escape(payment.reference or '—')}", styles["Normal"]),
    ]
    lines = _invoice_dict(db, invoice)["lines"]
    elements.append(Paragraph("Invoice line breakdown (not an allocation of this payment)", styles["Normal"]))
    rows = [["Description", "Type", "Tax treatment", "Base", "GST", "Total"]]
    for line in lines:
        rows.append([escape(line["description"]), line["kind"].replace("_", " "), line["tax_treatment"], str(line["base_amount"]), str(line["tax_amount"]), str(line["total_amount"])])
    elements.append(Table(rows, repeatRows=1))
    return _pdf_response(f"{payment.receipt_number}.pdf", elements)


@router.get("/reconciliation")
def billing_reconciliation(
    db: DatabaseSession,
    user: OperationsUser,
    start_at: datetime = Query(),
    end_at: datetime = Query(),
) -> dict:
    _staff(user)
    if start_at.utcoffset() is None or end_at.utcoffset() is None or start_at >= end_at:
        raise HTTPException(status_code=422, detail="Use an increasing date range with timezone offsets.")
    period_invoices = db.scalars(select(Invoice).where(
        Invoice.created_at >= start_at, Invoice.created_at < end_at
    ).order_by(Invoice.id)).all()
    invoice_ids = [invoice.id for invoice in period_invoices]
    invoice_total = sum((invoice.total_amount for invoice in period_invoices), Decimal("0.00"))
    tax_total = sum((invoice.tax_amount for invoice in period_invoices), Decimal("0.00"))
    adjustment_total = Decimal("0.00")
    collected_total = Decimal("0.00")
    refunds_total = Decimal("0.00")
    invoice_collected_total = Decimal("0.00")
    if invoice_ids:
        adjustment_total = db.scalar(select(func.coalesce(func.sum(InvoiceAdjustment.amount_delta), 0)).where(
            InvoiceAdjustment.invoice_id.in_(invoice_ids)
        )) or Decimal("0.00")
        invoice_collected_total = db.scalar(select(func.coalesce(func.sum(Payment.amount), 0)).where(
            Payment.invoice_id.in_(invoice_ids), Payment.kind == "payment"
        )) or Decimal("0.00")
    period_payments = db.scalars(select(Payment).where(
        Payment.paid_at >= start_at, Payment.paid_at < end_at
    )).all()
    collected_total = sum((payment.amount for payment in period_payments if payment.kind == "payment"), Decimal("0.00"))
    refunds_total = sum((payment.amount for payment in period_payments if payment.kind == "refund"), Decimal("0.00"))
    allocation_mismatches = []
    allocations = dict(db.execute(
        select(PaymentAllocation.payment_id, func.sum(PaymentAllocation.amount))
        .join(Payment, Payment.id == PaymentAllocation.payment_id)
        .where(Payment.paid_at >= start_at, Payment.paid_at < end_at)
        .group_by(PaymentAllocation.payment_id)
    ).all())
    for payment in period_payments:
        allocated = allocations.get(payment.id, Decimal("0.00"))
        if Decimal(allocated) != payment.amount:
            allocation_mismatches.append({
                "payment_id": payment.id, "receipt_number": payment.receipt_number,
                "transaction_amount": str(payment.amount), "allocated_amount": str(allocated),
            })
    invoice_line_mismatches = []
    if invoice_ids:
        lines_by_invoice = dict(db.execute(
            select(InvoiceLine.invoice_id, func.sum(InvoiceLine.total_amount))
            .where(InvoiceLine.invoice_id.in_(invoice_ids))
            .group_by(InvoiceLine.invoice_id)
        ).all())
        for invoice in period_invoices:
            line_total = Decimal(lines_by_invoice.get(invoice.id) or 0).quantize(Decimal("0.01"))
            if line_total != invoice.total_amount:
                invoice_line_mismatches.append({
                    "invoice_id": invoice.id, "invoice_number": invoice.invoice_number,
                    "invoice_amount": str(invoice.total_amount), "line_amount": str(line_total),
                })
    outstanding = max(Decimal(invoice_total) + Decimal(adjustment_total) - Decimal(invoice_collected_total), Decimal("0.00"))
    overpaid = max(Decimal(invoice_collected_total) - Decimal(invoice_total) - Decimal(adjustment_total), Decimal("0.00"))
    return {
        "start_at": start_at, "end_at": end_at,
        "basis": "Invoices are grouped by issue date; payment/refund totals are grouped by payment date; outstanding uses gross payments allocated to invoices issued in this period.",
        "currency": "INR",
        "invoices": {"count": len(period_invoices), "gross": str(Decimal(invoice_total).quantize(Decimal("0.01"))),
                     "tax": str(Decimal(tax_total).quantize(Decimal("0.01"))),
                     "adjustments": str(Decimal(adjustment_total).quantize(Decimal("0.01"))),
                     "outstanding": str(outstanding.quantize(Decimal("0.01"))),
                     "overpaid": str(overpaid.quantize(Decimal("0.01")))},
        "payments": {"gross": str(Decimal(collected_total).quantize(Decimal("0.01"))),
                     "refunds": str(Decimal(refunds_total).quantize(Decimal("0.01"))),
                     "net_cash": str((Decimal(collected_total) - Decimal(refunds_total)).quantize(Decimal("0.01")))},
        "allocation_mismatches": allocation_mismatches,
        "invoice_line_mismatches": invoice_line_mismatches,
        "balanced": not allocation_mismatches and not invoice_line_mismatches and overpaid == 0,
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
