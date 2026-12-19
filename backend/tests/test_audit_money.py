"""Billing and payroll boundary cases from FirstGear V2 sections 7, 20, 21 and 24."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.modules.billing.models import CreditLot
from app.modules.reports.service import payroll_accrual_summary
from app.modules.scheduling.models import Booking
from app.modules.courses.models import CourseEnrolment, CourseVersion
from test_billing_course_bridge import bridge_client  # noqa: F401
from test_finance_v2 import finance_client  # noqa: F401


def post(client, path, **data):
    response = client.post(path, json=data)
    assert response.status_code == 201, response.text
    return response.json()


def invoice(client, **extra):
    return post(client, "/billing/invoices", student_id=2, course_id=1, **extra)


def pay(client, path, amount, key="audit-cash-1"):
    return post(client, path + "/payments", amount=amount, method="cash", idempotency_key=key)


def adjust(client, path, delta):
    return post(client, path + "/adjustments", amount_delta=delta,
                reason="Approved change", idempotency_key="audit-adjustment-1")


@pytest.mark.parametrize("first,delta,second,status,credits", [
    ("50", "-50", None, "paid", 2),
    (None, "-50", "50", "paid", 2),
    (None, "50", "100", "partially_paid", 0),
    ("100", "50", None, "partially_paid", None),
    ("25", "-25", "50", "paid", 2),
])
def test_adjusted_invoice_status_and_entitlements(finance_client, first, delta, second, status, credits):
    client, db, _ = finance_client
    path = "/billing/invoices/" + str(invoice(client)["id"])
    if first:
        pay(client, path, first)
    adjust(client, path, delta)
    if second:
        pay(client, path, second, "audit-cash-2")
    detail = client.get(path).json()
    assert detail["status"] == status
    if credits is not None:
        assert sum(row.available_credits for row in db.scalars(select(CreditLot))) == credits


@pytest.mark.parametrize("amount", ["0", "-1", "0.001", "100.01"])
def test_payment_boundaries_leave_no_side_effects(finance_client, amount):
    client, db, _ = finance_client
    path = "/billing/invoices/" + str(invoice(client)["id"])
    response = client.post(path + "/payments", json={
        "amount": amount, "method": "cash", "idempotency_key": "bad-payment",
    })
    assert response.status_code in (409, 422)
    assert client.get(path).json()["outstanding_amount"] == "100.00"
    assert db.scalar(select(CreditLot)) is None


def test_last_paisa_and_conflicting_retry(finance_client):
    client, db, _ = finance_client
    path = "/billing/invoices/" + str(invoice(client)["id"])
    pay(client, path, "99.99")
    assert db.scalar(select(CreditLot)) is None
    assert client.post(path + "/payments", json={
        "amount": "0.01", "method": "cash", "idempotency_key": "audit-cash-1",
    }).status_code == 409
    payment = pay(client, path, "0.01", "last-paisa")
    assert payment == pay(client, path, "0.01", "last-paisa")
    assert [lot.available_credits for lot in db.scalars(select(CreditLot))] == [2]


def test_discount_rounding_does_not_make_negative_line(finance_client):
    client, _, _ = finance_client
    result = invoice(client, discount_amount="100.01", additional_lines=[
        {"kind": "government_fee", "description": "Fee", "amount": "0.01"},
        {"kind": "other", "description": "Copy", "amount": "0.01"},
    ])
    assert all(Decimal(line["base_amount"]) >= 0 for line in result["lines"])
    assert sum(Decimal(line["total_amount"]) for line in result["lines"]) == Decimal("0.01")


def teaching(db, client, status):
    now = datetime.now(UTC) - timedelta(hours=2)
    booking = Booking(student_id=2, instructor_id=3, vehicle_id=1, route_id=1,
                      category="four_wheeler", start_at=now, end_at=now + timedelta(hours=1),
                      status=status, kind="practical")
    db.add(booking)
    db.commit()
    result = client.post("/reports/payroll/teaching", json={
        "booking_id": booking.id, "actual_minutes": 30, "idempotency_key": "audit-teaching",
    })
    return now, result


@pytest.mark.parametrize("status", ["cancelled", "no_show", "confirmed"])
def test_unattended_lessons_are_not_payable(finance_client, status):
    client, db, _ = finance_client
    _, response = teaching(db, client, status)
    assert response.status_code == 409


@pytest.mark.parametrize("change", ["adjustment", "backdated-rate"])
def test_owner_payroll_agrees_with_frozen_run(finance_client, change):
    client, db, _ = finance_client
    taught, response = teaching(db, client, "completed")
    assert response.status_code == 201
    start = taught - timedelta(hours=1)
    end = taught + timedelta(hours=1)
    post(client, "/reports/payroll/rates", instructor_id=3, hourly_rate="600.00",
         effective_from=start.isoformat())
    run = post(client, "/reports/payroll/runs", start_at=start.isoformat(),
               end_at=end.isoformat(), idempotency_key="audit-payroll")
    path = "/reports/payroll/runs/" + str(run["id"])
    if change == "adjustment":
        post(client, path + "/adjustments", instructor_id=3, amount_delta="50.00",
             reason="Approved addition", idempotency_key="audit-payroll-adjustment")
    else:
        post(client, "/reports/payroll/rates", instructor_id=3, hourly_rate="900.00",
             effective_from=taught.isoformat())
    frozen = client.get(path).json()["totals"]["payable"]
    summary = payroll_accrual_summary(db, start, end)
    assert summary["payroll_due"] == Decimal(frozen)


def test_combined_package_invoice_total_respects_one_purchased_price(bridge_client):
    client, db, learner_id, _ = bridge_client
    enrolment = db.get(CourseEnrolment, 1)
    version = db.get(CourseVersion, 1)
    categories = ["two_wheeler", "four_wheeler"]
    version.category = "combined"
    version.vehicle_categories = categories
    enrolment.vehicle_categories = categories
    enrolment.purchased_terms = {
        **enrolment.purchased_terms, "vehicle_categories": categories,
        "category": "combined", "pricing_unit": "package",
    }
    enrolment.credits_total = {"two_wheeler:practical": 3, "four_wheeler:practical": 4}
    enrolment.credits_remaining = dict(enrolment.credits_total)
    db.commit()
    invoices = [
        post(client, "/billing/invoices", student_id=learner_id, course_id=1,
             enrolment_id=enrolment.id, category=category)
        for category in categories
    ]
    assert sum(Decimal(row["total_amount"]) for row in invoices) == enrolment.purchased_price


def test_reopened_package_blocks_spending_until_paid_once(finance_client):
    from app.modules.billing.service import has_available_lesson_credit

    client, db, _ = finance_client
    path = "/billing/invoices/" + str(invoice(client)["id"])
    pay(client, path, "100")
    adjust(client, path, "50")
    assert not has_available_lesson_credit(db, 2, "four_wheeler")
    assert client.get("/billing/overview").json()["balances"][0]["available"] == 0
    pay(client, path, "50", "adjusted-receipt")
    assert has_available_lesson_credit(db, 2, "four_wheeler")
    assert [lot.available_credits for lot in db.scalars(select(CreditLot))] == [2]


def test_refund_uses_settled_adjusted_price(finance_client):
    client, db, _ = finance_client
    path = "/billing/invoices/" + str(invoice(client)["id"])
    adjust(client, path, "-50")
    pay(client, path, "50")
    post(client, path + "/refunds", amount="50", method="cash", idempotency_key="adjusted-refund")
    assert [lot.available_credits for lot in db.scalars(select(CreditLot))] == [0]


def test_reject_invoice_larger_than_storage_precision(finance_client):
    client, _, _ = finance_client
    response = client.post("/billing/invoices", json={
        "student_id": 2, "course_id": 1, "additional_lines": [
            {"kind": "other", "description": "Fees", "amount": "9999999999.99"},
        ],
    })
    assert response.status_code == 422
