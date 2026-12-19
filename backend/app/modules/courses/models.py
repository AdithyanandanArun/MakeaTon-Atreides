from decimal import Decimal
from sqlalchemy import Numeric
from sqlalchemy.orm import Mapped, mapped_column
from app.db.base import Base


class Course(Base):
    __tablename__ = "courses"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    category: Mapped[str]
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    duration_days: Mapped[int]
    lesson_count: Mapped[int]
    curriculum: Mapped[str]
    requirements: Mapped[str]
    additional: Mapped[bool]
    active: Mapped[bool]
