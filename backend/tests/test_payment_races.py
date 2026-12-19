"""PostgreSQL concurrency tests for billing writes on one invoice."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event, select

from app.api.dependencies import operations_user
from app.db.session import get_db
from app.modules.billing.api import router
from app.modules.billing.models import (
    CreditLedger, CreditLot, Invoice, InvoiceAdjustment, Payment, PaymentAllocation,
)
from app.modules.courses.models import Course
from app.modules.identity.models import OperationsAccount
from test_operations_postgres import sessions  # noqa: F401


@pytest.fixture
def payment_app(sessions):
    """Use separate transactions for each request in the disposable schema."""
    with sessions.begin() as db:
        manager = OperationsAccount(name="Office", role="manager")
        learner = OperationsAccount(name="Learner", role="student")
        course = Course(name="City", category="four_wheeler", price=Decimal("100.00"),
                        duration_days=30, lesson_count=4, curriculum="City",
                        requirements="", active=True, additional=False)
        db.add_all([manager, learner, course])

    app = FastAPI()
    app.include_router(router)

    def database():
        with sessions() as db:
            yield db

    app.dependency_overrides[get_db] = database
    app.dependency_overrides[operations_user] = lambda: manager
    with TestClient(app) as client:
        invoice = client.post("/billing/invoices", json={
            "course_id": course.id, "student_id": learner.id,
        })
        assert invoice.status_code == 201, invoice.text
        yield client, "/billing/invoices/" + str(invoice.json()["id"])


def race(sessions, client, path, bodies):
    """Hold both transactions immediately before the first invoice row lock.

    Both requests contend for the same invoice before either can commit.
    """
    gate = Barrier(len(bodies))
    engine = sessions.kw["bind"]
    waiting_connections = set()

    def synchronize(connection, cursor, statement, params, context, many):
        if "FROM billing_invoices" in statement and "FOR UPDATE" in statement:
            if connection not in waiting_connections:
                waiting_connections.add(connection)
                gate.wait(timeout=10)

    event.listen(engine, "before_cursor_execute", synchronize)
    try:
        with ThreadPoolExecutor(max_workers=len(bodies)) as pool:
            results = list(pool.map(lambda body: client.post(path, json=body), bodies))
            assert len(waiting_connections) == len(bodies)
            return results
    finally:
        event.remove(engine, "before_cursor_execute", synchronize)


@pytest.mark.parametrize("case,amounts,expected", [
    ("same-retry", ["100.00", "100.00"], [201, 201]),
    ("same-key-different-body", ["100", "99"], [201, 409]),
    ("competing-settlements", ["100", "100"], [201, 409]),
    ("split-settlement", ["33.33", "66.67"], [201, 201]),
])
def test_concurrent_invoice_payments(payment_app, sessions, case, amounts, expected):
    client, path = payment_app
    payloads = [
        {"amount": amount, "method": "upi",
         "idempotency_key": case if case.startswith("same-") else f"{case}-{i}"}
        for i, amount in enumerate(amounts)
    ]
    responses = race(sessions, client, path + "/payments", payloads)
    assert sorted(r.status_code for r in responses) == expected
    for response in responses:
        if response.status_code == 409:
            detail = response.json()["detail"]
            assert "Idempotency key" in detail or "exceeds the invoice balance" in detail
    if case == "same-retry":
        assert responses[0].json() == responses[1].json()

    with sessions() as db:
        rows = db.scalars(select(Payment)).all()
        assert len(rows) == (2 if case == "split-settlement" else 1)
        allocated = db.scalars(select(PaymentAllocation)).all()
        assert len(allocated) == len(rows)
        assert {(a.payment_id, a.invoice_id, a.amount) for a in allocated} == {
            (p.id, p.invoice_id, p.amount) for p in rows
        }
        total = sum(p.amount for p in rows)
        assert total in ({Decimal("99"), Decimal("100")} if case == "same-key-different-body"
                         else {Decimal("100")})
        settled = total == Decimal("100")
        invoice = db.scalars(select(Invoice)).one()
        assert invoice.status == ("paid" if settled else "partially_paid")
        lots = db.scalars(select(CreditLot)).all()
        ledger = db.scalars(select(CreditLedger)).all()
        assert [lot.available_credits for lot in lots] == ([4] if settled else [])
        assert [(e.event_type, e.available_delta) for e in ledger] == (
            [("purchase", 4)] if settled else []
        )


def test_concurrent_adjustment_retries_settle_once(payment_app, sessions):
    client, path = payment_app
    deposit = client.post(path + "/payments", json={
        "amount": "50", "method": "cash", "idempotency_key": "initial-deposit",
    })
    assert deposit.status_code == 201
    adjustment = {"amount_delta": "-50.00", "reason": "Agreed discount",
                  "idempotency_key": "discount-approval"}
    responses = race(sessions, client, path + "/adjustments", [adjustment, adjustment])
    assert [r.status_code for r in responses] == [201, 201]
    assert responses[0].json() == responses[1].json()
    with sessions() as db:
        assert db.scalars(select(InvoiceAdjustment)).one().amount_delta == Decimal("-50")
        assert db.scalars(select(Invoice)).one().status == "paid"
        assert db.scalars(select(CreditLot)).one().available_credits == 4
        assert db.scalars(select(CreditLedger)).one().event_type == "purchase"
