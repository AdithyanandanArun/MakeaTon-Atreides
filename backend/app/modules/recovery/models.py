from datetime import datetime
from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, func
from sqlalchemy.orm import Mapped, mapped_column
from app.db.base import Base


class RecoveryCase(Base):
    __tablename__ = "recovery_cases"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))
    vehicle_id: Mapped[int | None] = mapped_column(ForeignKey("vehicles.id"))
    instructor_id: Mapped[int | None] = mapped_column(ForeignKey("instructors.id"))
    incident_id: Mapped[int | None] = mapped_column(ForeignKey("vehicle_incidents.id"))
    block_id: Mapped[int | None] = mapped_column(ForeignKey("instructor_availability_blocks.id"))
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RecoverySettings(Base):
    __tablename__ = "recovery_settings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    reserve_vehicle_ids: Mapped[list] = mapped_column(JSON, default=list)
    reserve_instructor_ids: Mapped[list] = mapped_column(JSON, default=list)
