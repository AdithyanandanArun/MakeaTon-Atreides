"""Billing integration for immutable V2 course-enrolment purchases.

The course module owns purchased terms and category-specific lesson balances;
billing owns invoices and the authoritative spendable credit lots. This module
translates between the two without reading mutable catalogue pricing.
"""

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.billing.models import CreditLot, Invoice
from app.modules.courses.models import Course, CourseEnrolment, CourseVersion
from app.modules.identity.models import OperationsAccount
from app.modules.students.models import Student


@dataclass(frozen=True)
class EnrolmentInvoiceTerms:
    """The category-specific billing snapshot selected from an enrolment."""

    enrolment: CourseEnrolment
    course: Course
    category: str
    course_name: str
    price: Decimal
    lesson_count: int


def invoice_terms(
    db: Session,
    *,
    enrolment_id: int,
    student_id: int,
    course_id: int,
    category: str | None,
) -> EnrolmentInvoiceTerms:
    """Resolve and validate the exact purchased terms for a new invoice."""
    enrolment = db.scalar(
        select(CourseEnrolment)
        .where(CourseEnrolment.id == enrolment_id)
        .with_for_update()
    )
    if enrolment is None:
        raise HTTPException(status_code=404, detail="Course enrolment not found.")
    if enrolment.student_id != student_id or enrolment.course_id != course_id:
        raise HTTPException(
            status_code=409,
            detail="Invoice student and course must match the selected enrolment.",
        )
    if enrolment.status != "active":
        raise HTTPException(status_code=409, detail="Only active course enrolments can be invoiced.")

    student = db.get(Student, enrolment.student_id)
    account = db.get(OperationsAccount, enrolment.student_id)
    if student is None or account is None or account.role != "student":
        raise HTTPException(status_code=409, detail="The course enrolment has no valid learner account.")

    course = db.get(Course, enrolment.course_id)
    version = db.get(CourseVersion, enrolment.course_version_id)
    if course is None or version is None or version.course_id != enrolment.course_id:
        raise HTTPException(status_code=409, detail="The course enrolment has an invalid course version.")

    purchased_terms = enrolment.purchased_terms or {}
    categories = list(enrolment.vehicle_categories or [])
    term_categories = list(purchased_terms.get("vehicle_categories") or categories)
    eligible_categories = set(categories) & set(term_categories) & set(version.vehicle_categories or [])
    selected_category = category
    if selected_category is None:
        if len(eligible_categories) != 1:
            raise HTTPException(
                status_code=422,
                detail="Choose a vehicle category for this multi-category course enrolment.",
            )
        selected_category = next(iter(eligible_categories))
    if selected_category not in eligible_categories:
        raise HTTPException(
            status_code=422,
            detail="Invoice category is not included in this course enrolment.",
        )

    lesson_key = f"{selected_category}:practical"
    lesson_count = int((enrolment.credits_total or {}).get(lesson_key, 0))
    price = Decimal(enrolment.purchased_price).quantize(Decimal("0.01"))
    # One package price covers every selected category. Share that price by
    # practical lesson count. Round cumulative shares so the last gets exactly
    # the remaining paise, regardless of the order in which staff invoice them.
    weights = {key: int(enrolment.credits_total.get(f"{key}:practical", 0))
               for key in sorted(eligible_categories)}
    total = sum(weights.values())
    if total and len(weights) > 1:
        prior = sum(n for key, n in weights.items() if key < selected_category)
        def share(n):
            return (price * n / total).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        price = share(prior + lesson_count) - share(prior)
    course_name = str(purchased_terms.get("course_name") or "").strip()
    if price <= 0 or lesson_count <= 0 or not course_name:
        raise HTTPException(
            status_code=409,
            detail="The course enrolment is missing a valid purchased price, name, or practical lesson count.",
        )
    return EnrolmentInvoiceTerms(
        enrolment=enrolment,
        course=course,
        category=selected_category,
        course_name=course_name,
        price=price,
        lesson_count=lesson_count,
    )


def sync_enrolment_credits(db: Session, invoice: Invoice) -> None:
    """Mirror practical balance from this invoice's credit lots to its enrolment.

    Reserved lessons remain in ``credits_remaining`` until settlement consumes
    them. Non-practical buckets stay as purchased because billing lots only
    represent practical lesson credits.
    """
    if invoice.enrolment_id is None:
        return
    enrolment = db.scalar(
        select(CourseEnrolment)
        .where(CourseEnrolment.id == invoice.enrolment_id)
        .with_for_update()
    )
    if enrolment is None:
        return
    key = f"{invoice.category}:practical"
    if key not in (enrolment.credits_total or {}) and key not in (enrolment.credits_remaining or {}):
        return
    remaining = db.scalar(
        select(func.coalesce(func.sum(CreditLot.available_credits + CreditLot.reserved_credits), 0))
        .where(CreditLot.invoice_id == invoice.id)
    ) or 0
    updated = dict(enrolment.credits_remaining or {})
    updated[key] = int(remaining)
    enrolment.credits_remaining = updated
