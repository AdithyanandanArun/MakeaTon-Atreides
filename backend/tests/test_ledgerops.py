"""Cash reconciliation and export detail for the reports module's SQLite fixture."""

from datetime import UTC, date, datetime
from decimal import Decimal
import shutil
import subprocess

from app.db.session import get_db
from app.modules.billing.models import Invoice, InvoiceLine, Payment, PaymentAllocation
from app.modules.fleet.plus import Reimbursement
from app.modules.reports.models import Expense, StaffPayout, StaffTimeEntry
from test_reports import reports_client


START_AT = datetime(2025, 3, 1, tzinfo=UTC)
END_AT = datetime(2025, 4, 1, tzinfo=UTC)


def test_ledgerops_reconciles_tax_fees_payroll_and_reimbursements(reports_client):
    client, app = reports_client
    database = app.dependency_overrides[get_db]()
    db = next(database)
    Reimbursement.__table__.create(db.get_bind(), checkfirst=True)
    db.add(Invoice(
        id=2, invoice_number="INV-LEDGER-2", student_id=2, course_id=1,
        course_name="Road Ready", category="four_wheeler", subtotal=Decimal("150.00"),
        discount_amount=Decimal("0.00"), tax_amount=Decimal("18.00"),
        total_amount=Decimal("168.00"), total_lessons=10, status="paid",
        source="web", created_by_id=1, created_at=datetime(2025, 3, 3, tzinfo=UTC),
    ))
    db.flush()
    db.add_all([
        InvoiceLine(
            invoice_id=2, kind="school_fee", description="Road Ready package",
            quantity=Decimal("1.00"), unit_amount=Decimal("100.00"),
            tax_treatment="taxable", tax_rate=Decimal("18.00"),
            base_amount=Decimal("100.00"), tax_amount=Decimal("18.00"),
            total_amount=Decimal("118.00"),
        ),
        InvoiceLine(
            invoice_id=2, kind="government_fee", description="RTO test fee",
            quantity=Decimal("1.00"), unit_amount=Decimal("50.00"),
            tax_treatment="non_gst", tax_rate=Decimal("0.00"),
            base_amount=Decimal("50.00"), tax_amount=Decimal("0.00"),
            total_amount=Decimal("50.00"),
        ),
        Payment(
            id=2, receipt_number="REC-LEDGER-2", invoice_id=2, student_id=2,
            amount=Decimal("168.00"), kind="payment", method="upi",
            idempotency_key="ledgerops-payment-2", paid_at=datetime(2025, 3, 10, tzinfo=UTC),
            recorded_by_id=1,
        ),
        Payment(
            id=3, receipt_number="REC-LEDGER-3", invoice_id=2, student_id=2,
            amount=Decimal("18.00"), kind="refund", method="upi",
            idempotency_key="ledgerops-refund-3", paid_at=datetime(2025, 3, 11, tzinfo=UTC),
            recorded_by_id=1,
        ),
        Payment(
            id=4, receipt_number="REC-LEDGER-4", invoice_id=2, student_id=2,
            amount=Decimal("5.00"), kind="payment", method="upi",
            idempotency_key="ledgerops-payment-4", paid_at=datetime(2025, 3, 12, tzinfo=UTC),
            recorded_by_id=1,
        ),
    ])
    db.flush()
    db.add_all([
        PaymentAllocation(payment_id=2, invoice_id=2, amount=Decimal("168.00")),
        PaymentAllocation(payment_id=3, invoice_id=2, amount=Decimal("18.00")),
        PaymentAllocation(payment_id=4, invoice_id=2, amount=Decimal("4.00")),
        Expense(
            id=2, category="Reimbursement", description="RTO trip fuel",
            amount=Decimal("40.00"), incurred_at=datetime(2025, 3, 20, tzinfo=UTC),
            created_by_id=1,
        ),
        StaffPayout(
            id=1, staff_id=5, start_at=START_AT, end_at=END_AT, minutes=120,
            amount=Decimal("60.00"), method="bank_transfer", reference="PAY-LEDGER-1",
            idempotency_key="ledgerops-staff-payout", paid_by_id=1,
            paid_at=datetime(2025, 3, 21, tzinfo=UTC),
        ),
    ])
    db.flush()
    db.add_all([
        StaffTimeEntry(
            id=1, staff_id=5, punch_in_at=datetime(2025, 3, 5, 9, tzinfo=UTC),
            punch_out_at=datetime(2025, 3, 5, 11, tzinfo=UTC), status="approved",
            decided_by_id=1, decided_at=datetime(2025, 3, 6, tzinfo=UTC),
            payout_id=1, paid_rate=Decimal("30.00"), paid_amount=Decimal("60.00"),
        ),
        Reimbursement(
            id=1, booking_id=1, vehicle_id=1, claimant_id=3, category="fuel",
            amount=Decimal("40.00"), expense_date=date(2025, 3, 20),
            description="Fuel during lesson trip", receipt_filename="receipt.pdf",
            receipt_media_type="application/pdf", receipt_sha256="a" * 64,
            receipt_content=b"receipt", status="reimbursed", expense_id=2,
            reimbursed_at=datetime(2025, 3, 22, tzinfo=UTC),
        ),
    ])
    db.commit()
    database.close()

    period = "start_at=2025-03-01T00:00:00Z&end_at=2025-04-01T00:00:00Z"
    response = client.get(f"/api/v1/reports/summary?{period}")
    assert response.status_code == 200, response.text
    report = response.json()
    financials = report["financials"]
    assert Decimal(str(financials["gross_collections"])) == Decimal("373.00")
    assert Decimal(str(financials["refunds"])) == Decimal("18.00")
    assert Decimal(str(financials["net_collections"])) == Decimal("355.00")
    assert Decimal(str(financials["tax_collected"])) == Decimal("16.61")
    assert Decimal(str(financials["government_fees_collected"])) == Decimal("46.14")
    assert Decimal(str(financials["expenses"])) == Decimal("165.00")
    assert Decimal(str(financials["payroll_paid"])) == Decimal("60.00")
    assert Decimal(str(financials["reimbursements_paid"])) == Decimal("40.00")
    assert Decimal(str(financials["net_income"])) == Decimal("67.25")
    assert financials["unclassified_collections"] == 200.0
    assert report["data_quality"]["payment_allocation_missing_count"] == 1
    assert report["data_quality"]["payment_allocation_mismatch_count"] == 1
    assert report["data_quality"]["payment_allocation_variance"] == 1.0
    assert any(
        row["kind"] == "school_fee" and row["description"] == "Road Ready package"
        and row["treatment"] == "taxable" and row["rate"] == "18.00"
        and row["taxable"] == 100.0 and row["tax"] == 18.0
        for row in report["breakdowns"]["tax"]
    )
    assert any(
        row["description"] == "RTO test fee" and row["kind"] == "government_fee"
        for row in report["breakdowns"]["fees"]
    )
    assert report["breakdowns"]["payroll"]["staff"]["paid"] == 60.0
    assert report["breakdowns"]["reimbursements"] == [{
        "category": "fuel", "amount": 40.0, "count": 1,
    }]

    csv_response = client.get(f"/api/v1/reports/export.csv?{period}")
    assert csv_response.status_code == 200
    assert "Net Income" in csv_response.text
    assert "RTO test fee" in csv_response.text
    assert "Reimbursement" in csv_response.text
    assert "Payment Allocation Missing Count" in csv_response.text

    pdf_response = client.get(f"/api/v1/reports/export.pdf?{period}")
    assert pdf_response.status_code == 200
    assert pdf_response.headers["content-type"] == "application/pdf"
    assert pdf_response.content.startswith(b"%PDF-")
    if shutil.which("pdftotext"):
        pdf_text = subprocess.run(
            ["pdftotext", "-layout", "-", "-"], input=pdf_response.content,
            capture_output=True, check=True,
        ).stdout.decode()
        assert "RTO test fee" in pdf_text
        assert "Reimbursements" in pdf_text
        assert "Net Income" in pdf_text
