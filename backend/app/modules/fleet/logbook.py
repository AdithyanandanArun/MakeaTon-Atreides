"""Staff-only vehicle documents and running history."""

from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import DateTime, ForeignKey, func, select
from sqlalchemy.orm import Mapped, mapped_column

from app.api.dependencies import DatabaseSession, OperationsUser
from app.db.base import Base

from .api import require_fleet_access
from .models import Vehicle
from .service import open_incident

router = APIRouter(prefix="/fleet/logs")


class VehicleLog(Base):
    __tablename__ = "vehicle_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id"), index=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id"))
    kind: Mapped[str]
    details: Mapped[str]
    expires: Mapped[date | None]
    odometer: Mapped[int | None]
    litres: Mapped[float | None]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Entry(BaseModel):
    vehicle_id: int
    kind: Literal[
        "transmission",
        "insurance",
        "document",
        "assignment",
        "breakdown",
        "maintenance",
        "fuel",
        "odometer",
    ]
    details: str = Field(min_length=1, max_length=500)
    expires: date | None = None
    odometer: int | None = Field(default=None, ge=0)
    litres: float | None = Field(default=None, gt=0, allow_inf_nan=False)


@router.get("")
def history(db: DatabaseSession, user: OperationsUser):
    require_fleet_access(user)
    return db.scalars(select(VehicleLog).order_by(VehicleLog.id.desc())).all()


@router.post("")
def record(data: Entry, db: DatabaseSession, user: OperationsUser):
    require_fleet_access(user)
    vehicle = db.get(Vehicle, data.vehicle_id, with_for_update=True)
    if not vehicle:
        raise HTTPException(404, "Unknown vehicle.")
    if data.kind == "breakdown":
        open_incident(db, vehicle, user.id, data.details, "major")
    if data.kind == "fuel" and not data.litres:
        raise HTTPException(422, "Enter litres purchased.")
    if data.kind == "odometer" and data.odometer is None:
        raise HTTPException(422, "Enter a reading.")
    if data.odometer is not None:
        previous = db.scalar(
            select(func.max(VehicleLog.odometer)).filter_by(vehicle_id=data.vehicle_id)
        )
        if previous and previous > data.odometer:
            raise HTTPException(422, "Reading is below the last recorded mileage.")
    entry = VehicleLog(**data.model_dump(), actor_id=user.id)
    db.add(entry)
    db.commit()
    return entry
