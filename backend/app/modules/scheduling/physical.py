"""Physical resource reservations; booking rows represent individual turns."""
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, Integer, text
from sqlalchemy.dialects.postgresql import ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class PhysicalReservation(Base):
    __tablename__ = "physical_reservations"
    __table_args__ = (
        CheckConstraint("end_at > start_at", name="valid_time_range"),
        CheckConstraint("capacity > 0 AND turn_minutes > 0 AND turnaround_minutes >= 0", name="valid_capacity"),
        ExcludeConstraint(("instructor_id", "="), (text("tstzrange(start_at, end_at, '[)')"), "&&"),
                          where=text("active AND instructor_id IS NOT NULL"), using="gist",
                          name="excl_physical_instructor_time").ddl_if(dialect="postgresql"),
        ExcludeConstraint(("vehicle_id", "="), (text("tstzrange(start_at, end_at, '[)')"), "&&"),
                          where=text("active"), using="gist",
                          name="excl_physical_vehicle_time").ddl_if(dialect="postgresql"),
    )
    session_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    instructor_id: Mapped[int | None] = mapped_column(Integer)
    vehicle_id: Mapped[int] = mapped_column(Integer, nullable=False)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    teaching_start_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    capacity: Mapped[int] = mapped_column(Integer, nullable=False)
    turn_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    turnaround_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
