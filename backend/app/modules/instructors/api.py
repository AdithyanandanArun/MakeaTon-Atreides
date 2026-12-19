from datetime import date
from typing import Annotated
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, AwareDatetime
from sqlalchemy import select, func
from app.api.dependencies import DatabaseSession, OperationsUser, staff
from app.modules.routes.api import Category
from app.modules.identity.models import OperationsAccount as Account
from app.modules.students.models import Student
from .models import Instructor, Allocation
from .service import eligible

router = APIRouter(prefix="/instructors")
Clock = Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]


class Profile(BaseModel):
    id: int
    qualifications: str = Field(min_length=1)
    categories: list[Category] = Field(min_length=1)
    weekdays: list[Annotated[int, Field(ge=0, le=6)]] = Field(min_length=1)
    opens: Clock
    closes: Clock
    leave: list[date] = []
    active: bool = True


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
