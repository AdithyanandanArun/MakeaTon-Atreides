"""Permission-checked operational report and export endpoints."""

import base64
import csv
from datetime import datetime
from io import BytesIO, StringIO

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import AwareDatetime
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import select

from app.api.dependencies import OperationsUser, DatabaseSession
from app.modules.instructors.service import SCHOOL
from app.modules.reports import service, staffpay
from app.modules.billing.models import InstructorRate, PayrollRun
from app.modules.reports.schemas import (
    ExpenseCreate, ExpenseRead, InstructorRateCreate, InstructorRateRead,
    PayrollAdjustmentCreate, PayrollPaymentCreate, PayrollRunCreate, TeachingRecordCreate,
)

router = APIRouter()
router.include_router(staffpay.router)


def _require_staff(user) -> None:
    if user.role not in ("manager", "staff", "owner"):
        raise HTTPException(status_code=403, detail="Insufficient permissions.")


def _require_finance_manager(user) -> None:
    if user.role not in ("manager", "owner"):
        raise HTTPException(status_code=403, detail="Payroll administration is limited to managers and owners.")


def _report(db, start_at: datetime, end_at: datetime, user):
    _require_staff(user)
    return service.summary(db, start_at, end_at)


def _export_csv(report: dict, expenses: list) -> str:
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["FirstGear operational report"])
    writer.writerow(["Start", report["start_at"].isoformat()])
    writer.writerow(["End (exclusive)", report["end_at"].isoformat()])
    writer.writerow([])
    writer.writerow(["Financials", "Amount (INR)"])
    for name, value in report["financials"].items():
        writer.writerow([name.replace("_", " ").title(), value])
    writer.writerow([])
    writer.writerow(["Financial metric basis", "Definition"])
    for name, value in report["financial_basis"].items():
        writer.writerow([name.replace("_", " ").title(), value])
    writer.writerow([])
    writer.writerow(["Data quality", "Value"])
    for name, value in report["data_quality"].items():
        writer.writerow([name.replace("_", " ").title(), value])
    writer.writerow([])
    for title, rows in report["breakdowns"].items():
        if title == "payroll":
            rows = [{"pool": pool, **values} for pool, values in rows.items()]
        if rows:
            writer.writerow([f"Breakdown: {title}", *[key for key in rows[0]]])
            for row in rows:
                writer.writerow(["", *row.values()])
            writer.writerow([])
    writer.writerow(["Revenue by course", "Source", "Collections (INR)"])
    for row in report["revenue_by_course"]:
        writer.writerow([row["course_name"], row["source"], row["collections"]])
    writer.writerow([])
    writer.writerow([
        "Monthly operations", "Enrollments", "Attendance", "Completions",
        "Cancellations", "Trial conversions", "Test attempts", "Test passes",
        "Test pass rate (%)",
        "First-attempt outcomes", "First-attempt passes", "First-attempt pass rate (%)",
    ])
    for row in report["monthly"]:
        writer.writerow([
            row["month"], row["enrollments"], row["attendance"], row["completions"],
            row["cancellations"], row["trial_conversions"], row["test_attempts"],
            row["test_passes"], row["test_pass_rate"],
            row["first_attempt_outcomes"], row["first_attempt_passes"], row["first_attempt_pass_rate"],
        ])
    writer.writerow([])
    writer.writerow([
        "Instructor performance", "Name", "Attended", "Completed", "Cancelled",
        "No-show", "Confirmed", "Attendance rate (%)",
    ])
    for row in report["instructor_performance"]:
        writer.writerow([
            row["instructor_id"], row["instructor_name"], row["attended"],
            row["completed"], row["cancelled"], row["no_show"], row["confirmed"],
            row["attendance_rate"],
        ])
    writer.writerow([])
    writer.writerow([
        "Vehicle utilization", "Plate", "Category", "Bookings", "Scheduled hours",
        "Delivered hours",
    ])
    for row in report["utilization"]["vehicles"]:
        writer.writerow([
            row["vehicle_id"], row["plate"], row["category"], row["booking_count"],
            row["scheduled_hours"], row["delivered_hours"],
        ])
    writer.writerow([])
    writer.writerow([
        "Instructor utilization", "Name", "Bookings", "Scheduled hours", "Delivered hours",
    ])
    for row in report["utilization"]["instructors"]:
        writer.writerow([
            row["instructor_id"], row["instructor_name"], row["booking_count"],
            row["scheduled_hours"], row["delivered_hours"],
        ])
    writer.writerow([])
    writer.writerow(["Vehicle expenses", "Plate", "Category", "Expense category", "Amount (INR)", "Count"])
    for row in report["vehicle_costs"]:
        writer.writerow([row["vehicle_id"], row["plate"], row["category"], row["expense_category"], row["amount"], row["count"]])
    writer.writerow([])
    writer.writerow(["Vehicle reliability", "Plate", "Breakdowns", "Downtime hours"])
    for row in report["vehicle_reliability"]:
        writer.writerow([row["vehicle_id"], row["plate"], row["breakdowns"], row["downtime_hours"]])
    writer.writerow([])
    writer.writerow(["Expenses", "Category", "Description", "Amount (INR)", "Incurred at"])
    for expense in expenses:
        writer.writerow([
            expense.id, expense.category, expense.description, expense.amount,
            expense.incurred_at.isoformat(),
        ])
    return output.getvalue()


def _export_pdf(report: dict, expenses: list) -> bytes:
    output = BytesIO()
    document = SimpleDocTemplate(
        output,
        pagesize=landscape(A4),
        rightMargin=30,
        leftMargin=30,
        topMargin=32,
        bottomMargin=32,
        title="FirstGear operational report",
    )
    styles = getSampleStyleSheet()
    elements = [
        Paragraph("FirstGear operational report", styles["Title"]),
        Paragraph(
            f"Period: {report['start_at'].astimezone(SCHOOL).date()} to "
            f"{report['end_at'].astimezone(SCHOOL).date().isoformat()} (end exclusive)",
            styles["Normal"],
        ),
        Spacer(1, 14),
        Paragraph("Financial summary (INR)", styles["Heading2"]),
    ]

    def add_table(rows):
        table = Table(rows, repeatRows=1, hAlign="LEFT")
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
            ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#cbd5e1")),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        elements.append(table)
        elements.append(Spacer(1, 12))

    add_table([["Metric", "Amount"]] + [
        [name.replace("_", " ").title(), f"{value:.2f}"]
        for name, value in report["financials"].items()
    ])
    elements.append(Paragraph("Granular financial detail", styles["Heading2"]))
    for title, rows in report["breakdowns"].items():
        if title == "payroll":
            rows = [{"pool": pool, **values} for pool, values in rows.items()]
        if not rows:
            continue
        if title == "collections_by_line":
            columns = ("kind", "description", "gross_collections", "base_collections", "tax_collections")
        elif title == "tax":
            columns = ("kind", "description", "treatment", "rate", "taxable", "tax")
        elif title == "fees":
            columns = ("kind", "description", "base", "tax", "total", "count")
        elif title == "expense_categories":
            columns = ("category", "count", "amount")
        elif title == "reimbursements":
            columns = ("category", "count", "amount")
        elif title == "payroll":
            columns = ("pool", "due", "paid")
        else:
            columns = tuple(rows[0])
        elements.append(Paragraph(title.replace("_", " ").title(), styles["Heading3"]))
        add_table([[column.replace("_", " ").title() for column in columns]] + [
            [str(row.get(column, "")) for column in columns] for row in rows
        ])
    elements.append(Paragraph("Metric basis", styles["Heading3"]))
    add_table([["Metric", "Definition"]] + [[
        name.replace("_", " ").title(), Paragraph(str(value), styles["BodyText"]),
    ] for name, value in report["financial_basis"].items()])
    add_table([["Data quality", "Count"]] + [[
        name.replace("_", " ").title(), value,
    ] for name, value in report["data_quality"].items()])
    elements.append(Paragraph("Revenue by course (cash basis, INR)", styles["Heading2"]))
    add_table([["Course", "Source", "Collections"]] + [[row["course_name"], row["source"], f"{row['collections']:.2f}"] for row in report["revenue_by_course"]])
    elements.append(Paragraph("Monthly operations", styles["Heading2"]))
    add_table([[
        "Month", "Enrollments", "Attendance", "Completed", "Cancelled",
        "Trial conversions", "Test attempts", "Passes", "Pass rate (%)",
        "First outcomes", "First passes", "First pass rate (%)",
    ]] + [[
        row["month"], row["enrollments"], row["attendance"], row["completions"],
        row["cancellations"], row["trial_conversions"], row["test_attempts"],
        row["test_passes"], row["test_pass_rate"] if row["test_pass_rate"] is not None else "—",
        row["first_attempt_outcomes"], row["first_attempt_passes"],
        row["first_attempt_pass_rate"] if row["first_attempt_pass_rate"] is not None else "—",
    ] for row in report["monthly"]])
    elements.append(Paragraph("Instructor performance", styles["Heading2"]))
    add_table([[
        "Instructor", "Attended", "Completed", "Cancelled", "No-show", "Confirmed",
        "Attendance rate (%)",
    ]] + [[
        row["instructor_name"], row["attended"], row["completed"], row["cancelled"],
        row["no_show"], row["confirmed"], row["attendance_rate"]
        if row["attendance_rate"] is not None else "—",
    ] for row in report["instructor_performance"]])
    elements.append(Paragraph("Resource utilization (hours)", styles["Heading2"]))
    add_table([["Vehicle", "Category", "Bookings", "Scheduled", "Delivered"]] + [[
        row["plate"], row["category"], row["booking_count"], row["scheduled_hours"],
        row["delivered_hours"],
    ] for row in report["utilization"]["vehicles"]])
    add_table([["Instructor", "Bookings", "Scheduled", "Delivered"]] + [[
        row["instructor_name"], row["booking_count"], row["scheduled_hours"],
        row["delivered_hours"],
    ] for row in report["utilization"]["instructors"]])
    elements.append(Paragraph("Vehicle expenses and reliability", styles["Heading2"]))
    add_table([["Vehicle", "Category", "Expense category", "Amount", "Count"]] + [[
        row["plate"], row["category"], row["expense_category"], f"{row['amount']:.2f}", row["count"],
    ] for row in report["vehicle_costs"]])
    add_table([["Vehicle", "Breakdowns", "Downtime hours"]] + [[
        row["plate"], row["breakdowns"], row["downtime_hours"],
    ] for row in report["vehicle_reliability"]])
    elements.append(Paragraph("Expenses (INR)", styles["Heading2"]))
    add_table([["Incurred", "Category", "Description", "Amount"]] + [[
        expense.incurred_at.isoformat(), expense.category,
        Paragraph(expense.description, styles["BodyText"]), f"{expense.amount:.2f}",
    ] for expense in expenses])
    document.build(elements)
    return output.getvalue()


def _expense_rows(db, start_at, end_at):
    return service.list_expenses(db, start_at, end_at, limit=None)


@router.get("/reports/summary")
def reports_summary(
    start_at: AwareDatetime,
    end_at: AwareDatetime,
    db: DatabaseSession,
    user: OperationsUser,
):
    return _report(db, start_at, end_at, user)


@router.get("/reports/expenses", response_model=list[ExpenseRead])
def expenses(
    start_at: AwareDatetime,
    end_at: AwareDatetime,
    db: DatabaseSession,
    user: OperationsUser,
    limit: int = Query(default=500, ge=1, le=5000),
):
    _require_staff(user)
    return service.list_expenses(db, start_at, end_at, limit)


@router.post(
    "/reports/expenses",
    response_model=ExpenseRead,
    status_code=status.HTTP_201_CREATED,
)
def add_expense(payload: ExpenseCreate, db: DatabaseSession, user: OperationsUser):
    if user.role not in ("manager", "owner"):
        raise HTTPException(status_code=403, detail="Only managers and owners can record expenses.")
    expense = service.create_expense(db, payload, user.id)
    db.commit()
    db.refresh(expense)
    return expense


@router.get("/reports/payroll/rates", response_model=list[InstructorRateRead])
def payroll_rates(
    db: DatabaseSession,
    user: OperationsUser,
    instructor_id: int | None = Query(default=None, gt=0),
):
    _require_finance_manager(user)
    statement = select(InstructorRate).order_by(InstructorRate.instructor_id, InstructorRate.effective_from.desc())
    if instructor_id is not None:
        statement = statement.where(InstructorRate.instructor_id == instructor_id)
    return db.scalars(statement.limit(500)).all()


@router.post("/reports/payroll/rates", response_model=InstructorRateRead, status_code=status.HTTP_201_CREATED)
def add_payroll_rate(payload: InstructorRateCreate, db: DatabaseSession, user: OperationsUser):
    _require_finance_manager(user)
    from app.modules.instructors.models import Instructor

    if db.get(Instructor, payload.instructor_id) is None:
        raise HTTPException(status_code=404, detail="Instructor not found.")
    rate = service.create_instructor_rate(
        db, instructor_id=payload.instructor_id, hourly_rate=payload.hourly_rate,
        effective_from=payload.effective_from, actor_id=user.id,
    )
    db.commit()
    db.refresh(rate)
    return rate


@router.post("/reports/payroll/teaching", status_code=status.HTTP_201_CREATED)
def record_teaching(payload: TeachingRecordCreate, db: DatabaseSession, user: OperationsUser):
    from app.modules.scheduling.models import Booking

    booking = db.get(Booking, payload.booking_id)
    if booking is None:
        raise HTTPException(status_code=404, detail="Booking not found.")
    if user.role not in ("manager", "owner") and not (
        user.role == "instructor" and booking.instructor_id == user.id
    ):
        raise HTTPException(status_code=403, detail="Only the assigned instructor or a manager can record actual teaching time.")
    record = service.record_teaching(
        db, booking_id=payload.booking_id, actual_minutes=payload.actual_minutes,
        idempotency_key=payload.idempotency_key, actor_id=user.id,
    )
    db.commit()
    return {
        "id": record.id, "booking_id": record.booking_id, "instructor_id": record.instructor_id,
        "actual_minutes": record.actual_minutes, "taught_at": record.taught_at,
        "idempotency_key": record.idempotency_key,
    }


@router.post("/reports/payroll/teaching/{record_id}/approve")
def approve_teaching(record_id: int, db: DatabaseSession, user: OperationsUser):
    _require_finance_manager(user)
    record = service.approve_teaching(db, record_id, user.id)
    db.commit()
    return {"id": record.id, "approved_at": record.approved_at, "payable": record.payable}


@router.get("/reports/payroll/teaching")
def teaching_records(db: DatabaseSession, user: OperationsUser, approved: bool | None = None):
    _require_finance_manager(user)
    from app.modules.billing.models import TeachingRecord
    query = select(TeachingRecord).order_by(TeachingRecord.taught_at.desc()).limit(200)
    if approved is not None:
        query = query.where(TeachingRecord.approved_at.is_not(None) if approved else TeachingRecord.approved_at.is_(None))
    return [{"id": r.id, "booking_id": r.booking_id, "instructor_id": r.instructor_id, "actual_minutes": r.actual_minutes,
             "taught_at": r.taught_at, "approved_at": r.approved_at, "payable": r.payable} for r in db.scalars(query)]


@router.get("/reports/payroll/runs")
def payroll_runs(
    db: DatabaseSession,
    user: OperationsUser,
    start_at: AwareDatetime | None = None,
    end_at: AwareDatetime | None = None,
    limit: int = Query(default=100, ge=1, le=500),
):
    _require_finance_manager(user)
    statement = select(PayrollRun).order_by(PayrollRun.start_at.desc(), PayrollRun.id.desc()).limit(limit)
    if start_at is not None:
        statement = statement.where(PayrollRun.start_at >= start_at)
    if end_at is not None:
        statement = statement.where(PayrollRun.end_at <= end_at)
    return [service.payroll_run_detail(db, run.id) for run in db.scalars(statement).all()]


@router.post("/reports/payroll/runs", status_code=status.HTTP_201_CREATED)
def create_payroll_run(payload: PayrollRunCreate, db: DatabaseSession, user: OperationsUser):
    _require_finance_manager(user)
    run = service.create_payroll_run(
        db, start_at=payload.start_at, end_at=payload.end_at,
        idempotency_key=payload.idempotency_key, actor_id=user.id,
    )
    db.commit()
    return service.payroll_run_detail(db, run.id)


@router.get("/reports/payroll/runs/{run_id}")
def get_payroll_run(run_id: int, db: DatabaseSession, user: OperationsUser):
    _require_finance_manager(user)
    return service.payroll_run_detail(db, run_id)


@router.post("/reports/payroll/runs/{run_id}/adjustments", status_code=status.HTTP_201_CREATED)
def add_payroll_adjustment(run_id: int, payload: PayrollAdjustmentCreate, db: DatabaseSession, user: OperationsUser):
    _require_finance_manager(user)
    if payload.instructor_id is None:
        raise HTTPException(status_code=422, detail="Specify the instructor whose payroll is being adjusted.")
    adjustment = service.add_payroll_adjustment(
        db, run_id=run_id, instructor_id=payload.instructor_id,
        amount_delta=payload.amount_delta, reason=payload.reason,
        idempotency_key=payload.idempotency_key, actor_id=user.id,
    )
    db.commit()
    return {"id": adjustment.id, "run_id": adjustment.run_id,
            "instructor_id": adjustment.instructor_id, "amount_delta": str(adjustment.amount_delta),
            "reason": adjustment.reason, "idempotency_key": adjustment.idempotency_key}


@router.post("/reports/payroll/runs/{run_id}/payments", status_code=status.HTTP_201_CREATED)
def add_payroll_payment(run_id: int, payload: PayrollPaymentCreate, db: DatabaseSession, user: OperationsUser):
    _require_finance_manager(user)
    payment = service.record_payroll_payment(
        db, run_id=run_id, instructor_id=payload.instructor_id, amount=payload.amount,
        method=payload.method, reference=payload.reference,
        idempotency_key=payload.idempotency_key, actor_id=user.id,
    )
    db.commit()
    return {"id": payment.id, "run_id": payment.run_id,
            "instructor_id": payment.instructor_id, "amount": str(payment.amount),
            "method": payment.method, "reference": payment.reference,
            "idempotency_key": payment.idempotency_key, "paid_at": payment.paid_at}


@router.get("/reports/export.csv")
def export_csv(
    start_at: AwareDatetime,
    end_at: AwareDatetime,
    db: DatabaseSession,
    user: OperationsUser,
):
    report = _report(db, start_at, end_at, user)
    contents = _export_csv(report, _expense_rows(db, start_at, end_at))
    return Response(
        content=contents,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=firstgear-report.csv"},
    )


@router.get("/reports/export.pdf")
def export_pdf(
    start_at: AwareDatetime,
    end_at: AwareDatetime,
    db: DatabaseSession,
    user: OperationsUser,
):
    report = _report(db, start_at, end_at, user)
    contents = _export_pdf(report, _expense_rows(db, start_at, end_at))
    return Response(
        content=contents,
        media_type="application/pdf",
        headers={"Content-Disposition": "attachment; filename=firstgear-report.pdf"},
    )


@router.get("/reports/export.pdf-data")
def export_pdf_data(
    start_at: AwareDatetime,
    end_at: AwareDatetime,
    db: DatabaseSession,
    user: OperationsUser,
):
    """Return base64 PDF for authenticated fetch clients that cannot read blobs."""
    report = _report(db, start_at, end_at, user)
    contents = _export_pdf(report, _expense_rows(db, start_at, end_at))
    return {
        "filename": "firstgear-report.pdf",
        "content_type": "application/pdf",
        "content_base64": base64.b64encode(contents).decode("ascii"),
    }
