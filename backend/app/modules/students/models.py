from datetime import datetime
from sqlalchemy import ForeignKey, DateTime, func
from sqlalchemy.orm import Mapped, mapped_column
from app.db.base import Base


class Student(Base):
    __tablename__ = "students"
    id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), primary_key=True)
    phone: Mapped[str] = mapped_column(unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    enrolled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    trial_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    practical_eligible: Mapped[bool] = mapped_column(default=False)
    test_result: Mapped[str | None]
    test_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_pending: Mapped[bool] = mapped_column(default=False)
    application_pending: Mapped[bool] = mapped_column(default=False)
