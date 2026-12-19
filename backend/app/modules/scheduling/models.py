"""Booking, availability, wait-list, and scheduling-event persistence.

Fleet can create ``Booking`` rows directly for ``test`` and ``maintenance``
blocks. Student, instructor, route, pickup, and drop-off are therefore nullable;
vehicle, category, and the time range are required for every reservation.
"""
from datetime import date, datetime, time

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Time,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Booking(Base):
    """A reservation against a vehicle and, when applicable, student/coach."""

    __tablename__ = "bookings"
    __table_args__ = (
        CheckConstraint("end_at > start_at", name="valid_time_range"),
        CheckConstraint(
            "category IN ('two_wheeler', 'four_wheeler')", name="valid_category"
        ),
        CheckConstraint(
            "status IN ('confirmed', 'attended', 'completed', 'cancelled', 'no_show')",
            name="valid_status",
        ),
        CheckConstraint(
            "kind IN ('trial', 'practical', 'test', 'maintenance')", name="valid_kind"
        ),
        CheckConstraint(
            "journey_state IN ('scheduled', 'en_route', 'arrived', 'in_progress', 'completed', 'cancelled', 'no_show')",
            name="valid_journey_state",
        ),
        # Seats of one shared session (same COALESCE(session_id, id)) may overlap on
        # the instructor and vehicle; any other session may not. NULL session_id
        # (fleet blocks, legacy rows) is its own session.
        # The half-open range allows adjacent lessons. btree_gist is enabled in
        # the project's PostgreSQL migration by the migration owner.
        ExcludeConstraint(
            ("student_id", "="),
            (text("tstzrange(start_at, end_at, '[)')"), "&&"),
            where=text("student_id IS NOT NULL AND status IN ('confirmed', 'attended')"),
            using="gist",
            name="excl_bookings_student_time",
        ).ddl_if(dialect="postgresql"),
        ExcludeConstraint(
            ("instructor_id", "="),
            (text("tstzrange(start_at, end_at, '[)')"), "&&"),
            (text("COALESCE(session_id, id)"), "<>"),
            where=text("instructor_id IS NOT NULL AND status IN ('confirmed', 'attended')"),
            using="gist",
            name="excl_bookings_instructor_time",
        ).ddl_if(dialect="postgresql"),
        ExcludeConstraint(
            ("vehicle_id", "="),
            (text("tstzrange(start_at, end_at, '[)')"), "&&"),
            (text("COALESCE(session_id, id)"), "<>"),
            where=text("status IN ('confirmed', 'attended')"),
            using="gist",
            name="excl_bookings_vehicle_time",
        ).ddl_if(dialect="postgresql"),
        Index("ix_bookings_session", "session_id"),
        Index("ix_bookings_student_start", "student_id", "start_at"),
        Index("ix_bookings_instructor_start", "instructor_id", "start_at"),
        Index("ix_bookings_vehicle_start", "vehicle_id", "start_at"),
        Index("ix_bookings_status_start", "status", "start_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("students.id"), nullable=True
    )
    instructor_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("instructors.id"), nullable=True
    )
    vehicle_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("vehicles.id"), nullable=False
    )
    route_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("routes.id"), nullable=True
    )
    # One row is one student seat. Seats share a session via the first seat's id.
    session_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    category: Mapped[str] = mapped_column(String(20), nullable=False)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="confirmed")
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    pickup: Mapped[str | None] = mapped_column(String(240), nullable=True)
    dropoff: Mapped[str | None] = mapped_column(String(240), nullable=True)
    note: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    journey_state: Mapped[str] = mapped_column(
        String(20), nullable=False, default="scheduled", server_default="scheduled"
    )
    actual_teaching_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    actual_teaching_ended_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class SchedulingSettings(Base):
    """Singleton policy row; absence uses safe, documented defaults in service."""

    __tablename__ = "scheduling_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    timezone_name: Mapped[str] = mapped_column(
        String(64), nullable=False, default="Asia/Kolkata"
    )
    trial_duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    practical_duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    test_duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    slot_step_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    booking_horizon_days: Mapped[int] = mapped_column(Integer, nullable=False, default=90)
    minimum_notice_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    cancellation_notice_hours: Mapped[int] = mapped_column(Integer, nullable=False, default=24)
    late_cancellation_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=180)
    max_trial_bookings: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class RecurringSchedule(Base):
    """A weekly school opening window, optionally limited to one category."""

    __tablename__ = "scheduling_recurring_schedules"
    __table_args__ = (
        CheckConstraint("weekday BETWEEN 0 AND 6", name="valid_weekday"),
        CheckConstraint("end_time > start_time", name="valid_window"),
        CheckConstraint(
            "category IS NULL OR category IN ('two_wheeler', 'four_wheeler')",
            name="valid_category",
        ),
        Index("ix_scheduling_recurring_weekday", "weekday", "category", "active"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    weekday: Mapped[int] = mapped_column(Integer, nullable=False)
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    end_time: Mapped[time] = mapped_column(Time, nullable=False)
    category: Mapped[str | None] = mapped_column(String(20), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class WaitlistEntry(Base):
    """A student's request to be notified when a preferred window opens."""

    __tablename__ = "scheduling_waitlist"
    __table_args__ = (
        CheckConstraint(
            "category IN ('two_wheeler', 'four_wheeler')", name="valid_category"
        ),
        CheckConstraint("kind IN ('trial', 'practical')", name="valid_kind"),
        CheckConstraint(
            "status IN ('waiting', 'offered', 'booked', 'cancelled')", name="valid_status"
        ),
        CheckConstraint("date_to >= date_from", name="valid_date_range"),
        Index("ix_scheduling_waitlist_lookup", "status", "category", "date_from"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("students.id"), nullable=False
    )
    category: Mapped[str] = mapped_column(String(20), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    preferred_instructor_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("instructors.id"), nullable=True
    )
    route_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("routes.id"), nullable=True
    )
    pickup: Mapped[str | None] = mapped_column(String(240), nullable=True)
    dropoff: Mapped[str | None] = mapped_column(String(240), nullable=True)
    date_from: Mapped[date] = mapped_column(Date, nullable=False)
    date_to: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="waiting")
    offered_start_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    offered_end_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    offered_vehicle_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("vehicles.id")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class SchedulingEvent(Base):
    """Transactional outbox for booking/lesson updates consumed by other modules."""

    __tablename__ = "scheduling_events"
    __table_args__ = (
        Index("ix_scheduling_events_booking_created", "booking_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    booking_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("bookings.id"), nullable=True
    )
    student_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("students.id"), nullable=True
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class BookingJourneyEvent(Base):
    """Private, append-only pickup and teaching lifecycle updates for a booking."""

    __tablename__ = "booking_journey_events"
    __table_args__ = (
        CheckConstraint(
            "event_type IN ('en_route', 'arrived', 'in_progress', 'completed', 'location')",
            name="valid_event_type",
        ),
        CheckConstraint(
            "latitude IS NULL OR latitude BETWEEN -90 AND 90",
            name="valid_latitude",
        ),
        CheckConstraint(
            "longitude IS NULL OR longitude BETWEEN -180 AND 180",
            name="valid_longitude",
        ),
        Index("ix_booking_journey_booking_created", "booking_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    booking_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("bookings.id", ondelete="CASCADE"), nullable=False
    )
    actor_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("operations_accounts.id"), nullable=False
    )
    event_type: Mapped[str] = mapped_column(String(20), nullable=False)
    latitude: Mapped[float | None] = mapped_column(nullable=True)
    longitude: Mapped[float | None] = mapped_column(nullable=True)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class BookingReplay(Base):
    """Persist an actor's booking response in the booking transaction."""

    __tablename__ = "scheduling_booking_replays"
    __table_args__ = (Index("uq_scheduling_booking_replay_actor_key", "actor_id", "request_key", unique=True),)

    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id", ondelete="RESTRICT"), nullable=False)
    request_key: Mapped[str] = mapped_column(String(128), nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    response: Mapped[dict | None] = mapped_column(JSON, nullable=True)
