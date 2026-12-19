"""Enquiry intake: phone digits for search, per-enquiry history and provider import references."""
import sqlalchemy as sa
from alembic import op

revision = "v3_intakev3"
down_revision = "v2_assurance"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("enquiries", sa.Column("phone_digits", sa.String(32), nullable=False, server_default=""))
    enquiries = sa.table("enquiries", sa.column("id", sa.Integer), sa.column("phone", sa.String),
                         sa.column("phone_digits", sa.String))
    bind = op.get_bind()
    for row in bind.execute(sa.select(enquiries.c.id, enquiries.c.phone)).all():
        digits = "".join(character for character in row.phone or "" if character.isdecimal())
        bind.execute(enquiries.update().where(enquiries.c.id == row.id).values(phone_digits=digits))
    op.create_index(op.f("ix_enquiries_phone_digits"), "enquiries", ["phone_digits"])

    op.create_table(
        "enquiry_events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("enquiry_id", sa.Integer, sa.ForeignKey("enquiries.id"), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("channel", sa.String(16)),
        sa.Column("direction", sa.String(8)),
        sa.Column("outcome", sa.String(24)),
        sa.Column("summary", sa.Text),
        sa.Column("provider", sa.String(32)),
        sa.Column("external_id", sa.String(160)),
        sa.Column("actor_id", sa.Integer, sa.ForeignKey("operations_accounts.id")),
        sa.Column("details", sa.JSON),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "kind IN ('created', 'contact', 'import', 'updated', 'closed', 'reopened', 'converted')",
            name=op.f("ck_enquiry_events_valid_kind")),
        sa.CheckConstraint(
            "channel IS NULL OR channel IN ('call', 'whatsapp', 'sms', 'email', 'walk_in', 'other')",
            name=op.f("ck_enquiry_events_valid_channel")),
        sa.CheckConstraint("direction IS NULL OR direction IN ('inbound', 'outbound')",
                           name=op.f("ck_enquiry_events_valid_direction")),
    )
    op.create_index("ix_enquiry_events_enquiry_id_occurred_at", "enquiry_events", ["enquiry_id", "occurred_at"])

    op.create_table(
        "enquiry_external_refs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("external_id", sa.String(160), nullable=False),
        sa.Column("enquiry_id", sa.Integer, sa.ForeignKey("enquiries.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("provider", "external_id", name=op.f("uq_enquiry_external_refs_provider_external_id")),
    )
    op.create_index(op.f("ix_enquiry_external_refs_enquiry_id"), "enquiry_external_refs", ["enquiry_id"])

    # Existing leads get a "created" entry so every enquiry's history starts from its first record.
    op.execute(
        "INSERT INTO enquiry_events (enquiry_id, kind, direction, actor_id, occurred_at, details) "
        "SELECT id, 'created', 'inbound', created_by_id, created_at, '{\"backfilled\": true}' FROM enquiries"
    )


def downgrade():
    op.drop_table("enquiry_external_refs")
    op.drop_table("enquiry_events")
    op.drop_index(op.f("ix_enquiries_phone_digits"), table_name="enquiries")
    op.drop_column("enquiries", "phone_digits")
