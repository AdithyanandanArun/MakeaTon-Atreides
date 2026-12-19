from sqlalchemy import JSON
from sqlalchemy.orm import Mapped, mapped_column
from app.db.base import Base


class Route(Base):
    __tablename__ = "routes"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    categories: Mapped[list[str]] = mapped_column(JSON)
    pickups: Mapped[list[str]] = mapped_column(JSON)
    dropoffs: Mapped[list[str]] = mapped_column(JSON)
    checkpoints: Mapped[list[str]] = mapped_column(JSON)
    distance_km: Mapped[float]
    duration_minutes: Mapped[int]
    difficulty: Mapped[str]
    active: Mapped[bool]
