"""Student-only setup. Self-reported licences never grant eligibility."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import ConfigDict, Field, StringConstraints

from app.api.dependencies import DatabaseSession, require_roles
from app.modules.identity.models import Account, OperationsAccount, Role
from app.modules.identity.schemas import PreferredWindow
from app.modules.instructors.models import StudentMatchingPreference
from app.modules.routes.models import Route
from app.modules.scheduling.service import settings_for

from .models import Category, Student
from .schemas import ProfileInput

router = APIRouter()
Learner = Annotated[Account, Depends(require_roles(Role.STUDENT))]
Place = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
]


class Setup(ProfileInput):
    model_config = ConfigDict(extra="forbid")
    age: int = Field(ge=1, le=120, strict=True)
    address: Place
    category: Category
    both: bool = False
    has_learner_licence: bool
    route_id: int | None = Field(default=None, gt=0)
    pickup: Place
    dropoff: Place
    instructor: Literal["male", "female", "any"]
    transmission: Literal["manual", "automatic"] | None
    windows: list[PreferredWindow] = Field(max_length=100)


@router.get("/me/setup")
def read_setup(db: DatabaseSession, actor: Learner):
    profile = db.get(OperationsAccount, actor.operations_id)
    student = db.get(Student, profile.id)
    if student and student.account_id != actor.id:
        raise HTTPException(403, "Student profile unavailable.")
    pref = db.get(StudentMatchingPreference, profile.id)
    details = student.setup if student else None
    windows = profile.preferred_windows or []
    if pref and pref.windows and not details:
        windows = [
            {"weekdays": [w["weekday"]], "start": w["opens"], "end": w["closes"]}
            for w in pref.windows
        ]
    return {
        **(details or {}),
        "configured": bool(details),
        "phone": student.phone if student else "",
        "instructor": "female"
        if pref and pref.woman_instructor
        else "male"
        if pref and pref.male_instructor
        else "any",
        "transmission": pref.transmission if pref else None,
        "windows": windows,
        "timezone": settings_for(db)["timezone_name"],
    }


@router.put("/me/setup")
def save_setup(data: Setup, db: DatabaseSession, actor: Learner):
    profile = db.get(OperationsAccount, actor.operations_id, with_for_update=True)
    if data.route_id:
        route = db.get(Route, data.route_id, with_for_update=True)
        if (
            not route
            or not route.active
            or data.category not in route.categories
            or (data.pickup not in route.pickups or data.dropoff not in route.dropoffs)
        ):
            raise HTTPException(
                422, "Choose an active route and matching stops for your vehicle."
            )
    student = db.get(Student, profile.id, with_for_update=True)
    if student is None:
        student = Student(id=profile.id, account_id=actor.id)
        db.add(student)
    elif student.account_id != actor.id:
        raise HTTPException(403, "Student profile unavailable.")
    student.phone = data.phone
    student.setup = data.model_dump(
        mode="json", exclude={"phone", "windows", "instructor", "transmission"}
    )
    profile.preferred_windows = data.model_dump(mode="json")["windows"]
    flat = [
        {"weekday": day, "opens": w.start, "closes": w.end}
        for w in data.windows
        for day in sorted(w.weekdays)
    ]
    if len(flat) > 100:
        raise HTTPException(422, "Choose at most 100 weekly time slots.")
    db.flush()
    db.merge(
        StudentMatchingPreference(
            student_id=student.id,
            windows=flat,
            woman_instructor=data.instructor == "female",
            male_instructor=data.instructor == "male",
            transmission=data.transmission,
        )
    )
    db.commit()
    return read_setup(db, actor)
