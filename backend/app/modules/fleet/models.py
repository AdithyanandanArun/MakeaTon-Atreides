"""Persist vehicles used by lessons, tests and maintenance reservations."""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    LargeBinary,
    Numeric,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.modules.reports.models import Expense  # noqa: F401 - register shared expense FK


class Vehicle(Base):
    """A registered training vehicle and its operational availability."""

    __tablename__ = "vehicles"
    photo: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    photo_version: Mapped[str | None] = mapped_column(String(32))
    reported_stats: Mapped[dict | None] = mapped_column(JSON)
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
    model: Mapped[str | None] = mapped_column(String(100))
    dual_control: Mapped[bool | None]


class VehicleEntry:
    id: Mapped[int] = mapped_column(primary_key=True)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id"), index=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class VehicleDocument(VehicleEntry, Base):
    __tablename__ = "vehicle_documents"
    __table_args__ = (
        Index(
            "uq_vehicle_current_document",
            "vehicle_id",
            "kind",
            unique=True,
            postgresql_where=text("current IS TRUE"),
            sqlite_where=text("current IS TRUE"),
        ),
        Index("ix_vehicle_documents_validity", "current", "expires"),
    )
    kind: Mapped[str] = mapped_column(String(80))
    reference: Mapped[str] = mapped_column(String(200))
    expires: Mapped[date]
    required: Mapped[bool]
    current: Mapped[bool] = mapped_column(default=True)


class Incident(VehicleEntry, Base):
    __tablename__ = "vehicle_incidents"
    __table_args__ = (
        Index(
            "uq_vehicle_open_incident",
            "vehicle_id",
            unique=True,
            postgresql_where=text("resolved_at IS NULL"),
            sqlite_where=text("resolved_at IS NULL"),
        ),
    )
    details: Mapped[str]
    severity: Mapped[str]
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_by: Mapped[int | None] = mapped_column(
        ForeignKey("operations_accounts.id")
    )
    resolution: Mapped[str | None]


class VehicleCost(VehicleEntry, Base):
    """One reporting expense owns the amount, date and category for each vehicle cost."""

    __tablename__ = "vehicle_costs"
    expense_id: Mapped[int] = mapped_column(
        ForeignKey("report_expenses.id"), unique=True
    )
    incident_id: Mapped[int | None] = mapped_column(
        ForeignKey("vehicle_incidents.id"), index=True
    )
    reference: Mapped[str | None]
    litres: Mapped[Decimal | None] = mapped_column(Numeric(12, 3))
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    odometer: Mapped[int | None]
    next_due: Mapped[date | None] = mapped_column(index=True)
    parts: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    labour: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))


class Fine(VehicleEntry, Base):
    __tablename__ = "vehicle_fines"
    __table_args__ = (
        UniqueConstraint("vehicle_id", "reference"),
        CheckConstraint("amount > 0", name="fine_positive"),
    )
    violation_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    details: Mapped[str]
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    reference: Mapped[str]
    driver: Mapped[str | None]
    resolution: Mapped[str | None]
    resolved_by: Mapped[int | None] = mapped_column(
        ForeignKey("operations_accounts.id")
    )
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cost_id: Mapped[int | None] = mapped_column(
        ForeignKey("vehicle_costs.id"), unique=True
    )


class VehicleUse(VehicleEntry, Base):
    __tablename__ = "vehicle_usage"
    __table_args__ = (
        Index("ix_vehicle_usage_interval", "vehicle_id", "start_at", "end_at"),
        CheckConstraint("end_at > start_at", name="positive_duration"),
    )
    booking_id: Mapped[int | None] = mapped_column(ForeignKey("bookings.id"))
    driver: Mapped[str]
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    start_km: Mapped[int | None]
    end_km: Mapped[int | None]


class DocumentRequirement(Base):
    __tablename__ = "vehicle_paper_requirements"
    __table_args__ = (UniqueConstraint("category", "kind"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    category: Mapped[str] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(80))
    required: Mapped[bool]


class CostCorrection(VehicleEntry, Base):
    __tablename__ = "vehicle_cost_corrections"
    cost_id: Mapped[int] = mapped_column(ForeignKey("vehicle_costs.id"), index=True)
    reason: Mapped[str]
    original_details: Mapped[str]
    original_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    original_litres: Mapped[Decimal | None] = mapped_column(Numeric(12, 3))
    original_unit_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
