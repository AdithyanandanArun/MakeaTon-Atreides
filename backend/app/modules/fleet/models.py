"""Persist vehicles used by lessons, tests and maintenance reservations."""

from sqlalchemy import Boolean, CheckConstraint, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Vehicle(Base):
    """A registered training vehicle and its operational availability."""

    __tablename__ = "vehicles"
    __table_args__ = (
        CheckConstraint(
            "category IN ('two_wheeler', 'four_wheeler')",
            name="valid_category",
        ),
        Index("ix_vehicles_category_active", "category", "active"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    plate: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
