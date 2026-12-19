from decimal import Decimal
from typing import Literal
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy import select
from app.api.dependencies import DatabaseSession, OperationsUser, staff
from .models import Course

router = APIRouter(prefix="/courses")


class Package(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1)
    category: Literal["two_wheeler", "four_wheeler", "combined"]
    price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    duration_days: int = Field(gt=0)
    lesson_count: int = Field(gt=0)
    curriculum: str
    requirements: str
    additional: bool = False
    active: bool = True


@router.get("")
def courses(db: DatabaseSession, user: OperationsUser):
    query = select(Course).order_by(Course.id)
    return db.scalars(
        query if user.role in ("manager", "staff") else query.where(Course.active)
    ).all()


@router.post("")
@router.put("/{course_id}")
def save(
    data: Package, db: DatabaseSession, user: OperationsUser, course_id: int | None = None
):
    staff(user)
    course = Course() if course_id is None else db.get(Course, course_id)
    if not course:
        raise HTTPException(404, "Unknown course")
    for field, value in data.model_dump().items():
        setattr(course, field, value)
    db.add(course)
    db.commit()
    return course
