"""Validated API inputs and outputs for scheduling workflows."""
from datetime import date, datetime, time
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

Category = Literal["two_wheeler", "four_wheeler"]
BookingKind = Literal["trial", "practical", "test", "maintenance"]
StudentBookingKind = Literal["trial", "practical", "test"]
BookingStatus = Literal["confirmed", "attended", "completed", "cancelled", "no_show"]


class BookingCreate(BaseModel):
    student_id: int | None = None
    instructor_id: int | None = None
    vehicle_id: int | None = None
    route_id: int | None = None
    category: Category
    kind: StudentBookingKind
    refresher: bool = False  # 60-minute car lesson instead of the standard 45
    start_at: AwareDatetime
    end_at: AwareDatetime
    pickup: str | None = Field(default=None, max_length=240)
    dropoff: str | None = Field(default=None, max_length=240)
    note: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def validate_range(self):
        if self.end_at <= self.start_at:
            raise ValueError("end_at must be after start_at")
        return self


class SessionJoin(BaseModel):
    student_id: int | None = Field(default=None, gt=0)
    pickup: str = Field(min_length=1, max_length=240)
    dropoff: str = Field(min_length=1, max_length=240)
    note: str | None = Field(default=None, max_length=1000)


class OpenSession(BaseModel):
    session_id: int
    category: Category
    kind: StudentBookingKind
    start_at: datetime
    end_at: datetime
    instructor_id: int | None
    instructor_name: str | None
    vehicle_id: int
    vehicle_plate: str | None
    route_id: int | None
    seats_total: int
    seats_taken: int
    seats_left: int


class BookingReschedule(BaseModel):
    start_at: AwareDatetime
    end_at: AwareDatetime
    instructor_id: int | None = None
    vehicle_id: int | None = None

    @model_validator(mode="after")
    def validate_range(self):
        if self.end_at <= self.start_at:
            raise ValueError("end_at must be after start_at")
        return self


class BookingStatusUpdate(BaseModel):
    status: Literal["attended", "completed", "no_show"]
    note: str | None = Field(default=None, max_length=1000)


class BookingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    session_id: int | None = None
    student_id: int | None
    instructor_id: int | None
    vehicle_id: int
    route_id: int | None
    category: str
    start_at: datetime
    end_at: datetime
    status: str
    kind: str
    pickup: str | None
    dropoff: str | None
    note: str | None
    journey_state: str = "scheduled"
    actual_teaching_started_at: datetime | None = None
    actual_teaching_ended_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    student_name: str | None = None
    instructor_name: str | None = None
    vehicle_plate: str | None = None
    route_name: str | None = None
    directions_url: str | None = None


class SchedulingEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    booking_id: int | None
    student_id: int | None
    event_type: str
    payload: dict
    created_at: datetime


class AvailabilitySlot(BaseModel):
    start_at: datetime
    end_at: datetime
    category: Category
    kind: StudentBookingKind
    instructor_id: int | None
    vehicle_id: int
    preferred_instructor: bool = False
    preferred_time: bool = False
    preference_mismatches: list[str] = Field(default_factory=list)


class SchedulingSettingsRead(BaseModel):
    timezone_name: str
    trial_duration_minutes: int
    practical_duration_minutes: int
    test_duration_minutes: int
    slot_step_minutes: int
    booking_horizon_days: int
    minimum_notice_minutes: int
    cancellation_notice_hours: int
    late_cancellation_minutes: int = 180
    max_trial_bookings: int


class SchedulingSettingsUpdate(BaseModel):
    timezone_name: str = Field(min_length=1, max_length=64)
    trial_duration_minutes: int = Field(ge=15, le=360)
    practical_duration_minutes: int = Field(ge=15, le=360)
    test_duration_minutes: int = Field(ge=15, le=360)
    slot_step_minutes: int = Field(ge=5, le=180)
    booking_horizon_days: int = Field(ge=1, le=365)
    minimum_notice_minutes: int = Field(ge=0, le=10080)
    cancellation_notice_hours: int = Field(ge=0, le=720)
    late_cancellation_minutes: int = Field(default=180, ge=0, le=10080)
    max_trial_bookings: int = Field(ge=1, le=10)


class RecurringScheduleCreate(BaseModel):
    weekday: int = Field(ge=0, le=6, description="Monday is 0; Sunday is 6.")
    start_time: time
    end_time: time
    category: Category | None = None

    @model_validator(mode="after")
    def validate_window(self):
        if self.end_time <= self.start_time:
            raise ValueError("end_time must be after start_time")
        return self


class RecurringScheduleRead(RecurringScheduleCreate):
    model_config = ConfigDict(from_attributes=True)

    id: int
    active: bool


class WaitlistCreate(BaseModel):
    student_id: int | None = Field(default=None, gt=0)
    category: Category
    kind: Literal["trial", "practical"]
    date_from: date
    date_to: date
    preferred_instructor_id: int | None = None
    route_id: int
    pickup: str = Field(min_length=1, max_length=240)
    dropoff: str = Field(min_length=1, max_length=240)

    @model_validator(mode="after")
    def validate_dates(self):
        if self.date_to < self.date_from:
            raise ValueError("date_to must be on or after date_from")
        return self


class WaitlistRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    student_id: int
    category: str
    kind: str
    preferred_instructor_id: int | None
    route_id: int | None
    pickup: str | None
    dropoff: str | None
    date_from: date
    date_to: date
    status: str
    offered_start_at: datetime | None
    offered_end_at: datetime | None
    offered_vehicle_id: int | None
    created_at: datetime


class WaitlistAccept(BaseModel):
    vehicle_id: int


class BookingJourneyUpdate(BaseModel):
    state: Literal["en_route", "arrived", "in_progress", "completed"]
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    note: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def validate_coordinates(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("latitude and longitude must be supplied together")
        return self


class BookingJourneyEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    booking_id: int
    actor_id: int
    event_type: str
    latitude: float | None
    longitude: float | None
    note: str | None
    created_at: datetime


class TeachingTimeCorrection(BaseModel):
    actual_teaching_started_at: AwareDatetime
    actual_teaching_ended_at: AwareDatetime
    reason: str = Field(min_length=5, max_length=500)

    @model_validator(mode="after")
    def validate_duration(self):
        if self.actual_teaching_ended_at <= self.actual_teaching_started_at:
            raise ValueError("Actual teaching end must be after its start")
        return self


class BookingReallocationItem(BaseModel):
    booking_id: int = Field(gt=0)
    instructor_id: int | None = Field(default=None, gt=0)
    vehicle_id: int | None = Field(default=None, gt=0)
    start_at: AwareDatetime | None = None
    end_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def validate_replacement_interval(self):
        if (self.start_at is None) != (self.end_at is None):
            raise ValueError("Supply both replacement start_at and end_at")
        if self.start_at is not None and self.end_at <= self.start_at:
            raise ValueError("end_at must be after start_at")
        return self


class BookingReallocationBatch(BaseModel):
    bookings: list[BookingReallocationItem] = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def validate_unique_bookings(self):
        ids = [item.booking_id for item in self.bookings]
        if len(ids) != len(set(ids)):
            raise ValueError("A booking may only appear once in a reallocation batch")
        return self


class CapacityPeriod(BaseModel):
    start_at: datetime
    end_at: datetime
    category: Category
    kind: StudentBookingKind
    compatible_capacity: int
    confirmed_allocations: int
    available_capacity: int
    waiting_requests: int
    offered_requests: int
    utilization: float
    unresolved_demand: int
