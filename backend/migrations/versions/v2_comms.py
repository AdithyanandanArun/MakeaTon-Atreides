"""Transactional delivery queue, callback log, consent and scheduling event receipts."""
import sqlalchemy as sa
from alembic import op

revision = "v2_comms"
down_revision = "0007_booking_preferences"
branch_labels = None
depends_on = None

OLD = "'registration','document_review','resource_assignment','lesson_booking','lesson_cancellation','instructor_reassignment','test_appointment','payment_reminder'"
NEW = OLD + ",'fleet_alert','callback','lesson_reminder','lesson_rescheduled'"


def _change_constraint(events):
    # The V1 migration used an explicit name in addition to the naming convention.
    checks = sa.inspect(op.get_bind()).get_check_constraints("notifications")
    for check in checks:
        if "event_type" in check["sqltext"]:
            op.drop_constraint(op.f(check["name"]), "notifications", type_="check")
    op.create_check_constraint("notification_event_type_valid", "notifications", f"event_type IN ({events})")


def upgrade():
    _change_constraint(NEW)
    op.add_column("notification_deliveries", sa.Column("attempts", sa.Integer, nullable=False, server_default="0"))
    op.add_column("notification_deliveries", sa.Column("next_attempt_at", sa.DateTime(timezone=True)))
    op.add_column("notification_deliveries", sa.Column("history", sa.JSON, nullable=False, server_default="[]"))
    op.create_index("ix_notification_deliveries_next_attempt_at", "notification_deliveries", ["next_attempt_at"])
    op.create_table("communication_preferences",
        sa.Column("user_id", sa.Integer, sa.ForeignKey("operations_accounts.id"), primary_key=True),
        sa.Column("whatsapp", sa.Boolean, nullable=False),
        sa.Column("lesson_reminders", sa.Boolean, nullable=False))
    op.create_table("communication_calls",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("student_id", sa.Integer, sa.ForeignKey("students.id"), index=True),
        sa.Column("enquiry_id", sa.Integer, sa.ForeignKey("enquiries.id"), index=True),
        sa.Column("booking_id", sa.Integer, sa.ForeignKey("bookings.id")),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("operations_accounts.id"), nullable=False),
        sa.Column("closed_by", sa.Integer, sa.ForeignKey("operations_accounts.id")),
        sa.Column("purpose", sa.String(25), nullable=False),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("outcome", sa.String(500)),
        sa.Column("closed_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('scheduled','completed','failed','cancelled')", name="call_status"),
        sa.CheckConstraint("(student_id IS NULL) <> (enquiry_id IS NULL)", name="call_target"))
    op.create_index("ix_calls_status_due", "communication_calls", ["status", "scheduled_at"])
    op.create_table("communication_event_receipts",
        sa.Column("event_id", sa.Integer, sa.ForeignKey("scheduling_events.id"), primary_key=True),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=False))
    # Do not replay historic events when upgrading an existing school.
    op.execute("INSERT INTO communication_event_receipts (event_id, processed_at) SELECT id, CURRENT_TIMESTAMP FROM scheduling_events")


def downgrade():
    for table in ("communication_event_receipts", "communication_calls", "communication_preferences"):
        op.drop_table(table)
    op.drop_index("ix_notification_deliveries_next_attempt_at", table_name="notification_deliveries")
    for column in ("history", "next_attempt_at", "attempts"):
        op.drop_column("notification_deliveries", column)
    op.execute("UPDATE notifications SET event_type = 'lesson_booking' WHERE event_type IN ('lesson_reminder','lesson_rescheduled')")
    op.execute("UPDATE notifications SET event_type = 'registration' WHERE event_type IN ('callback','fleet_alert')")
    _change_constraint(OLD)
