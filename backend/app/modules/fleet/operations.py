"""Fleet operations share the booking ledger, inbox and reporting expense rows."""

from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal

from fastapi import APIRouter, HTTPException, Query
from pydantic import AwareDatetime
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.dependencies import DatabaseSession, OperationsUser, staff
from app.modules.audit.service import record_change
from app.modules.licensing.models import TestAttempt
from app.modules.notifications.service import notify_student
from app.modules.reports.models import Expense
from app.modules.scheduling.models import Booking, SchedulingEvent
from app.modules.scheduling.service import _booking_conflict, commit_or_conflict

from . import schemas as schema
from .models import (
    CostCorrection,
    DocumentRequirement,
    Fine,
    Incident,
    Vehicle,
    VehicleCost,
    VehicleDocument,
    VehicleUse,
)
from .service import affected_query, due_alerts, eligible_vehicle, open_incident

router = APIRouter()


def _locked(db, model, key):
    row = db.get(model, key, with_for_update=True)
    if row is None:
        raise HTTPException(404, "Record not found.")
    return row


def _save(db, row, action):
    db.add(row)
    try:
        db.flush()
        record_change(db, db.info.get("actor_id"), action, row.__tablename__, row.id)
        db.commit()
        db.refresh(row)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Duplicate or conflicting fleet record.") from exc
    return row


@router.post("/documents", status_code=201)
def document(data: schema.DocumentRequest, db: DatabaseSession, user: OperationsUser):
    staff(user)
    _locked(db, Vehicle, data.vehicle_id)
    kind = data.kind.casefold()
    old = db.scalar(
        select(VehicleDocument).filter_by(
            vehicle_id=data.vehicle_id, kind=kind, current=True
        )
    )
    if old:
        old.current = False
        db.flush()
    entry = VehicleDocument(
        **data.model_dump(exclude={"kind"}), kind=kind, actor_id=user.id
    )
    return _save(db, entry, "document.registered")


@router.get("/alerts")
def alerts(
    db: DatabaseSession, user: OperationsUser, days: int = Query(30, ge=0, le=365)
):
    staff(user)
    return due_alerts(db, days)


@router.post("/incidents", status_code=201)
def incident(data: schema.IncidentRequest, db: DatabaseSession, user: OperationsUser):
    if user.role != "instructor":
        staff(user)
    vehicle = _locked(db, Vehicle, data.vehicle_id)
    row = open_incident(db, vehicle, user.id, data.details, data.severity)
    db.commit()
    return row


def _open(db, incident_id):
    row = _locked(db, Incident, incident_id)
    if row.resolved_at:
        raise HTTPException(409, "This incident is closed.")
    return row


@router.post("/incidents/{incident_id}/resolve")
def resolve(
    incident_id: int, data: schema.Resolution, db: DatabaseSession, user: OperationsUser
):
    staff(user, manager=True)
    row = _open(db, incident_id)
    vehicle = _locked(db, Vehicle, row.vehicle_id)
    row.resolved_at = datetime.now(UTC)
    row.resolved_by = user.id
    row.resolution = data.details
    vehicle.active = True
    db.flush()
    if not db.scalar(
        select(Vehicle.id).where(
            Vehicle.id == vehicle.id, eligible_vehicle(row.resolved_at)
        )
    ):
        raise HTTPException(
            409, "Renew required documents and check dual controls before release."
        )
    for booking in db.scalars(affected_query(vehicle.id)):
        for recipient in [booking.student_id, booking.instructor_id]:
            if recipient:
                notify_student(
                    db,
                    recipient,
                    "lesson_booking",
                    "Vehicle back in service",
                    f"Booking #{booking.id} will proceed as scheduled.",
                )
    return _save(db, row, "incident.resolved")


@router.post("/incidents/{incident_id}/reassign")
def reassign(
    incident_id: int,
    data: schema.Reassignment,
    db: DatabaseSession,
    user: OperationsUser,
):
    staff(user)
    row = _open(db, incident_id)
    booking = db.scalar(
        affected_query(row.vehicle_id)
        .where(Booking.id == data.booking_id)
        .with_for_update()
    )
    if not booking or booking.status != "confirmed":
        raise HTTPException(409, "Select an affected booking that has not started.")
    from app.modules.scheduling.physical import PhysicalReservation
    from app.modules.scheduling.service import _other_active_seats, _physical_conflict
    key = booking.session_id or booking.id
    physical = db.get(PhysicalReservation, key, with_for_update=True)
    if _other_active_seats(db, booking):
        raise HTTPException(409, "Use session recovery to move all learners together.")
    start, end = (physical.start_at, physical.end_at) if physical else (booking.start_at, booking.end_at)
    vehicle = _locked(db, Vehicle, data.vehicle_id)
    if _physical_conflict(db, start, end, vehicle_id=vehicle.id, omit_session_id=key):
        raise HTTPException(409, "The replacement is already reserved.")
    if vehicle.category != booking.category or not db.scalar(
        select(Vehicle.id).where(
            Vehicle.id == vehicle.id, eligible_vehicle(end)
        )
    ):
        raise HTTPException(
            409, "Select a roadworthy replacement in the same category."
        )
    if _booking_conflict(
        db, start_at=start, end_at=end, vehicle_id=vehicle.id
    ):
        raise HTTPException(409, "The replacement is already booked.")
    from app.modules.routes.service import revoke_home_approvals_for_booking
    revoke_home_approvals_for_booking(db, booking)
    booking.vehicle_id = vehicle.id
    if physical:
        physical.vehicle_id = vehicle.id
    for attempt in db.scalars(
        select(TestAttempt)
        .where(TestAttempt.booking_id == booking.id, TestAttempt.outcome.is_(None))
        .with_for_update()
    ):
        attempt.vehicle_id = vehicle.id
    db.add(
        SchedulingEvent(
            booking_id=booking.id,
            student_id=booking.student_id,
            event_type="vehicle.reassigned",
            payload={"incident_id": row.id, "from": row.vehicle_id, "to": vehicle.id},
        )
    )
    for recipient in [booking.student_id, booking.instructor_id]:
        if recipient:
            notify_student(
                db,
                recipient,
                "lesson_booking",
                "Replacement vehicle assigned",
                f"Booking #{booking.id} will use {vehicle.plate}. Your time is unchanged.",
            )
    commit_or_conflict(db)
    return booking


def _expense(db, user, vehicle, category, amount, details, incurred_at, **extra):
    expense = Expense(
        category=category,
        amount=amount,
        description=f"{vehicle.plate}: {details}",
        incurred_at=incurred_at,
        created_by_id=user.id,
    )
    db.add(expense)
    db.flush()
    cost = VehicleCost(
        vehicle_id=vehicle.id, actor_id=user.id, expense_id=expense.id, **extra
    )
    db.add(cost)
    db.flush()
    return cost


@router.post("/expenses", status_code=201)
def expense(data: schema.ExpenseRequest, db: DatabaseSession, user: OperationsUser):
    staff(user)
    vehicle = _locked(db, Vehicle, data.vehicle_id)
    if data.incident_id and not db.scalar(
        select(Incident.id).filter_by(id=data.incident_id, vehicle_id=vehicle.id)
    ):
        raise HTTPException(422, "Choose an incident belonging to this vehicle.")
    if data.reference and db.scalar(
        select(VehicleCost.id)
        .join(Expense)
        .where(
            VehicleCost.vehicle_id == vehicle.id,
            VehicleCost.reference == data.reference,
            Expense.category == data.category,
        )
    ):
        raise HTTPException(409, "An expense with this receipt is already recorded.")
    row = _expense(db, user, vehicle, **data.model_dump(exclude={"vehicle_id"}))
    return _save(db, row, "expense.recorded")


@router.post("/usage", status_code=201)
def usage(data: schema.UsageRequest, db: DatabaseSession, user: OperationsUser):
    staff(user)
    _locked(db, Vehicle, data.vehicle_id)
    if data.booking_id and not db.scalar(
        select(Booking.id).where(
            Booking.id == data.booking_id,
            Booking.vehicle_id == data.vehicle_id,
            Booking.start_at < data.end_at,
            Booking.end_at > data.start_at,
            Booking.status.in_(("attended", "completed")),
        )
    ):
        raise HTTPException(422, "Choose a matching attended session for this vehicle.")
    if db.scalar(
        select(VehicleUse.id).where(
            VehicleUse.vehicle_id == data.vehicle_id,
            VehicleUse.start_at < data.end_at,
            VehicleUse.end_at > data.start_at,
        )
    ):
        raise HTTPException(409, "This vehicle already has a driver for this interval.")
    return _save(
        db, VehicleUse(**data.model_dump(), actor_id=user.id), "usage.recorded"
    )


@router.post("/fines", status_code=201)
def fine(data: schema.FineRequest, db: DatabaseSession, user: OperationsUser):
    staff(user)
    _locked(db, Vehicle, data.vehicle_id)
    if data.violation_at > datetime.now(UTC):
        raise HTTPException(422, "The violation cannot be in the future.")
    return _save(db, Fine(**data.model_dump(), actor_id=user.id), "fine.recorded")


@router.get("/fines/{fine_id}/candidates")
def candidates(fine_id: int, db: DatabaseSession, user: OperationsUser):
    staff(user)
    row = db.get(Fine, fine_id)
    if not row:
        raise HTTPException(404, "Fine not found.")
    bookings = db.scalars(
        select(Booking).where(
            Booking.vehicle_id == row.vehicle_id,
            Booking.start_at <= row.violation_at,
            Booking.end_at > row.violation_at,
            Booking.status.not_in(("cancelled", "no_show")),
            Booking.kind != "maintenance",
        )
    )
    uses = db.scalars(
        select(VehicleUse).where(
            VehicleUse.vehicle_id == row.vehicle_id,
            VehicleUse.start_at <= row.violation_at,
            VehicleUse.end_at > row.violation_at,
        )
    )
    return [
        {
            "booking_id": u.booking_id,
            "driver": u.driver,
            "status": "actual",
            "start_at": u.start_at,
            "end_at": u.end_at,
        }
        for u in uses
    ] + [
        {
            "booking_id": b.id,
            "student_id": b.student_id,
            "instructor_id": b.instructor_id,
            "status": b.status,
            "start_at": b.start_at,
            "end_at": b.end_at,
        }
        for b in bookings
    ]


@router.post("/fines/{fine_id}/resolve")
def resolve_fine(
    fine_id: int, data: schema.FineResolution, db: DatabaseSession, user: OperationsUser
):
    staff(user)
    row = _locked(db, Fine, fine_id)
    if row.paid_at:
        raise HTTPException(409, "This fine is already paid.")
    if row.driver and (row.driver != data.driver or not data.paid):
        raise HTTPException(
            409, "Responsibility already established. Record the matching payment."
        )
    row.driver = data.driver
    row.resolution = data.details
    row.resolved_by = user.id
    if data.paid:
        row.paid_at = datetime.now(UTC)
        cost = _expense(
            db,
            user,
            db.get(Vehicle, row.vehicle_id),
            "fine",
            row.amount,
            row.details,
            row.paid_at,
            reference=data.reference or row.reference,
        )
        row.cost_id = cost.id
    return _save(db, row, "fine.paid" if data.paid else "fine.investigated")


@router.get("/operations")
def operations(
    vehicle_id: int,
    db: DatabaseSession,
    user: OperationsUser,
    start_at: AwareDatetime | None = None,
    end_at: AwareDatetime | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
):
    staff(user)
    vehicle = db.get(Vehicle, vehicle_id)
    if not vehicle:
        raise HTTPException(404, "Vehicle not found.")
    if start_at and end_at and start_at >= end_at:
        raise HTTPException(422, "Choose an increasing date range.")

    def history(model):
        return db.scalars(
            select(model)
            .filter_by(vehicle_id=vehicle_id)
            .order_by(model.id.desc())
            .offset(offset)
            .limit(limit)
        ).all()

    def period(column):
        return [
            *([column >= start_at] if start_at else []),
            *([column < end_at] if end_at else []),
        ]

    filters = [VehicleCost.vehicle_id == vehicle_id, *period(Expense.incurred_at)]
    costs = db.execute(
        select(VehicleCost, Expense)
        .join(Expense)
        .where(*filters)
        .order_by(Expense.incurred_at.desc(), Expense.id.desc())
        .offset(offset)
        .limit(limit)
    )
    amounts = dict(
        db.execute(
            select(Expense.category, func.sum(Expense.amount))
            .select_from(VehicleCost)
            .join(Expense)
            .where(*filters)
            .group_by(Expense.category)
        ).all()
    )
    total = sum(amounts.values(), Decimal(0))
    lessons = db.scalar(
        select(func.count())
        .select_from(Booking)
        .where(
            Booking.vehicle_id == vehicle_id,
            Booking.status == "completed",
            Booking.kind.in_(("trial", "practical")),
            *period(Booking.start_at),
        )
    )
    km, missing = db.execute(
        select(
            func.sum(VehicleUse.end_km - VehicleUse.start_km),
            func.count() - func.count(VehicleUse.end_km),
        ).where(VehicleUse.vehicle_id == vehicle_id, *period(VehicleUse.start_at))
    ).one()
    return {
        "vehicle": vehicle,
        "requirements": db.scalars(
            select(DocumentRequirement).filter_by(
                category=vehicle.category, required=True
            )
        ).all(),
        "corrections": history(CostCorrection),
        "documents": history(VehicleDocument),
        "incidents": history(Incident),
        "affected": db.scalars(
            affected_query(vehicle_id).offset(offset).limit(limit)
        ).all()
        if not vehicle.active
        else [],
        "expenses": [
            dict(
                vars(c),
                amount=e.amount,
                category=e.category,
                details=e.description,
                incurred_at=e.incurred_at,
            )
            for c, e in costs
        ],
        "fines": history(Fine),
        "usage": history(VehicleUse),
        "total": total,
        "by_category": amounts,
        "cost_per_lesson": round(total / lessons, 2) if lessons else None,
        "cost_per_recorded_km": round(total / km, 2) if km and not missing else None,
    }


@router.post("/requirements")
def requirement(
    data: schema.RequirementRequest, db: DatabaseSession, user: OperationsUser
):
    staff(user, manager=True)
    kind = data.kind.casefold()
    row = db.scalar(
        select(DocumentRequirement)
        .filter_by(category=data.category, kind=kind)
        .with_for_update()
    )
    if not row:
        row = DocumentRequirement(category=data.category, kind=kind)
    row.required = data.required
    return _save(db, row, "paper.policy")


@router.post("/expenses/{cost_id}/correct")
def correct(
    cost_id: int,
    data: schema.CorrectionRequest,
    db: DatabaseSession,
    user: OperationsUser,
):
    staff(user, manager=True)
    cost = _locked(db, VehicleCost, cost_id)
    expense = _locked(db, Expense, cost.expense_id)
    if expense.category == "fine":
        raise HTTPException(409, "Paid fines cannot be edited as routine expenses.")
    if expense.category == "fuel":
        if (
            not data.litres
            or not data.unit_price
            or (data.litres * data.unit_price).quantize(Decimal("0.01"), ROUND_HALF_UP)
            != data.amount
        ):
            raise HTTPException(
                422, "Provide litres and unit price matching the new total."
            )
    elif data.litres or data.unit_price:
        raise HTTPException(422, "Only fuel uses litres and unit price.")
    if (cost.parts or 0) + (cost.labour or 0) > data.amount:
        raise HTTPException(422, "Parts and labour exceed the corrected amount.")
    db.add(
        CostCorrection(
            cost_id=cost.id,
            vehicle_id=cost.vehicle_id,
            actor_id=user.id,
            original_amount=expense.amount,
            original_details=expense.description,
            original_litres=cost.litres,
            original_unit_price=cost.unit_price,
            reason=data.reason,
        )
    )
    cost.litres = data.litres
    cost.unit_price = data.unit_price
    expense.amount = data.amount
    expense.description = f"{db.get(Vehicle, cost.vehicle_id).plate}: {data.details}"
    return _save(db, cost, "expense.corrected")
