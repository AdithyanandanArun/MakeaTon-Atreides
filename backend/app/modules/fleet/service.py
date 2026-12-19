"""Common vehicle eligibility and disruption rules for reservations and the fleet desk."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.modules.audit.service import record_change
from app.modules.identity.models import OperationsAccount
from app.modules.notifications.service import notify_student
from app.modules.reports.models import Expense
from app.modules.scheduling.models import Booking

from .models import DocumentRequirement, Incident, Vehicle, VehicleCost, VehicleDocument


def last_day(end_at: datetime):
    """A document is valid through local midnight at the end of its expiry date."""
    if end_at.tzinfo is None:
        end_at = end_at.replace(tzinfo=UTC)
    return (
        (end_at - timedelta(microseconds=1)).astimezone(ZoneInfo("Asia/Kolkata")).date()
    )


def _mandatory():
    return or_(
        VehicleDocument.required,
        select(DocumentRequirement.id)
        .where(
            DocumentRequirement.category == Vehicle.category,
            DocumentRequirement.kind == VehicleDocument.kind,
            DocumentRequirement.required,
        )
        .correlate(Vehicle, VehicleDocument)
        .exists(),
    )


def document_limits():
    return (
        select(VehicleDocument.vehicle_id, func.min(VehicleDocument.expires))
        .join(Vehicle)
        .where(VehicleDocument.current, _mandatory())
        .group_by(VehicleDocument.vehicle_id)
    )


def eligible_vehicle(end_at: datetime):
    return and_(
        Vehicle.active,
        or_(Vehicle.category != "four_wheeler", Vehicle.dual_control.is_not(False)),
        ~select(DocumentRequirement.id)
        .where(
            DocumentRequirement.category == Vehicle.category,
            DocumentRequirement.required,
            ~select(VehicleDocument.id)
            .where(
                VehicleDocument.vehicle_id == Vehicle.id,
                VehicleDocument.current,
                VehicleDocument.kind == DocumentRequirement.kind,
            )
            .correlate(Vehicle, DocumentRequirement)
            .exists(),
        )
        .exists(),
        ~select(VehicleDocument.id)
        .where(
            VehicleDocument.vehicle_id == Vehicle.id,
            VehicleDocument.current,
            _mandatory(),
            VehicleDocument.expires < last_day(end_at),
        )
        .exists(),
    )


def due_alerts(db: Session, days: int = 30):
    cutoff = last_day(datetime.now(UTC)) + timedelta(days=days)
    docs = (
        select(
            VehicleDocument.vehicle_id,
            Vehicle.plate,
            VehicleDocument.kind,
            VehicleDocument.expires,
            VehicleDocument.id,
        )
        .join(Vehicle)
        .where(VehicleDocument.current, VehicleDocument.expires <= cutoff)
    )
    # A subsequent service supersedes the previous preventive reminder.
    latest = (
        select(func.max(VehicleCost.id))
        .join(Expense)
        .group_by(VehicleCost.vehicle_id, Expense.category)
    )
    costs = (
        select(
            VehicleCost.vehicle_id,
            Vehicle.plate,
            Expense.category.label("kind"),
            VehicleCost.next_due.label("expires"),
            VehicleCost.id,
        )
        .select_from(VehicleCost)
        .join(Vehicle)
        .join(Expense)
        .where(VehicleCost.id.in_(latest), VehicleCost.next_due <= cutoff)
    )
    return [
        dict(row, source=source)
        for source, stmt in (("document", docs), ("expense", costs))
        for row in db.execute(stmt.order_by("expires").limit(500)).mappings()
    ]


def affected_query(vehicle_id: int):
    return (
        select(Booking)
        .where(
            Booking.vehicle_id == vehicle_id,
            Booking.status.in_(("confirmed", "attended")),
            Booking.kind != "maintenance",
            Booking.end_at > datetime.now(UTC),
        )
        .order_by(Booking.start_at)
    )


def open_incident(db, vehicle, actor_id, details, severity):
    if db.scalar(
        select(Incident.id).filter_by(vehicle_id=vehicle.id, resolved_at=None)
    ):
        raise HTTPException(409, "Resolve the existing incident first.")
    vehicle.active = False
    incident = Incident(
        vehicle_id=vehicle.id, actor_id=actor_id, details=details, severity=severity
    )
    db.add(incident)
    db.flush()
    record_change(
        db, db.info.get("actor_id"), "incident.opened", "incident", incident.id
    )
    affected = db.scalars(affected_query(vehicle.id)).all()
    recipients = set(
        db.scalars(
            select(OperationsAccount.id).where(
                OperationsAccount.active,
                OperationsAccount.role.in_(("manager", "staff")),
            )
        )
    )
    recipients.update(b.instructor_id for b in affected if b.instructor_id)
    for recipient in recipients:
        notify_student(
            db,
            recipient,
            "fleet_alert",
            "Vehicle unavailable",
            f"{vehicle.plate} is out of service. {len(affected)} bookings need review.",
        )
    for booking in affected:
        if booking.student_id:
            notify_student(
                db,
                booking.student_id,
                "lesson_booking",
                "Booking under review",
                f"Your vehicle for booking #{booking.id} is unavailable. Await reassignment.",
            )
    return incident
