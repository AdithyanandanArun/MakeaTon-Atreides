"""Reconcile the report formats to a shared ledger at school-day boundaries."""

import base64
import csv
import io
import shutil
import subprocess
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from test_reports import reports_client  # noqa: F401

from app.db.session import get_db
from app.modules.billing.models import Payment
from app.modules.identity.models import OperationsAccount
from app.modules.instructors.service import SCHOOL
from app.modules.students.models import Student
from app.api.dependencies import operations_user


def midnight(day):
    return datetime.fromisoformat(day).replace(tzinfo=SCHOOL).astimezone(UTC)


@pytest.mark.parametrize("start,end,cash,expenses,outstanding,months", [
    ("2025-03-12", "2025-03-13", "231.10", "0", "0", ["2025-03"]),
    ("2025-03-07", "2025-03-14", "225.80", "125", "0", ["2025-03"]),
    ("2025-03-01", "2025-04-01", "225.80", "125", "768.90", ["2025-03"]),
    ("2025-03-13", "2025-04-02", "-5.30", "0", "0", ["2025-03", "2025-04"]),
], ids=["day", "week", "month", "custom"])
def test_owner_export_periods(reports_client, start, end, cash, expenses, outstanding, months):
    client, app = reports_client
    app.dependency_overrides[operations_user] = lambda: OperationsAccount(id=1, role="owner")
    # The shared fixture has a March 2 invoice of 1000, a March 8 expense
    # of 125 and a March 12 receipt of 200. Add midnight transactions.
    sessions = app.dependency_overrides[get_db]()
    with next(sessions) as db:
        for day, kind, amount in [
            ("2025-03-12", "payment", "31.10"),
            ("2025-03-13", "refund", "5.30"),
        ]:
            db.add(Payment(invoice_id=1, student_id=2, amount=Decimal(amount), kind=kind,
                           paid_at=midnight(day), method="upi", idempotency_key=day,
                           recorded_by_id=1, receipt_number=day))
        db.get(Student, 4).enrolled_at = midnight("2025-03-01")
        db.commit()
    sessions.close()
    params = {"start_at": midnight(start).isoformat(), "end_at": midnight(end).isoformat()}

    def fetch(endpoint):
        response = client.get("/api/v1/reports/" + endpoint, params=params)
        assert response.status_code == 200, response.text
        return response

    summary = fetch("summary").json()
    expected = {"Revenue": Decimal(cash), "Outstanding": Decimal(outstanding),
                "Expenses": Decimal(expenses), "Payroll Due": Decimal(0),
                "Payroll Paid": Decimal(0), "Profitability": Decimal(cash) - Decimal(expenses)}
    actual_financials = summary["financials"]
    assert {
        k: Decimal(str(actual_financials[k.lower().replace(" ", "_")]))
        for k in expected
    } == expected
    assert Decimal(str(actual_financials["net_income"])) == Decimal(cash) - Decimal(expenses)
    rows = list(csv.reader(io.StringIO(fetch("export.csv").text)))
    offset = rows.index(["Financials", "Amount (INR)"]) + 1
    financial_rows = []
    while offset < len(rows) and rows[offset]:
        financial_rows.append(rows[offset])
        offset += 1
    exported_financials = {k: Decimal(v) for k, v in financial_rows}
    assert {key: exported_financials[key] for key in expected} == expected
    assert exported_financials["Net Income"] == Decimal(cash) - Decimal(expenses)
    details = rows.index(["Expenses", "Category", "Description", "Amount (INR)", "Incurred at"]) + 1
    assert sum(Decimal(row[3]) for row in rows[details:]) == Decimal(expenses)
    assert [r["month"] for r in summary["monthly"]] == months
    pdfs = [fetch("export.pdf").content,
            base64.b64decode(fetch("export.pdf-data").json()["content_base64"], validate=True)]
    for pdf in pdfs:
        assert pdf.startswith(b"%PDF-")
        if shutil.which("pdftotext"):
            raw = subprocess.run(["pdftotext", "-layout", "-", "-"], input=pdf,
                                 capture_output=True, check=True).stdout.decode()
            lines = [" ".join(line.split()) for line in raw.splitlines()]
            for key, amount in expected.items():
                assert f"{key} {amount:.2f}" in lines
            assert any(f"{start}" in line and end in line for line in lines if "Period" in line)
    if start == "2025-03-01":
        assert summary["monthly"][0]["enrollments"] == 2
