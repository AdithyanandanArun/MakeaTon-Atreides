"""Staff-only vehicle documents and running history."""

from datetime import date, datetime
from typing import Literal
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import ForeignKey, DateTime, func, select
from sqlalchemy.orm import Mapped, mapped_column
from app.api.dependencies import DatabaseSession, CurrentUser, staff
from app.db.base import Base
from .models import Vehicle

router = APIRouter(prefix="/fleet/logs")


class VehicleLog(Base):
    __tablename__ = "vehicle_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id"), index=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    kind: Mapped[str]
    details: Mapped[str]
    expires: Mapped[date | None]
    odometer: Mapped[int | None]
    litres: Mapped[float | None]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


