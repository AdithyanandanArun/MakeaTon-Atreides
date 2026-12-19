from typing import Literal, Annotated
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StringConstraints, model_validator
from sqlalchemy import select, update
from app.integrations.maps import google_directions_url
from app.api.dependencies import DatabaseSession, OperationsUser, staff
from .models import Route, HomeStopRequest
from app.modules.scheduling.models import Booking
from .service import nearby_stops, booking_context, home_approval_current, revoke_home_approvals_for_booking

router = APIRouter(prefix="/routes")
Category = Literal["two_wheeler", "four_wheeler"]
Point = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Stop(BaseModel):
    name: Point
    latitude: float = Field(ge=-90, le=90, allow_inf_nan=False)
    longitude: float = Field(ge=-180, le=180, allow_inf_nan=False)


class Itinerary(BaseModel):
    name: Point
    categories: list[Category] = Field(min_length=1)
    pickups: list[Point] = Field(min_length=1)
    dropoffs: list[Point] = Field(min_length=1)
    checkpoints: list[Point] = []
    distance_km: float = Field(gt=0, allow_inf_nan=False)
    duration_minutes: int = Field(gt=0)
    difficulty: Literal["beginner", "intermediate", "advanced"]
    active: bool = True
    stops: list[Stop] | None = None


@router.get("")
def routes(db: DatabaseSession, user: OperationsUser):
    query = select(Route).order_by(Route.id)
    return db.scalars(
        query if user.role in ("manager", "staff", "instructor") else query.where(Route.active)
    ).all()


@router.get("/{route_id}/directions")
def directions(
    route_id: int,
    pickup: str,
    dropoff: str,
    db: DatabaseSession,
    user: OperationsUser,
):
    route = db.get(Route, route_id)
    if not route or not route.active:
        raise HTTPException(404, "Active route not found.")
    if pickup not in route.pickups or dropoff not in route.dropoffs:
        raise HTTPException(422, "Choose pickup and drop-off stops from this route.")
    return {
        "route_id": route.id,
        "route_name": route.name,
        "pickup": pickup,
        "dropoff": dropoff,
        "waypoints": route.checkpoints,
        "directions_url": google_directions_url(pickup, dropoff, route.checkpoints),
    }


@router.post("")
@router.put("/{route_id}")
def save(
    data: Itinerary, db: DatabaseSession, user: OperationsUser, route_id: int | None = None
):
    if user.role != "instructor":
        staff(user)
    route = Route() if route_id is None else db.get(Route, route_id)
    if not route:
        raise HTTPException(404, "Unknown route")
    for field, value in data.model_dump().items():
        setattr(route, field, value)
    db.add(route)
    db.commit()
    return route


class HomeRequestInput(BaseModel):
    booking_id: int
    kind: Literal["pickup", "dropoff"]
    address: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)]
    latitude: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    longitude: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)

    @model_validator(mode="after")
    def paired_coordinates(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Provide both coordinates or neither.")
        return self


class ReviewInput(BaseModel):
    status: Literal["approved", "rejected"]
    note: str | None = Field(default=None, max_length=500)
    reviewed_context: dict | None = None


def can_view_home(user, booking):
    return user.role in ("manager", "staff") or (user.role == "student" and booking.student_id == user.id) or (user.role == "instructor" and booking.instructor_id == user.id)


def home_record(item, booking):
    return {"id": item.id, "booking_id": item.booking_id, "student_id": item.student_id,
            "kind": item.kind, "address": item.address, "latitude": item.latitude,
            "longitude": item.longitude, "status": item.status, "reviewed_by": item.reviewed_by,
            "review_note": item.review_note, "created_at": item.created_at,
            "start_at": booking.start_at, "end_at": booking.end_at,
            "instructor_id": booking.instructor_id, "vehicle_id": booking.vehicle_id,
            "route_id": booking.route_id, "booking_status": booking.status,
            "review_context": booking_context(booking),
            "approval_current": home_approval_current(item, booking) if item.status == "approved" else False}


@router.get("/discovery/nearby")
def suggestions(db: DatabaseSession, user: OperationsUser, latitude: float | None = None, longitude: float | None = None, address: str | None = None, category: Category | None = None):
    if (latitude is None) != (longitude is None) or (latitude is not None and not (-90 <= latitude <= 90 and -180 <= longitude <= 180)):
        raise HTTPException(422, "Provide valid latitude and longitude together.")
    routes = db.scalars(select(Route).where(Route.active)).all()
    return nearby_stops(routes, latitude=latitude, longitude=longitude, address=address, category=category)


@router.post("/home-requests")
def create_home_request(data: HomeRequestInput, db: DatabaseSession, user: OperationsUser):
    booking = db.get(Booking, data.booking_id)
    if not booking or user.role != "student" or booking.student_id != user.id:
        raise HTTPException(404, "Lesson not found.")
    if not editable_booking(booking):
        raise HTTPException(422, "The lesson is not active.")
    item = HomeStopRequest(**data.model_dump(), student_id=user.id, status="pending")
    db.add(item)
    db.commit()
    db.refresh(item)
    return home_record(item, booking)


@router.get("/home-requests")
def list_home_requests(db: DatabaseSession, user: OperationsUser):
    query = select(HomeStopRequest, Booking).join(Booking, HomeStopRequest.booking_id == Booking.id)
    if user.role == "student":
        query = query.where(Booking.student_id == user.id, HomeStopRequest.student_id == user.id)
    elif user.role == "instructor":
        query = query.where(Booking.instructor_id == user.id, Booking.student_id == HomeStopRequest.student_id)
    elif user.role not in ("manager", "staff"):
        raise HTTPException(403, "Insufficient permissions.")
    return [home_record(item, booking) for item, booking in db.execute(query.order_by(Booking.start_at, HomeStopRequest.id))]


@router.put("/home-requests/{request_id}/review")
def review_home_request(request_id: int, data: ReviewInput, db: DatabaseSession, user: OperationsUser):
    staff(user)
    item = db.get(HomeStopRequest, request_id)
    if not item:
        raise HTTPException(404, "Request not found.")
    booking = db.scalar(select(Booking).where(Booking.id == item.booking_id).with_for_update())
    if not booking or not editable_booking(booking) or booking.student_id != item.student_id:
        raise HTTPException(409, "This lesson can no longer be reviewed.")
    if item.status != "pending":
        raise HTTPException(409, "Request already reviewed.")
    if data.status == "approved" and data.reviewed_context != booking_context(booking):
        raise HTTPException(409, "Lesson details changed or were not confirmed. Refresh and review the timetable.")
    if data.status == "approved":
        existing = db.scalar(select(HomeStopRequest.id).where(HomeStopRequest.booking_id == booking.id,
            HomeStopRequest.kind == item.kind, HomeStopRequest.status == "approved", HomeStopRequest.id != item.id))
        if existing:
            raise HTTPException(409, "Revoke the existing home approval before approving another.")
    context = booking_context(booking)
    context["original_stop"] = getattr(booking, item.kind)
    result = db.execute(update(HomeStopRequest).where(HomeStopRequest.id == request_id,
        HomeStopRequest.status == "pending").values(status=data.status, review_note=data.note,
        reviewed_by=user.id, reviewed_context=context if data.status == "approved" else None),
        execution_options={"synchronize_session": False})
    if result.rowcount != 1:
        raise HTTPException(409, "Request already reviewed.")
    if data.status == "approved":
        setattr(booking, item.kind, item.address)
    db.commit()
    db.refresh(item)
    return home_record(item, booking)


def editable_booking(booking):
    from datetime import datetime, timezone
    start = booking.start_at
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    return booking.status == "confirmed" and start > datetime.now(timezone.utc)


@router.put("/home-requests/{request_id}/revoke")
def revoke_home_request(request_id: int, db: DatabaseSession, user: OperationsUser):
    staff(user)
    item = db.get(HomeStopRequest, request_id)
    if not item:
        raise HTTPException(404, "Request not found.")
    booking = db.scalar(select(Booking).where(Booking.id == item.booking_id).with_for_update())
    if not booking or not editable_booking(booking) or item.status != "approved":
        raise HTTPException(409, "This approval cannot be revoked.")
    revoke_home_approvals_for_booking(db, booking)
    db.commit()
    return {"booking_id": booking.id, "status": "revoked"}


@router.get("/home-requests/{request_id}/itinerary")
def home_itinerary(request_id: int, db: DatabaseSession, user: OperationsUser):
    item = db.get(HomeStopRequest, request_id)
    booking = db.get(Booking, item.booking_id) if item else None
    if not booking or not can_view_home(user, booking) or (user.role in ("student", "instructor") and item.student_id != booking.student_id):
        raise HTTPException(404, "Request not found.")
    if item.status != "approved" or not home_approval_current(item, booking):
        raise HTTPException(409, "This home approval requires review.")
    route = db.get(Route, booking.route_id) if booking.route_id else None
    waypoints = route.checkpoints if route else []
    return {"booking_id": booking.id, "pickup": booking.pickup, "dropoff": booking.dropoff,
            "directions_url": google_directions_url(booking.pickup, booking.dropoff, waypoints) if booking.pickup and booking.dropoff else None}
