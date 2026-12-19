from typing import Literal, Annotated
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import select
from app.api.dependencies import DatabaseSession, OperationsUser, staff
from .models import Route

router = APIRouter(prefix="/routes")
Category = Literal["two_wheeler", "four_wheeler"]
Point = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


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


@router.get("")
def routes(db: DatabaseSession, user: OperationsUser):
    query = select(Route).order_by(Route.id)
    return db.scalars(
        query if user.role in ("manager", "staff", "instructor") else query.where(Route.active)
    ).all()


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
