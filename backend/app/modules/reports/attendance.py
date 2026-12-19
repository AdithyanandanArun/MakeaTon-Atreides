"""Attendance details attached to staff time entries."""
from datetime import datetime
from sqlalchemy import DateTime, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from app.db.base import Base


class AttendanceSchedule(Base):
    __tablename__ = "attendance_schedules"
    id: Mapped[int] = mapped_column(primary_key=True)
    entry_id: Mapped[int] = mapped_column(ForeignKey("payroll_staff_time_entries.id", ondelete="CASCADE"), unique=True)
    expected_in_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expected_out_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AttendanceBreak(Base):
    __tablename__ = "attendance_breaks"
    id: Mapped[int] = mapped_column(primary_key=True)
    entry_id: Mapped[int] = mapped_column(ForeignKey("payroll_staff_time_entries.id", ondelete="CASCADE"))
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
