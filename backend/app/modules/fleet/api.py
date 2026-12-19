"""Manage the fleet and reserve vehicles for maintenance and driving tests."""

from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.contracts import Page
from app.api.dependencies import DatabaseSession, OperationsUser, staff
from app.core.pagination import Pagination
from app.modules.identity.models import OperationsAccount
from app.modules.scheduling.models import Booking

from .models import Incident, Vehicle
from .operations import router as operations_router
from .plus import router as plus_router
from .profile import ReportedStats, VehicleProfile, profile_fields
from .service import eligible_vehicle

router = APIRouter(prefix="/fleet", tags=["fleet"])
router.include_router(operations_router)
router.include_router(plus_router)

Category = Literal["two_wheeler", "four_wheeler"]
Plate = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, to_upper=True, min_length=2, max_length=32
    ),
]
ActiveReservation = Booking.status.not_in(("cancelled", "no_show"))


class VehicleCreate(VehicleProfile):
    """Fields required to add a vehicle to the operational fleet."""

    model_config = ConfigDict(extra="forbid")

    category: Category
    plate: Plate
    model: str | None = Field(None, max_length=100)
    dual_control: bool | None = None


class VehicleUpdate(VehicleProfile):
    """Fields that staff can update without replacing the vehicle record."""

    model_config = ConfigDict(extra="forbid")

    category: Category | None = None
    active: bool | None = None
    plate: Plate | None = None
    model: str | None = Field(None, max_length=100)
    dual_control: bool | None = None


class VehicleRead(BaseModel):
    """Public representation of a vehicle."""

    photo_version: str | None = None
    reported_stats: ReportedStats | None = None

    model_config = ConfigDict(from_attributes=True)

    id: int
    category: Category
    active: bool
    plate: str
    model: str | None = None
    dual_control: bool | None = None


class FleetReservationCreate(BaseModel):
    """Create a maintenance block or a driving-test vehicle reservation."""

    model_config = ConfigDict(extra="forbid")

    vehicle_id: int = Field(gt=0)
    kind: Literal["maintenance", "test"]
    start_at: AwareDatetime
    end_at: AwareDatetime
    student_id: int | None = Field(default=None, gt=0)
    instructor_id: int | None = Field(default=None, gt=0)
    route_id: int | None = Field(default=None, gt=0)
    pickup: str | None = Field(default=None, max_length=250)
    dropoff: str | None = Field(default=None, max_length=250)

    @model_validator(mode="after")
    def check_interval(self) -> "FleetReservationCreate":
        if self.end_at <= self.start_at:
            raise ValueError("end_at must be later than start_at")
        return self


class BookingRead(BaseModel):
    """Representation of a fleet-created scheduling booking."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    student_id: int | None
    instructor_id: int | None
    vehicle_id: int
    route_id: int | None
    category: Category
    start_at: datetime
    end_at: datetime
    status: str
    kind: str
    pickup: str | None
    dropoff: str | None


def _has_vehicle_conflict(
    db: DatabaseSession, vehicle_id: int, start_at, end_at
) -> bool:
    """Check all lesson, test and maintenance bookings for an interval overlap."""
    conflict = select(Booking.id).where(
        Booking.vehicle_id == vehicle_id,
        ActiveReservation,
        Booking.start_at < end_at,
        Booking.end_at > start_at,
    )
    return db.scalar(conflict.limit(1)) is not None


def require_fleet_access(user: OperationsAccount) -> None:
    if user.role != "instructor":
        staff(user)


@router.get("/vehicles", response_model=Page[VehicleRead])
def list_vehicles(
    db: DatabaseSession,
    user: OperationsUser,
    pagination: Annotated[Pagination, Depends()],
) -> Page[VehicleRead]:
    """List fleet records, hiding inactive vehicles from non-staff accounts."""
    query = select(Vehicle)
    count_query = select(func.count()).select_from(Vehicle)
    if user.role not in ("manager", "staff", "instructor"):
        query = query.where(Vehicle.active.is_(True))
        count_query = count_query.where(Vehicle.active.is_(True))
    total = db.scalar(count_query) or 0
    vehicles = db.scalars(
        query.order_by(Vehicle.id).offset(pagination.offset).limit(pagination.page_size)
    ).all()
    return Page(
        items=vehicles,
        page=pagination.page,
        page_size=pagination.page_size,
        total=total,
    )


@router.get("/bookings", response_model=Page[BookingRead])
def list_fleet_bookings(
    db: DatabaseSession,
    user: OperationsUser,
    pagination: Annotated[Pagination, Depends()],
    kind: Literal["maintenance", "test"] | None = None,
    vehicle_id: int | None = Query(default=None, gt=0),
) -> Page[BookingRead]:
    """List maintenance and test reservations for the fleet calendar."""
    require_fleet_access(user)
    query = select(Booking).where(Booking.kind.in_(("maintenance", "test")))
    count_query = (
        select(func.count())
        .select_from(Booking)
        .where(Booking.kind.in_(("maintenance", "test")))
    )
    if user.role == "instructor":
        visible = (Booking.kind == "maintenance") | (Booking.instructor_id == user.id)
        query = query.where(visible)
        count_query = count_query.where(visible)
    if kind is not None:
        query = query.where(Booking.kind == kind)
        count_query = count_query.where(Booking.kind == kind)
    if vehicle_id is not None:
        query = query.where(Booking.vehicle_id == vehicle_id)
        count_query = count_query.where(Booking.vehicle_id == vehicle_id)
    total = db.scalar(count_query) or 0
    bookings = db.scalars(
        query.order_by(Booking.start_at.desc(), Booking.id.desc())
        .offset(pagination.offset)
        .limit(pagination.page_size)
    ).all()
    return Page(
        items=bookings,
        page=pagination.page,
        page_size=pagination.page_size,
        total=total,
    )


@router.post(
    "/vehicles",
    response_model=VehicleRead,
    response_model_exclude_none=True,
    status_code=201,
)
def create_vehicle(
    payload: VehicleCreate, db: DatabaseSession, user: OperationsUser
) -> Vehicle:
    """Register a vehicle; staff and managers own fleet administration."""
    staff(user)
    vehicle = Vehicle(**profile_fields(payload, user))
    db.add(vehicle)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "A vehicle with this plate already exists.") from exc
    db.refresh(vehicle)
    return vehicle


@router.get("/vehicles/{vehicle_id}/photo", response_class=Response)
def vehicle_photo(vehicle_id: int, db: DatabaseSession, user: OperationsUser):
    require_fleet_access(user)
    photo = db.scalar(select(Vehicle.photo).where(Vehicle.id == vehicle_id))
    if not photo:
        raise HTTPException(404, "Vehicle photo unavailable.")
    return Response(photo, media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})


@router.patch("/vehicles/{vehicle_id}", response_model=VehicleRead)
def update_vehicle(
    vehicle_id: int, payload: VehicleUpdate, db: DatabaseSession, user: OperationsUser
) -> Vehicle:
    """Edit vehicle classification, registration plate or active availability."""
    staff(user)
    vehicle = db.get(Vehicle, vehicle_id, with_for_update=True)
    if vehicle is None:
        raise HTTPException(404, "Vehicle not found.")
    if payload.active and db.scalar(
        select(Incident.id).filter_by(vehicle_id=vehicle_id, resolved_at=None)
    ):
        raise HTTPException(409, "A manager must close the incident before release.")
    if (
        (payload.category and payload.category != vehicle.category)
        or payload.active is False
        or payload.dual_control is False
    ):
        from .service import affected_query

        if db.scalar(affected_query(vehicle_id).limit(1)):
            raise HTTPException(
                409, "Reallocate upcoming reservations or report a breakdown first."
            )
    for field, value in profile_fields(payload, user).items():
        if value is not None or field in {"photo", "photo_version", "reported_stats"}:
            setattr(vehicle, field, value)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "A vehicle with this plate already exists.") from exc
    db.refresh(vehicle)
    return vehicle


@router.get("/availability", response_model=list[VehicleRead])
def vehicle_availability(
    db: DatabaseSession,
    user: OperationsUser,
    start_at: AwareDatetime | None = None,
    end_at: AwareDatetime | None = None,
    category: Category | None = None,
) -> list[Vehicle]:
    """Return active vehicles not already booked for an optional time window."""
    if (start_at is None) != (end_at is None):
        raise HTTPException(422, "Provide both start_at and end_at.")
    if start_at is not None and end_at <= start_at:
        raise HTTPException(422, "end_at must be later than start_at.")

    query = select(Vehicle).where(eligible_vehicle(end_at or datetime.now(UTC)))
    if category is not None:
        query = query.where(Vehicle.category == category)
    if start_at is not None:
        conflicts = select(Booking.id).where(
            Booking.vehicle_id == Vehicle.id,
            ActiveReservation,
            Booking.start_at < end_at,
            Booking.end_at > start_at,
        )
        query = query.where(~conflicts.exists())
    return db.scalars(query.order_by(Vehicle.category, Vehicle.plate)).all()


@router.post("/bookings", response_model=BookingRead, status_code=201)
def reserve_vehicle(
    payload: FleetReservationCreate, db: DatabaseSession, user: OperationsUser
) -> Booking:
    """Insert a test or maintenance reservation into the shared booking ledger."""
    require_fleet_access(user)
    if user.role == "instructor" and payload.kind != "maintenance":
        raise HTTPException(403, "Only school staff can reserve a vehicle for a test.")
    # Lock the vehicle row while checking and inserting so parallel fleet requests
    # for the same vehicle serialize on PostgreSQL.
    vehicle = db.scalar(
        select(Vehicle).where(Vehicle.id == payload.vehicle_id).with_for_update()
    )
    if vehicle is None:
        raise HTTPException(404, "Vehicle not found.")
    if payload.kind == "test" and payload.student_id is not None:
        from app.modules.scheduling.schemas import BookingCreate
        from app.modules.scheduling.service import create_booking

        booking = create_booking(
            db, user, BookingCreate(**payload.model_dump(), category=vehicle.category)
        )
        db.commit()
        return booking
    if payload.kind == "test" and not db.scalar(
        select(Vehicle.id).where(
            Vehicle.id == vehicle.id, eligible_vehicle(payload.end_at)
        )
    ):
        raise HTTPException(
            409, "Vehicle is unavailable or its required documents have expired."
        )
    if not vehicle.active:
        raise HTTPException(409, "Inactive vehicles cannot be reserved.")
    if _has_vehicle_conflict(db, vehicle.id, payload.start_at, payload.end_at):
        raise HTTPException(409, "The vehicle is already reserved during this time.")

    booking = Booking(
        student_id=payload.student_id,
        instructor_id=payload.instructor_id,
        vehicle_id=vehicle.id,
        route_id=payload.route_id,
        category=vehicle.category,
        start_at=payload.start_at,
        end_at=payload.end_at,
        status="confirmed",
        kind=payload.kind,
        pickup=payload.pickup,
        dropoff=payload.dropoff,
    )
    db.add(booking)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            409, "The reservation conflicts with existing fleet data."
        ) from exc
    db.refresh(booking)
    return booking
