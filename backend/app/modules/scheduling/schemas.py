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
    created_at: datetime
    updated_at: datetime
    student_name: str | None = None
    instructor_name: str | None = None
    vehicle_plate: str | None = None
    route_name: str | None = None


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


class SchedulingSettingsRead(BaseModel):
    timezone_name: str
    trial_duration_minutes: int
    practical_duration_minutes: int
    test_duration_minutes: int
    slot_step_minutes: int
    booking_horizon_days: int
    minimum_notice_minutes: int
    cancellation_notice_hours: int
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
