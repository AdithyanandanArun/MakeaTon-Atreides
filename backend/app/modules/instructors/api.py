from datetime import date, time
from typing import Annotated
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, AwareDatetime, ConfigDict, model_validator
from sqlalchemy import select, func
from app.api.dependencies import DatabaseSession, OperationsUser, staff
from app.modules.routes.api import Category
from app.modules.identity.models import OperationsAccount as Account
from app.modules.students.models import Student
from .models import (
    Allocation,
    Instructor,
    InstructorAvailabilityBlock,
    InstructorShift,
)
from .service import eligible

router = APIRouter(prefix="/instructors")
Clock = Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]


class InstructorDetails(BaseModel):
    qualifications: str = Field(min_length=1)
    categories: list[Category] = Field(min_length=1)
    weekdays: list[Annotated[int, Field(ge=0, le=6)]] = Field(min_length=1)
    opens: Clock
    closes: Clock
    leave: list[date] = []
    active: bool = True


class Profile(InstructorDetails):
    id: int


class ShiftCreate(BaseModel):
    weekday: int = Field(ge=0, le=6)
    opens: Clock
    closes: Clock
    category: Category | None = None

    @model_validator(mode="after")
    def validate_window(self):
        if self.opens >= self.closes:
            raise ValueError("Shift close time must be after open time")
        return self


class ShiftRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    instructor_id: int
    weekday: int
    opens: time
    closes: time
    category: Category | None
    active: bool


class AvailabilityBlockCreate(BaseModel):
    start_at: AwareDatetime
    end_at: AwareDatetime
    reason: str | None = Field(default=None, max_length=240)

    @model_validator(mode="after")
    def validate_range(self):
        if self.end_at <= self.start_at:
            raise ValueError("end_at must be after start_at")
        return self


class AvailabilityBlockRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    instructor_id: int
    start_at: AwareDatetime
    end_at: AwareDatetime
    reason: str | None


@router.get("")
def profiles(
    db: DatabaseSession,
    user: OperationsUser,
    category: Category | None = None,
    start_at: AwareDatetime | None = None,
    end_at: AwareDatetime | None = None,
):
    if (start_at or end_at) and not (
        start_at and end_at and category and start_at < end_at
    ):
        raise HTTPException(422, "Supply category and an ordered interval.")
    rows = db.execute(select(Instructor, Account.name, Account.active).join(Account))
    admin = user.role in ("manager", "staff")
    counts = (
        dict(
            db.execute(
                select(Allocation.instructor_id, func.count()).group_by(
                    Allocation.instructor_id
                )
            ).all()
        )
        if admin
        else {}
    )
    result = []
    for i, name, enabled in rows:
        if category and category not in i.categories:
            continue
        if start_at and not eligible(db, i.id, category, start_at, end_at):
            continue
        if admin:
            result.append(dict(vars(i), name=name, students=counts.get(i.id, 0)))
        elif i.active and enabled:
            result.append(
                dict(
                    id=i.id,
                    name=name,
                    categories=i.categories,
                    qualifications=i.qualifications,
                )
            )
    return result


@router.post("")
def save(data: Profile, db: DatabaseSession, user: OperationsUser):
    staff(user)
    account = db.get(Account, data.id)
    if not account or account.role != "instructor" or data.opens >= data.closes:
        raise HTTPException(
            422, "Choose an instructor account and ordered working hours."
        )
    profile = db.merge(Instructor(**data.model_dump(mode="json")))
    from app.modules.identity.models import Account as LoginAccount
    from app.modules.audit.models import InstructorAccountLink

    account_id = db.scalar(select(LoginAccount.id).filter_by(operations_id=data.id))
    if account_id is not None:
        db.merge(InstructorAccountLink(account_id=account_id, instructor_id=data.id))
    db.commit()
    return profile


def _manage_availability(user, instructor_id: int) -> None:
    if user.role in ("manager", "staff"):
        return
    if user.role == "instructor" and user.id == instructor_id:
        return
    raise HTTPException(403, "You may only manage your own instructor availability.")


@router.get("/{instructor_id}/shifts", response_model=list[ShiftRead])
def shifts(instructor_id: int, db: DatabaseSession, user: OperationsUser):
    _manage_availability(user, instructor_id)
    return db.scalars(
        select(InstructorShift)
        .where(InstructorShift.instructor_id == instructor_id, InstructorShift.active.is_(True))
        .order_by(InstructorShift.weekday, InstructorShift.opens, InstructorShift.id)
    ).all()


@router.post("/{instructor_id}/shifts", response_model=ShiftRead, status_code=201)
def add_shift(
    instructor_id: int,
    data: ShiftCreate,
    db: DatabaseSession,
    user: OperationsUser,
):
    _manage_availability(user, instructor_id)
    if db.get(Instructor, instructor_id) is None:
        raise HTTPException(404, "Instructor not found.")
    row = InstructorShift(
        instructor_id=instructor_id,
        weekday=data.weekday,
        opens=time.fromisoformat(data.opens),
        closes=time.fromisoformat(data.closes),
        category=data.category,
        active=True,
    )
    db.add(row)
    db.commit()
    return row


@router.delete("/{instructor_id}/shifts/{shift_id}", status_code=204)
def remove_shift(
    instructor_id: int,
    shift_id: int,
    db: DatabaseSession,
    user: OperationsUser,
):
    _manage_availability(user, instructor_id)
    row = db.get(InstructorShift, shift_id)
    if row is None or row.instructor_id != instructor_id:
        raise HTTPException(404, "Instructor shift not found.")
    row.active = False
    db.commit()


@router.get("/{instructor_id}/blocks", response_model=list[AvailabilityBlockRead])
def availability_blocks(
    instructor_id: int, db: DatabaseSession, user: OperationsUser
):
    _manage_availability(user, instructor_id)
    return db.scalars(
        select(InstructorAvailabilityBlock)
        .where(InstructorAvailabilityBlock.instructor_id == instructor_id)
        .order_by(InstructorAvailabilityBlock.start_at)
    ).all()


@router.post("/{instructor_id}/blocks", response_model=AvailabilityBlockRead, status_code=201)
def add_availability_block(
    instructor_id: int,
    data: AvailabilityBlockCreate,
    db: DatabaseSession,
    user: OperationsUser,
):
    _manage_availability(user, instructor_id)
    if db.get(Instructor, instructor_id) is None:
        raise HTTPException(404, "Instructor not found.")
    row = InstructorAvailabilityBlock(
        instructor_id=instructor_id,
        start_at=data.start_at,
        end_at=data.end_at,
        reason=data.reason,
    )
    db.add(row)
    db.commit()
    return row


@router.delete("/{instructor_id}/blocks/{block_id}", status_code=204)
def remove_availability_block(
    instructor_id: int,
    block_id: int,
    db: DatabaseSession,
    user: OperationsUser,
):
    _manage_availability(user, instructor_id)
    row = db.get(InstructorAvailabilityBlock, block_id)
    if row is None or row.instructor_id != instructor_id:
        raise HTTPException(404, "Instructor availability block not found.")
    db.delete(row)
    db.commit()


@router.put("/allocation/{student_id}")
def allocate(
    student_id: int, instructor_id: int, db: DatabaseSession, user: OperationsUser
):
    staff(user)
    i = db.get(Instructor, instructor_id)
    if (
        not i
        or not i.active
        or not db.get(Account, i.id).active
        or not db.get(Student, student_id)
    ):
        raise HTTPException(422, "Choose a student and an available instructor.")
    record = db.merge(Allocation(student_id=student_id, instructor_id=instructor_id))
    db.commit()
    return record


# Matching metadata belongs to this router; fleet remains the source of vehicle identity.
from typing import Literal
from app.modules.fleet.models import Vehicle
from .matching import rank_suggestions
from .models import InstructorMatchingProfile, StudentMatchingPreference, VehicleTransmission


class MatchingWindow(BaseModel):
    weekday: int = Field(ge=0, le=6)
    opens: Clock
    closes: Clock

    @model_validator(mode="after")
    def ordered(self):
        if self.opens >= self.closes:
            raise ValueError("Window close time must be after open time")
        return self


class MatchingPreference(BaseModel):
    transmission: Literal["manual", "automatic"] | None = None
    woman_instructor: bool = False
    male_instructor: bool = False
    windows: list[MatchingWindow] = Field(default_factory=list, max_length=100)


class MatchingProfile(BaseModel):
    woman: bool


class TransmissionInput(BaseModel):
    transmission: Literal["manual", "automatic"]


class MatchingQuery(BaseModel):
    student_id: int
    category: Category
    start_at: AwareDatetime
    end_at: AwareDatetime
    vehicle_ids: list[int] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def ordered(self):
        if self.end_at <= self.start_at:
            raise ValueError("end_at must be after start_at")
        return self


def _student_access(user, student_id):
    if user.role not in ("manager", "staff") and not (user.role == "student" and user.id == student_id):
        raise HTTPException(403, "You may only access your own matching preferences.")


@router.get("/matching/preferences/{student_id}")
def get_matching_preference(student_id: int, db: DatabaseSession, user: OperationsUser):
    _student_access(user, student_id)
    if not db.get(Student, student_id):
        raise HTTPException(404, "Student not found.")
    row = db.get(StudentMatchingPreference, student_id)
    return {"student_id": student_id, "transmission": row.transmission if row else None,
            "male_instructor": row.male_instructor if row else False,
            "woman_instructor": row.woman_instructor if row else False, "windows": row.windows if row else []}


@router.put("/matching/preferences/{student_id}")
def put_matching_preference(student_id: int, data: MatchingPreference, db: DatabaseSession, user: OperationsUser):
    _student_access(user, student_id)
    if not db.get(Student, student_id):
        raise HTTPException(404, "Student not found.")
    if data.male_instructor and data.woman_instructor:
        raise HTTPException(422, "Select one instructor preference.")
    profile = db.get(Account, student_id, with_for_update=True)
    profile.preferred_windows = [{"weekdays": [w.weekday], "start": w.opens, "end": w.closes} for w in data.windows]
    db.merge(StudentMatchingPreference(student_id=student_id, **data.model_dump()))
    db.commit()
    return get_matching_preference(student_id, db, user)


@router.put("/matching/instructors/{instructor_id}")
def put_matching_profile(instructor_id: int, data: MatchingProfile, db: DatabaseSession, user: OperationsUser):
    staff(user)
    if not db.get(Instructor, instructor_id):
        raise HTTPException(404, "Instructor not found.")
    db.merge(InstructorMatchingProfile(instructor_id=instructor_id, woman=data.woman))
    db.commit()
    return {"instructor_id": instructor_id, "woman": data.woman}


@router.put("/matching/vehicles/{vehicle_id}")
def put_vehicle_transmission(vehicle_id: int, data: TransmissionInput, db: DatabaseSession, user: OperationsUser):
    staff(user)
    if not db.get(Vehicle, vehicle_id):
        raise HTTPException(404, "Vehicle not found.")
    db.merge(VehicleTransmission(vehicle_id=vehicle_id, transmission=data.transmission))
    db.commit()
    return {"vehicle_id": vehicle_id, "transmission": data.transmission}


@router.post("/matching/suggestions")
def matching_suggestions(data: MatchingQuery, db: DatabaseSession, user: OperationsUser):
    _student_access(user, data.student_id)
    if not db.get(Student, data.student_id):
        raise HTTPException(404, "Student not found.")
    return rank_suggestions(db, data.student_id, data.category, data.start_at, data.end_at, data.vehicle_ids)
