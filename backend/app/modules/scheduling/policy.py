"""School-wide operations policy and its independently mountable API."""
from datetime import time

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import CheckConstraint, Integer, JSON, Time, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column

from app.api.dependencies import DatabaseSession, OperationsUser, staff
from app.db.base import Base
from app.modules.fleet.models import Vehicle
from app.modules.instructors.models import Instructor


class SchoolPolicy(Base):
    __tablename__ = "school_policy"
    __table_args__ = (
        CheckConstraint("id = 1", name="singleton"),
        CheckConstraint("car_minutes > 0 AND scooter_minutes > 0 AND refresher_minutes > 0", name="durations"),
        CheckConstraint("car_capacity > 0 AND scooter_capacity > 0", name="capacities"),
        CheckConstraint("turnaround_minutes >= 0 AND cancellation_minutes >= 0 AND travel_before_minutes >= 0 AND travel_after_minutes >= 0", name="buffers"),
        CheckConstraint("closes > opens", name="hours"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    car_minutes: Mapped[int] = mapped_column(default=45)
    scooter_minutes: Mapped[int] = mapped_column(default=30)
    refresher_minutes: Mapped[int] = mapped_column(default=60)
    car_capacity: Mapped[int] = mapped_column(default=3)
    scooter_capacity: Mapped[int] = mapped_column(default=1)
    turnaround_minutes: Mapped[int] = mapped_column(default=0)
    opens: Mapped[time] = mapped_column(Time, default=time(6))
    closes: Mapped[time] = mapped_column(Time, default=time(20))
    cancellation_minutes: Mapped[int] = mapped_column(default=180)
    emergency_vehicle_ids: Mapped[list[int]] = mapped_column(JSON, default=list)
    emergency_instructor_ids: Mapped[list[int]] = mapped_column(JSON, default=list)
    travel_before_minutes: Mapped[int] = mapped_column(default=0)
    travel_after_minutes: Mapped[int] = mapped_column(default=0)


class PolicyValues(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")
    car_minutes: int = Field(gt=0, le=1440)
    scooter_minutes: int = Field(gt=0, le=1440)
    refresher_minutes: int = Field(gt=0, le=1440)
    car_capacity: int = Field(gt=0, le=3)
    scooter_capacity: int = Field(gt=0, le=1)
    turnaround_minutes: int = Field(ge=0, le=1440)
    opens: time
    closes: time
    cancellation_minutes: int = Field(ge=0, le=10080)
    emergency_vehicle_ids: list[int]
    emergency_instructor_ids: list[int]
    travel_before_minutes: int = Field(ge=0, le=1440)
    travel_after_minutes: int = Field(ge=0, le=1440)

    @model_validator(mode="after")
    def validate_policy(self):
        if self.opens.tzinfo or self.closes.tzinfo or self.closes <= self.opens:
            raise ValueError("Hours must be local times with closing after opening")
        for ids in (self.emergency_vehicle_ids, self.emergency_instructor_ids):
            if any(value <= 0 for value in ids) or len(set(ids)) != len(ids):
                raise ValueError("Reserve IDs must be positive and unique")
        return self


def get_policy(db):
    """Return persisted policy, or an unsaved object with usable defaults."""
    return db.get(SchoolPolicy, 1) or SchoolPolicy(
        id=1, car_minutes=45, scooter_minutes=30, refresher_minutes=60,
        car_capacity=3, scooter_capacity=1, turnaround_minutes=0,
        opens=time(6), closes=time(20), cancellation_minutes=180,
        emergency_vehicle_ids=[], emergency_instructor_ids=[],
        travel_before_minutes=0, travel_after_minutes=0,
    )


router = APIRouter()


@router.get("/scheduling/policy", response_model=PolicyValues)
def read_policy(db: DatabaseSession, user: OperationsUser):
    staff(user)
    return get_policy(db)


@router.put("/scheduling/policy", response_model=PolicyValues)
def update_policy(values: PolicyValues, db: DatabaseSession, user: OperationsUser):
    staff(user, manager=True)
    for model, ids in ((Vehicle, values.emergency_vehicle_ids), (Instructor, values.emergency_instructor_ids)):
        if ids and set(db.scalars(select(model.id).where(model.id.in_(ids)))) != set(ids):
            raise HTTPException(422, "Reserve IDs must refer to existing vehicles and instructors.")
    row = get_policy(db)
    for key, value in values.model_dump().items():
        setattr(row, key, value)
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Policy changed concurrently; reload and try again.")
    db.refresh(row)
    return row
