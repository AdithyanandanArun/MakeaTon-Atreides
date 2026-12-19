from datetime import datetime, time

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, JSON, String, Time, func
from sqlalchemy.orm import Mapped, mapped_column
from app.db.base import Base


class Instructor(Base):
    __tablename__ = "instructors"
    id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id"), primary_key=True)
    qualifications: Mapped[str]
    categories: Mapped[list[str]] = mapped_column(JSON)
    weekdays: Mapped[list[int]] = mapped_column(JSON)
    opens: Mapped[str]
    closes: Mapped[str]
    leave: Mapped[list[str]] = mapped_column(JSON)
    active: Mapped[bool]


class Allocation(Base):
    __tablename__ = "allocations"
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"), primary_key=True)
    instructor_id: Mapped[int] = mapped_column(ForeignKey("instructors.id"))


class InstructorShift(Base):
    """One recurring weekly availability window for an instructor."""

    __tablename__ = "instructor_shifts"
    __table_args__ = (
        CheckConstraint("weekday BETWEEN 0 AND 6", name="valid_weekday"),
        CheckConstraint("closes > opens", name="valid_window"),
        Index("ix_instructor_shifts_lookup", "instructor_id", "weekday", "active"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    instructor_id: Mapped[int] = mapped_column(
        ForeignKey("instructors.id", ondelete="CASCADE"), nullable=False
    )
    weekday: Mapped[int] = mapped_column(Integer, nullable=False)
    opens: Mapped[time] = mapped_column(Time, nullable=False)
    closes: Mapped[time] = mapped_column(Time, nullable=False)
    category: Mapped[str | None] = mapped_column(String(20), nullable=True)
    active: Mapped[bool] = mapped_column(default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class InstructorAvailabilityBlock(Base):
    """A one-off instructor absence/block, including partial-day time off."""

    __tablename__ = "instructor_availability_blocks"
    __table_args__ = (
        CheckConstraint("end_at > start_at", name="valid_time_range"),
        Index("ix_instructor_blocks_interval", "instructor_id", "start_at", "end_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    instructor_id: Mapped[int] = mapped_column(
        ForeignKey("instructors.id", ondelete="CASCADE"), nullable=False
    )
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(240), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
