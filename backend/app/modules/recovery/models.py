from datetime import datetime
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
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


class RecoveryProposal(Base):
    """An immutable proposed replacement assignment for one shared session."""

    __tablename__ = "recovery_proposals"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'declined', 'applied', 'superseded', 'stale')",
            name="valid_status",
        ),
        Index("ix_recovery_proposals_case_session", "case_id", "session_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("recovery_cases.id", ondelete="RESTRICT"))
    session_id: Mapped[int] = mapped_column(Integer, nullable=False)
    target_session_id: Mapped[int | None] = mapped_column(Integer)
    original_vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id"))
    original_instructor_id: Mapped[int | None] = mapped_column(ForeignKey("instructors.id"))
    original_start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    original_end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id"))
    instructor_id: Mapped[int | None] = mapped_column(ForeignKey("instructors.id"))
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    created_by_id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RecoveryProposalSeat(Base):
    """A frozen seat snapshot and its one learner's response to a proposal."""

    __tablename__ = "recovery_proposal_seats"
    __table_args__ = (
        CheckConstraint(
            "decision IN ('pending', 'accepted', 'declined', 'not_required')",
            name="valid_decision",
        ),
        UniqueConstraint("proposal_id", "booking_id", name="uq_recovery_proposal_seat"),
        Index("ix_recovery_proposal_seats_student", "student_id", "decision"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    proposal_id: Mapped[int] = mapped_column(
        ForeignKey("recovery_proposals.id", ondelete="CASCADE"), nullable=False
    )
    booking_id: Mapped[int] = mapped_column(
        ForeignKey("bookings.id", ondelete="RESTRICT"), nullable=False
    )
    student_id: Mapped[int | None] = mapped_column(ForeignKey("students.id"))
    original_vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id"))
    original_instructor_id: Mapped[int | None] = mapped_column(ForeignKey("instructors.id"))
    original_start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    original_end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    proposed_start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    proposed_end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    responded_by_account_id: Mapped[Uuid | None] = mapped_column(ForeignKey("accounts.id"))
