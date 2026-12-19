"""Fleet extensions: category scores, receipt-backed reimbursements and driving turns."""

import hashlib
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, File, Form, HTTPException, Query, Response, UploadFile
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    LargeBinary,
    Numeric,
    String,
    func,
    select,
    text,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column

from app.api.dependencies import DatabaseSession, OperationsUser, staff
from app.db.base import Base
from app.integrations.document_storage import read_upload
from app.modules.audit.service import record_change
from app.modules.scheduling.models import Booking

from .models import Fine, Incident, Vehicle, VehicleCost, VehicleUse
from .operations import _expense, _locked
from app.modules.reports.models import Expense

router = APIRouter()
IST = ZoneInfo("Asia/Kolkata")
Category = Literal["two_wheeler", "four_wheeler"]
ClaimCategory = Literal["fuel", "toll", "parking", "other"]
DRIVEN = ("attended", "completed")
BOUNDARY = timedelta(seconds=120)  # turn clock tolerance when attributing a fine


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _now() -> datetime:
    return datetime.now(UTC)


# --------------------------------------------------------------------- models
class ScoreTarget(Base):
    """Per-category targets and weights for vehicle scores."""

    __tablename__ = "fleet_score_targets"
    __table_args__ = (
        CheckConstraint("fuel_km_per_litre > 0", name="fuel_positive"),
        CheckConstraint("service_adherence_pct BETWEEN 1 AND 100", name="service_range"),
        CheckConstraint("max_cost_per_km > 0", name="cost_positive"),
        CheckConstraint("max_breakdowns_per_1000km > 0", name="breakdown_positive"),
    )
    category: Mapped[str] = mapped_column(String(32), primary_key=True)
    fuel_km_per_litre: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    service_adherence_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    max_cost_per_km: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    max_breakdowns_per_1000km: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    fuel_weight: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=25, server_default="25")
    service_weight: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=25, server_default="25")
    cost_weight: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=25, server_default="25")
    breakdown_weight: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=25, server_default="25")
    downtime_weight: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=0, server_default="0")
    max_downtime_hours: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=24, server_default="24")
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("operations_accounts.id"))


WEIGHT_FIELDS = ("fuel_weight", "service_weight", "cost_weight", "breakdown_weight", "downtime_weight")
DEFAULT_TARGETS = {
    "two_wheeler": dict(fuel_km_per_litre=40, service_adherence_pct=90, max_cost_per_km=3, max_breakdowns_per_1000km=1),
    "four_wheeler": dict(fuel_km_per_litre=14, service_adherence_pct=90, max_cost_per_km=8, max_breakdowns_per_1000km=1),
}


class Reimbursement(Base):
    """A claimed out-of-pocket cost; approval creates exactly one reporting Expense."""

    __tablename__ = "fleet_reimbursements"
    __table_args__ = (
        CheckConstraint("amount > 0", name="positive_amount"),
        CheckConstraint(
            "status IN ('pending', 'needs_correction', 'approved', 'rejected', 'reimbursed')",
            name="valid_status",
        ),
        # A rejected claim may be filed again; any live claim may not repeat a receipt or a cost.
        Index("uq_reimbursement_receipt", "receipt_sha256", unique=True,
              postgresql_where=text("status <> 'rejected'"), sqlite_where=text("status <> 'rejected'")),
        Index("uq_reimbursement_cost", "booking_id", "category", "amount", "expense_date", unique=True,
              postgresql_where=text("status <> 'rejected'"), sqlite_where=text("status <> 'rejected'")),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.id"), index=True)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id"), index=True)
    claimant_id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id"), index=True)
    category: Mapped[str] = mapped_column(String(16))
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    expense_date: Mapped[date]
    description: Mapped[str] = mapped_column(String(450))
    litres: Mapped[Decimal | None] = mapped_column(Numeric(12, 3))
    odometer: Mapped[int | None]
    receipt_filename: Mapped[str] = mapped_column(String(180))
    receipt_media_type: Mapped[str] = mapped_column(String(80))
    receipt_sha256: Mapped[str] = mapped_column(String(64))
    receipt_content: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    decision_reason: Mapped[str | None] = mapped_column(String(450))
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("operations_accounts.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expense_id: Mapped[int | None] = mapped_column(ForeignKey("report_expenses.id"), unique=True)
    payment_reference: Mapped[str | None] = mapped_column(String(200))
    reimbursed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DrivingTurn(Base):
    """Who was at the controls of a booking's vehicle, with exact start and end times."""

    __tablename__ = "vehicle_driving_turns"
    __table_args__ = (
        CheckConstraint("role IN ('student', 'instructor')", name="valid_role"),
        CheckConstraint("ended_at IS NULL OR ended_at > started_at", name="positive_duration"),
        Index("uq_driving_turn_open", "booking_id", unique=True,
              postgresql_where=text("ended_at IS NULL"), sqlite_where=text("ended_at IS NULL")),
        Index("ix_driving_turn_vehicle_time", "vehicle_id", "started_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.id"), index=True)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id"))
    role: Mapped[str] = mapped_column(String(16))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    actor_id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id"))


# -------------------------------------------------------------------- helpers
def _audit(db, action, row):
    record_change(db, db.info.get("actor_id"), action, row.__tablename__, row.id)


def _commit(db):
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Duplicate or conflicting fleet record.") from exc


def _party(user):
    if user.role not in ("instructor", "staff", "manager"):
        raise HTTPException(403, "Insufficient permissions.")


def _booking_for(db, user, booking_id, *, lock=False):
    booking = db.get(Booking, booking_id, with_for_update=lock)
    if booking is None or booking.vehicle_id is None or booking.kind == "maintenance":
        raise HTTPException(404, "Booking with a vehicle not found.")
    if user.role == "instructor" and booking.instructor_id != user.id:
        raise HTTPException(403, "This is not your booking.")
    return booking


# --------------------------------------------------------------------- scores
class TargetBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: Category
    fuel_km_per_litre: Decimal = Field(gt=0, max_digits=8, decimal_places=2)
    service_adherence_pct: Decimal = Field(ge=1, le=100, max_digits=5, decimal_places=2)
    max_cost_per_km: Decimal = Field(gt=0, max_digits=10, decimal_places=2)
    max_breakdowns_per_1000km: Decimal = Field(gt=0, max_digits=8, decimal_places=2)
    fuel_weight: Decimal | None = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)
    service_weight: Decimal | None = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)
    cost_weight: Decimal | None = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)
    breakdown_weight: Decimal | None = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)

    downtime_weight: Decimal | None = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)
    max_downtime_hours: Decimal | None = Field(default=None, gt=0, max_digits=10, decimal_places=2)

    @model_validator(mode="after")
    def validate_weights(self):
        weights = [getattr(self, key) for key in WEIGHT_FIELDS]
        if all(value is not None for value in weights[:4]) and weights[4] is None:
            self.downtime_weight = Decimal(0)
            weights[4] = Decimal(0)
        if any(value is not None for value in weights) and (any(value is None for value in weights) or sum(weights) != 100):
            raise ValueError("Provide all five weights totaling 100%.")
        return self


def targets_for(db, category):
    row = db.get(ScoreTarget, category)
    if row is None:
        return {k: Decimal(v) for k, v in DEFAULT_TARGETS[category].items()} | {k: Decimal(0 if k == "downtime_weight" else 25) for k in WEIGHT_FIELDS} | {"max_downtime_hours": Decimal(24), "configured": False}
    return {
        "fuel_km_per_litre": row.fuel_km_per_litre,
        "service_adherence_pct": row.service_adherence_pct,
        "max_cost_per_km": row.max_cost_per_km,
        "max_breakdowns_per_1000km": row.max_breakdowns_per_1000km,
        "max_downtime_hours": row.max_downtime_hours,
        **{key: getattr(row, key) for key in WEIGHT_FIELDS},
        "configured": True,
    }


@router.get("/score-targets")
def list_targets(db: DatabaseSession, user: OperationsUser):
    staff(user)
    return {c: targets_for(db, c) for c in DEFAULT_TARGETS}


@router.put("/score-targets")
def set_targets(data: TargetBody, db: DatabaseSession, user: OperationsUser):
    staff(user, manager=True)
    row = db.get(ScoreTarget, data.category, with_for_update=True)
    if row is None:
        row = ScoreTarget(category=data.category)
        db.add(row)
    for key, value in data.model_dump(exclude={"category"}, exclude_none=True).items():
        setattr(row, key, value)
    row.updated_by = user.id
    db.flush()
    record_change(db, db.info.get("actor_id"), "score_targets.updated", row.__tablename__, row.category)
    _commit(db)
    return targets_for(db, data.category)


def _part(value, target, score, unit, why=None):
    if value is None:
        return {"status": "insufficient_data", "reason": why, "target": float(target), "unit": unit,
                "value": None, "score": None}
    return {"status": "scored", "value": round(float(value), 2), "target": float(target), "unit": unit,
            "score": round(max(0.0, min(100.0, float(score))), 1), "reason": None}


def vehicle_score(db, vehicle: Vehicle, start_at: datetime, end_at: datetime) -> dict:
    t = targets_for(db, vehicle.category)
    costs = db.execute(
        select(VehicleCost, Expense).join(Expense, Expense.id == VehicleCost.expense_id)
        .where(VehicleCost.vehicle_id == vehicle.id, Expense.category != "fine")
        .order_by(Expense.incurred_at, VehicleCost.id)
    ).all()
    in_period = [(c, e) for c, e in costs if start_at <= _aware(e.incurred_at) < end_at]

    # Fuel: full-tank method over odometer readings; the first fill only anchors the distance.
    fills = sorted(
        ((c.odometer, c.litres) for c, e in in_period
         if e.category == "fuel" and c.litres and c.odometer is not None),
        key=lambda f: f[0],
    )
    kmpl = None
    why_fuel = "Needs at least two fuel fills with odometer readings in the period."
    if len(fills) >= 2 and fills[-1][0] > fills[0][0]:
        kmpl = Decimal(fills[-1][0] - fills[0][0]) / sum((f[1] for f in fills[1:]), Decimal(0))
    fuel = _part(kmpl, t["fuel_km_per_litre"], kmpl and kmpl / t["fuel_km_per_litre"] * 100, "km/l", why_fuel)

    # Service adherence: each elapsed next_due date must be met by a later service on or before it.
    services = [(c, _aware(e.incurred_at).astimezone(IST).date()) for c, e in costs if e.category == "maintenance"]
    horizon = min(end_at.astimezone(IST).date(), _now().astimezone(IST).date())
    due = [(i, c.next_due) for i, (c, _) in enumerate(services)
           if c.next_due and start_at.astimezone(IST).date() <= c.next_due < horizon]
    met = sum(any(done <= d for _, done in services[i + 1:]) for i, d in due)
    adherence = Decimal(met * 100) / len(due) if due else None
    service = _part(adherence, t["service_adherence_pct"],
                    adherence and adherence / t["service_adherence_pct"] * 100, "%",
                    "No service came due in the period.")

    # Distance is only trusted when every usage record in the period has odometer readings.
    km, missing = db.execute(
        select(func.sum(VehicleUse.end_km - VehicleUse.start_km), func.count() - func.count(VehicleUse.end_km))
        .where(VehicleUse.vehicle_id == vehicle.id, VehicleUse.start_at >= start_at, VehicleUse.start_at < end_at)
    ).one()
    km = km if km and km > 0 and not missing else None
    why_km = "Needs driver-log odometer readings for every trip in the period."
    spend = sum((e.amount for _, e in in_period), Decimal(0))
    # Multiple learner bookings can represent a single physical teaching session.
    sessions = db.scalar(select(func.count(func.distinct(func.coalesce(Booking.session_id, Booking.id)))).where(
        Booking.vehicle_id == vehicle.id, Booking.status == "completed",
        Booking.kind.in_(("trial", "practical", "test")),
        Booking.end_at >= start_at, Booking.end_at < end_at,
    ))
    average = (spend / sessions).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if sessions and in_period else None
    per_km = Decimal(spend) / km if km else None
    cost = _part(per_km, t["max_cost_per_km"], per_km is not None and (
        100 if per_km == 0 else t["max_cost_per_km"] / per_km * 100), "INR/km", why_km)

    breakdowns = db.scalar(select(func.count()).select_from(Incident).where(
        Incident.vehicle_id == vehicle.id, Incident.created_at >= start_at, Incident.created_at < end_at)) or 0
    rate = Decimal(breakdowns) * 1000 / km if km else None
    freq = _part(rate, t["max_breakdowns_per_1000km"], rate is not None and (
        100 if rate == 0 else t["max_breakdowns_per_1000km"] / rate * 100), "per 1000 km", why_km)

    incidents = db.scalars(select(Incident).where(
        Incident.vehicle_id == vehicle.id, Incident.created_at < end_at,
        (Incident.resolved_at.is_(None)) | (Incident.resolved_at > start_at),
    )).all()
    cutoff = min(end_at, _now())
    intervals = sorted((max(_aware(i.created_at), start_at),
                        min(_aware(i.resolved_at) if i.resolved_at else cutoff, cutoff)) for i in incidents)
    merged = []
    for start, end in intervals:
        if end <= start:
            continue
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    downtime = sum((end - start).total_seconds() for start, end in merged) / 3600
    downtime_score = _part(downtime, t["max_downtime_hours"],
                           100 if downtime == 0 else float(t["max_downtime_hours"]) / downtime * 100, "hours")
    parts = {"fuel_efficiency": fuel, "service_adherence": service, "cost_per_km": cost,
             "breakdown_frequency": freq, "downtime": downtime_score}
    weights = dict(zip(parts, (float(t[key]) for key in WEIGHT_FIELDS)))
    missing_parts = [k for k, v in parts.items() if weights[k] > 0 and v["status"] != "scored"]
    overall = None if missing_parts else round(sum((v["score"] or 0) * weights[k] for k, v in parts.items()) / 100, 1)
    return {
        "vehicle_id": vehicle.id, "plate": vehicle.plate, "category": vehicle.category,
        "start_at": start_at, "end_at": end_at, "weights": weights, "downtime_hours": round(downtime, 2),
        "status": "insufficient_data" if missing_parts else "scored",
        "distance_km": km, "session_count": sessions,
        "running_cost": spend if in_period else None, "cost_per_session": average,
        "rating": round(overall / 20, 1) if overall is not None else None,
        "score": overall, "insufficient": missing_parts, "components": parts,
    }


@router.get("/scores")
def scores(
    db: DatabaseSession, user: OperationsUser,
    start_at: AwareDatetime | None = None, end_at: AwareDatetime | None = None,
    category: Category | None = None, vehicle_id: int | None = Query(None, gt=0),
):
    staff(user)
    end_at = end_at or _now()
    start_at = start_at or end_at - timedelta(days=90)
    if start_at >= end_at:
        raise HTTPException(422, "Choose an increasing date range.")
    query = select(Vehicle).order_by(Vehicle.category, Vehicle.plate).limit(200)
    if category:
        query = query.where(Vehicle.category == category)
    if vehicle_id:
        query = query.where(Vehicle.id == vehicle_id)
    return [vehicle_score(db, v, start_at, end_at) for v in db.scalars(query)]


# -------------------------------------------------------------- reimbursements
class ReimbursementRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    booking_id: int
    vehicle_id: int
    claimant_id: int
    category: str
    amount: Decimal
    expense_date: date
    description: str
    litres: Decimal | None
    odometer: int | None
    receipt_filename: str
    receipt_sha256: str
    status: str
    decision_reason: str | None
    decided_by: int | None
    decided_at: datetime | None
    expense_id: int | None
    payment_reference: str | None
    reimbursed_at: datetime | None
    created_at: datetime | None


Money = Annotated[Decimal, Form(gt=0, max_digits=12, decimal_places=2)]
Text = Annotated[str, Form(min_length=1, max_length=450)]


def _check_claim(category, litres, expense_date):
    if litres is not None and category != "fuel":
        raise HTTPException(422, "Only fuel claims use litres.")
    if expense_date > _now().astimezone(IST).date():
        raise HTTPException(422, "The expense date cannot be in the future.")


def _reject_duplicate(db, row):
    live = Reimbursement.status != "rejected"
    clash = select(Reimbursement.id).where(
        live, Reimbursement.id != (row.id or 0),
        (Reimbursement.receipt_sha256 == row.receipt_sha256)
        | ((Reimbursement.booking_id == row.booking_id) & (Reimbursement.category == row.category)
           & (Reimbursement.amount == row.amount) & (Reimbursement.expense_date == row.expense_date)),
    )
    if db.scalar(clash.limit(1)):
        raise HTTPException(409, "This receipt or cost has already been claimed.")


@router.post("/reimbursements", response_model=ReimbursementRead, status_code=201)
def claim(
    db: DatabaseSession, user: OperationsUser, receipt: Annotated[UploadFile, File()],
    booking_id: Annotated[int, Form(gt=0)], category: Annotated[ClaimCategory, Form()],
    amount: Money, expense_date: Annotated[date, Form()], description: Text,
    litres: Annotated[Decimal | None, Form(gt=0, max_digits=12, decimal_places=3)] = None,
    odometer: Annotated[int | None, Form(ge=0, le=2147483647)] = None,
):
    _party(user)
    booking = _booking_for(db, user, booking_id)
    if booking.status not in DRIVEN:
        raise HTTPException(422, "Claim against an attended or completed session.")
    _check_claim(category, litres, expense_date)
    name, media_type, content = read_upload(receipt.file, receipt.filename)
    row = Reimbursement(
        booking_id=booking.id, vehicle_id=booking.vehicle_id, claimant_id=user.id, category=category,
        amount=amount, expense_date=expense_date, description=description, litres=litres, odometer=odometer,
        receipt_filename=name, receipt_media_type=media_type, receipt_content=content,
        receipt_sha256=hashlib.sha256(content).hexdigest(), status="pending",
    )
    _reject_duplicate(db, row)
    db.add(row)
    try:
        db.flush()
        _audit(db, "reimbursement.claimed", row)
    except IntegrityError as exc:  # concurrent twin claim won the unique index
        db.rollback()
        raise HTTPException(409, "This receipt or cost has already been claimed.") from exc
    _commit(db)
    return row


@router.get("/reimbursements", response_model=list[ReimbursementRead])
def list_claims(
    db: DatabaseSession, user: OperationsUser, status: str | None = None,
    offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
):
    _party(user)
    query = select(Reimbursement).order_by(Reimbursement.id.desc()).offset(offset).limit(limit)
    if user.role == "instructor":
        query = query.where(Reimbursement.claimant_id == user.id)
    if status:
        query = query.where(Reimbursement.status == status)
    return db.scalars(query).all()


def _claim(db, user, claim_id, *, lock=False):
    row = db.get(Reimbursement, claim_id, with_for_update=lock)
    if row is None or (user.role == "instructor" and row.claimant_id != user.id):
        raise HTTPException(404, "Reimbursement not found.")
    return row


@router.get("/reimbursements/{claim_id}/receipt")
def receipt_file(claim_id: int, db: DatabaseSession, user: OperationsUser):
    _party(user)
    row = _claim(db, user, claim_id)
    return Response(
        row.receipt_content, media_type=row.receipt_media_type,
        headers={"Content-Disposition": f'attachment; filename="{row.receipt_filename}"',
                 "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"},
    )


@router.post("/reimbursements/{claim_id}/resubmit", response_model=ReimbursementRead)
def resubmit(
    claim_id: int, db: DatabaseSession, user: OperationsUser,
    receipt: Annotated[UploadFile | None, File()] = None,
    category: Annotated[ClaimCategory | None, Form()] = None, amount: Annotated[Decimal | None, Form(gt=0, max_digits=12, decimal_places=2)] = None,
    expense_date: Annotated[date | None, Form()] = None, description: Annotated[str | None, Form(min_length=1, max_length=450)] = None,
    litres: Annotated[Decimal | None, Form(gt=0, max_digits=12, decimal_places=3)] = None,
    odometer: Annotated[int | None, Form(ge=0, le=2147483647)] = None,
):
    _party(user)
    row = _claim(db, user, claim_id, lock=True)
    if row.claimant_id != user.id:
        raise HTTPException(403, "Only the claimant can correct this claim.")
    if row.status != "needs_correction":
        raise HTTPException(409, "Only claims returned for correction can be resubmitted.")
    for key, value in dict(category=category, amount=amount, expense_date=expense_date,
                           description=description, litres=litres, odometer=odometer).items():
        if value is not None:
            setattr(row, key, value)
    _check_claim(row.category, row.litres, row.expense_date)
    if row.category != "fuel":
        row.litres = None
    if receipt is not None:
        row.receipt_filename, row.receipt_media_type, row.receipt_content = read_upload(receipt.file, receipt.filename)
        row.receipt_sha256 = hashlib.sha256(row.receipt_content).hexdigest()
    row.status, row.decision_reason = "pending", None
    _reject_duplicate(db, row)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "This receipt or cost has already been claimed.") from exc
    _audit(db, "reimbursement.resubmitted", row)
    _commit(db)
    return row


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    reason: str = Field(min_length=3, max_length=450)


def _decidable(db, user, claim_id):
    staff(user, manager=True)
    row = _claim(db, user, claim_id, lock=True)
    if row.claimant_id == user.id:
        raise HTTPException(403, "A claim cannot be decided by its claimant.")
    if row.status != "pending":
        raise HTTPException(409, f"This claim is already {row.status.replace('_', ' ')}.")
    row.decided_by, row.decided_at = user.id, _now()
    return row


@router.post("/reimbursements/{claim_id}/approve", response_model=ReimbursementRead)
def approve(claim_id: int, db: DatabaseSession, user: OperationsUser):
    row = _decidable(db, user, claim_id)
    vehicle = _locked(db, Vehicle, row.vehicle_id)
    extra = {"reference": f"reimbursement-{row.id}", "odometer": row.odometer}
    if row.litres:
        extra |= {"litres": row.litres, "unit_price": (row.amount / row.litres).quantize(Decimal("0.01"), ROUND_HALF_UP)}
    incurred = datetime.combine(row.expense_date, time(), IST)
    # One Expense per claim: the unique FK plus the pending-status guard above prevent a second.
    cost = _expense(db, user, vehicle, "fuel" if row.category == "fuel" else "other", row.amount,
                    f"Reimbursement #{row.id} ({row.category}): {row.description}", incurred, **extra)
    row.expense_id, row.status, row.decision_reason = cost.expense_id, "approved", None
    _audit(db, "reimbursement.approved", row)
    _commit(db)
    return row


@router.post("/reimbursements/{claim_id}/reject", response_model=ReimbursementRead)
def reject(claim_id: int, data: Decision, db: DatabaseSession, user: OperationsUser):
    row = _decidable(db, user, claim_id)
    row.status, row.decision_reason = "rejected", data.reason
    _audit(db, "reimbursement.rejected", row)
    _commit(db)
    return row


@router.post("/reimbursements/{claim_id}/request-correction", response_model=ReimbursementRead)
def request_correction(claim_id: int, data: Decision, db: DatabaseSession, user: OperationsUser):
    row = _decidable(db, user, claim_id)
    row.status, row.decision_reason = "needs_correction", data.reason
    _audit(db, "reimbursement.correction_requested", row)
    _commit(db)
    return row


class Payment(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    payment_reference: str = Field(min_length=1, max_length=200)


@router.post("/reimbursements/{claim_id}/reimburse", response_model=ReimbursementRead)
def reimburse(claim_id: int, data: Payment, db: DatabaseSession, user: OperationsUser):
    staff(user, manager=True)
    row = _claim(db, user, claim_id, lock=True)
    if row.status != "approved":
        raise HTTPException(409, "Only approved claims can be reimbursed.")
    row.status, row.payment_reference, row.reimbursed_at = "reimbursed", data.payment_reference, _now()
    _audit(db, "reimbursement.paid", row)
    _commit(db)
    return row


# --------------------------------------------------------------- driving turns
class TurnStart(BaseModel):
    model_config = ConfigDict(extra="forbid")
    booking_id: int = Field(gt=0)
    role: Literal["student", "instructor"]
    started_at: AwareDatetime | None = None


class TurnEnd(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ended_at: AwareDatetime | None = None


class TurnRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    booking_id: int
    vehicle_id: int
    role: str
    started_at: datetime
    ended_at: datetime | None
    actor_id: int


def _stamp(value):
    value = value or _now()
    if value > _now() + timedelta(seconds=60):
        raise HTTPException(422, "A turn cannot be timestamped in the future.")
    return value


@router.post("/turns", response_model=TurnRead, status_code=201)
def start_turn(data: TurnStart, db: DatabaseSession, user: OperationsUser):
    """Start a turn; a running turn by the other person ends at the same instant (handover)."""
    _party(user)
    booking = _booking_for(db, user, data.booking_id, lock=True)
    if booking.status not in ("confirmed", "attended") or (data.role == "student" and not booking.student_id):
        raise HTTPException(409, "This booking cannot take a driving turn.")
    started = _stamp(data.started_at)
    if not _aware(booking.start_at) <= started < _aware(booking.end_at) + timedelta(hours=1):
        raise HTTPException(422, "The turn must fall within the booking window.")
    last = db.scalar(select(DrivingTurn).where(DrivingTurn.booking_id == booking.id)
                     .order_by(DrivingTurn.started_at.desc(), DrivingTurn.id.desc()).limit(1))
    if last is not None:
        if last.ended_at is None and last.role == data.role:
            raise HTTPException(409, "This person's turn is already running.")
        if started <= _aware(last.started_at) or (last.ended_at and started < _aware(last.ended_at)):
            raise HTTPException(409, "A turn cannot start before the previous turn finished.")
        if last.ended_at is None:
            last.ended_at = started
    row = DrivingTurn(booking_id=booking.id, vehicle_id=booking.vehicle_id, role=data.role,
                      started_at=started, actor_id=user.id)
    db.add(row)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "A turn is already running for this booking.") from exc
    _audit(db, "turn.started", row)
    _commit(db)
    return row


@router.post("/turns/{turn_id}/end", response_model=TurnRead)
def end_turn(turn_id: int, data: TurnEnd, db: DatabaseSession, user: OperationsUser):
    _party(user)
    row = _locked(db, DrivingTurn, turn_id)
    _booking_for(db, user, row.booking_id)
    if row.ended_at is not None:
        raise HTTPException(409, "This turn has already ended.")
    ended = _stamp(data.ended_at)
    if ended <= _aware(row.started_at):
        raise HTTPException(422, "A turn must end after it started.")
    row.ended_at = ended
    _audit(db, "turn.ended", row)
    _commit(db)
    return row


@router.get("/turns", response_model=list[TurnRead])
def list_turns(db: DatabaseSession, user: OperationsUser, booking_id: int = Query(gt=0)):
    _party(user)
    _booking_for(db, user, booking_id)
    return db.scalars(select(DrivingTurn).where(DrivingTurn.booking_id == booking_id)
                      .order_by(DrivingTurn.started_at)).all()


@router.get("/fines/{fine_id}/attribution")
def attribute_fine(fine_id: int, db: DatabaseSession, user: OperationsUser):
    """Suggest who was driving at the violation time; never decides responsibility itself."""
    staff(user)
    fine = db.get(Fine, fine_id)
    if fine is None:
        raise HTTPException(404, "Fine not found.")
    at = _aware(fine.violation_at)
    turns = db.scalars(select(DrivingTurn).where(
        DrivingTurn.vehicle_id == fine.vehicle_id,
        DrivingTurn.started_at <= at + BOUNDARY,
    )).all()

    def end_of(t):
        return _aware(t.ended_at) if t.ended_at else None

    inside, near = [], []
    for t in turns:
        s, e = _aware(t.started_at), end_of(t)
        if s <= at and (e is None or at < e):
            inside.append(t)
            if abs(at - s) <= BOUNDARY or (e and abs(e - at) <= BOUNDARY):
                near.append(t)
        elif abs(at - s) <= BOUNDARY or (e and abs(at - e) <= BOUNDARY):
            near.append(t)

    def who(t):
        b = db.get(Booking, t.booking_id)
        return {"turn_id": t.id, "booking_id": t.booking_id, "role": t.role,
                "student_id": b.student_id if t.role == "student" else None,
                "instructor_id": b.instructor_id if t.role == "instructor" else None,
                "started_at": t.started_at, "ended_at": t.ended_at}

    if len(inside) == 1 and not near:
        return {"status": "attributed", "candidates": [who(inside[0])],
                "note": "One timestamped turn covers the violation; staff must still record the decision."}
    if inside or near:
        reason = ("Several turns overlap the violation." if len(inside) > 1 else
                  "The violation is within two minutes of a handover, so the clocks cannot separate the drivers.")
        return {"status": "uncertain", "candidates": [who(t) for t in {t.id: t for t in inside + near}.values()],
                "note": reason}
    sessions = db.scalars(select(Booking).where(
        Booking.vehicle_id == fine.vehicle_id, Booking.start_at <= at, Booking.end_at > at,
        Booking.status.not_in(("cancelled", "no_show")), Booking.kind != "maintenance")).all()
    if sessions:
        return {"status": "uncertain", "note": "A session covers the time but no driving turn was recorded.",
                "candidates": [{"booking_id": b.id, "student_id": b.student_id, "instructor_id": b.instructor_id}
                               for b in sessions]}
    return {"status": "no_evidence", "candidates": [], "note": "No turn or booking covers the violation time."}
