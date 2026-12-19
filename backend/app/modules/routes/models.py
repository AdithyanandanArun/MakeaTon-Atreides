from datetime import datetime
from sqlalchemy import JSON, DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column
from app.db.base import Base


class Route(Base):
    __tablename__ = "routes"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    categories: Mapped[list[str]] = mapped_column(JSON)
    pickups: Mapped[list[str]] = mapped_column(JSON)
    dropoffs: Mapped[list[str]] = mapped_column(JSON)
    checkpoints: Mapped[list[str]] = mapped_column(JSON)
    distance_km: Mapped[float]
    duration_minutes: Mapped[int]
    difficulty: Mapped[str]
    active: Mapped[bool]
    stops: Mapped[list[dict] | None] = mapped_column(JSON, nullable=True)


class HomeStopRequest(Base):
    """A private home-service request tied to one existing lesson."""
    __tablename__ = "route_home_requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.id"), index=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"), index=True)
    kind: Mapped[str] = mapped_column(String(10))
    address: Mapped[str] = mapped_column(String(500))
    latitude: Mapped[float | None]
    longitude: Mapped[float | None]
    status: Mapped[str] = mapped_column(String(10), default="pending")
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("operations_accounts.id"))
    review_note: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    reviewed_context: Mapped[dict | None] = mapped_column(JSON, nullable=True)
