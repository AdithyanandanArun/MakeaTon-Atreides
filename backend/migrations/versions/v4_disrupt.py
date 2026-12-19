"""Persist recovery proposals and learner consent."""
from alembic import op
import sqlalchemy as sa

revision = "v4_disrupt"
down_revision = "v3_vehicle_profile"


def upgrade():
    op.create_table(
        "recovery_proposals",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("case_id", sa.Integer(), sa.ForeignKey("recovery_cases.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("session_id", sa.Integer(), nullable=False),
        sa.Column("original_vehicle_id", sa.Integer(), sa.ForeignKey("vehicles.id"), nullable=False),
        sa.Column("original_instructor_id", sa.Integer(), sa.ForeignKey("instructors.id")),
        sa.Column("original_start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("original_end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("vehicle_id", sa.Integer(), sa.ForeignKey("vehicles.id"), nullable=False),
        sa.Column("instructor_id", sa.Integer(), sa.ForeignKey("instructors.id")),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_by_id", sa.Integer(), sa.ForeignKey("operations_accounts.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("status IN ('pending', 'declined', 'applied', 'superseded', 'stale')", name="ck_recovery_proposals_valid_status"),
    )
    op.create_index("ix_recovery_proposals_case_session", "recovery_proposals", ["case_id", "session_id", "created_at"])
    op.create_table(
        "recovery_proposal_seats",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("proposal_id", sa.Integer(), sa.ForeignKey("recovery_proposals.id", ondelete="CASCADE"), nullable=False),
        sa.Column("booking_id", sa.Integer(), sa.ForeignKey("bookings.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("student_id", sa.Integer(), sa.ForeignKey("students.id")),
        sa.Column("original_vehicle_id", sa.Integer(), sa.ForeignKey("vehicles.id"), nullable=False),
        sa.Column("original_instructor_id", sa.Integer(), sa.ForeignKey("instructors.id")),
        sa.Column("original_start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("original_end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("proposed_start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("proposed_end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decision", sa.String(16), nullable=False),
        sa.Column("responded_at", sa.DateTime(timezone=True)),
        sa.Column("responded_by_account_id", sa.Uuid(), sa.ForeignKey("accounts.id")),
        sa.CheckConstraint("decision IN ('pending', 'accepted', 'declined', 'not_required')", name="ck_recovery_proposal_seats_valid_decision"),
        sa.UniqueConstraint("proposal_id", "booking_id", name="uq_recovery_proposal_seat"),
    )
    op.create_index("ix_recovery_proposal_seats_student", "recovery_proposal_seats", ["student_id", "decision"])


def downgrade():
    op.drop_table("recovery_proposal_seats")
    op.drop_table("recovery_proposals")
