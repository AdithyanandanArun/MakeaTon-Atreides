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

from app.api.dependencies import OperationsUser, DatabaseSession
from app.modules.reports import service
from app.modules.reports.schemas import ExpenseCreate, ExpenseRead

router = APIRouter()


def _require_staff(user) -> None:
    if user.role not in ("manager", "staff"):
        raise HTTPException(status_code=403, detail="Insufficient permissions.")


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
    writer.writerow([
        "Monthly operations", "Enrollments", "Attendance", "Completions",
        "Cancellations", "Trial conversions", "Test attempts", "Test passes",
        "Test pass rate (%)",
    ])
    for row in report["monthly"]:
        writer.writerow([
            row["month"], row["enrollments"], row["attendance"], row["completions"],
            row["cancellations"], row["trial_conversions"], row["test_attempts"],
            row["test_passes"], row["test_pass_rate"],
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
            f"Period: {report['start_at'].date()} to "
            f"{(report['end_at'].date()).isoformat()} (end exclusive)",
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
    elements.append(Paragraph("Monthly operations", styles["Heading2"]))
    add_table([[
        "Month", "Enrollments", "Attendance", "Completed", "Cancelled",
        "Trial conversions", "Test attempts", "Passes", "Pass rate (%)",
    ]] + [[
        row["month"], row["enrollments"], row["attendance"], row["completions"],
        row["cancellations"], row["trial_conversions"], row["test_attempts"],
        row["test_passes"], row["test_pass_rate"] if row["test_pass_rate"] is not None else "—",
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
    if user.role != "manager":
        raise HTTPException(status_code=403, detail="Only managers can record expenses.")
    expense = service.create_expense(db, payload, user.id)
    db.commit()
    db.refresh(expense)
    return expense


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
