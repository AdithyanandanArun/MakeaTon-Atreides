from sqlalchemy import JSON, ForeignKey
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
