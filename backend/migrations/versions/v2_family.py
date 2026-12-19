"""Add the parent role, guardian links, activation invitations, enrolment signatures and lead qualification."""

import sqlalchemy as sa
from alembic import op

revision = "v2_family"
down_revision = "0007_booking_preferences"
branch_labels = None
depends_on = None

ACCOUNT_ROLES = ("student", "parent", "instructor", "manager", "technical_staff", "administrator")


def upgrade() -> None:
    op.drop_constraint(op.f("ck_accounts_account_role"), "accounts", type_="check")
    op.create_check_constraint(
        op.f("ck_accounts_account_role"), "accounts",
        "role IN (" + ", ".join(f"'{role}'" for role in ACCOUNT_ROLES) + ")",
    )

    op.create_table(
        "parent_links",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("parent_profile_id", sa.Integer(), nullable=False),
        sa.Column("student_id", sa.Integer(), nullable=False),
        sa.Column("relation", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=12), server_default="active", nullable=False),
        sa.Column("authorized_by", sa.String(length=12), nullable=False),
        sa.Column("authorized_by_account_id", sa.Uuid(), nullable=False),
        sa.Column("consent_note", sa.String(length=500), nullable=True),
        sa.Column("contact_phone", sa.String(length=18), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by_account_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint("authorized_by IN ('student', 'staff')", name=op.f("ck_parent_links_authorized_by")),
        sa.CheckConstraint("relation IN ('mother', 'father', 'guardian', 'other')", name=op.f("ck_parent_links_relation")),
        sa.CheckConstraint("status IN ('active', 'revoked')", name=op.f("ck_parent_links_status")),
        sa.ForeignKeyConstraint(["authorized_by_account_id"], ["accounts.id"],
                                name=op.f("fk_parent_links_authorized_by_account_id_accounts")),
        sa.ForeignKeyConstraint(["parent_profile_id"], ["operations_accounts.id"],
                                name=op.f("fk_parent_links_parent_profile_id_operations_accounts")),
        sa.ForeignKeyConstraint(["revoked_by_account_id"], ["accounts.id"],
                                name=op.f("fk_parent_links_revoked_by_account_id_accounts")),
        sa.ForeignKeyConstraint(["student_id"], ["students.id"], name=op.f("fk_parent_links_student_id_students")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_parent_links")),
        sa.UniqueConstraint("parent_profile_id", "student_id",
                            name=op.f("uq_parent_links_parent_profile_id_student_id")),
    )
    op.create_index(op.f("ix_parent_links_parent_profile_id"), "parent_links", ["parent_profile_id"])
    op.create_index("ix_parent_links_student_id_status", "parent_links", ["student_id", "status"])

    op.create_table(
        "account_invitations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("token_digest", sa.String(length=64), nullable=False),
        sa.Column("purpose", sa.String(length=12), nullable=False),
        sa.Column("operations_id", sa.Integer(), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_account_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("purpose IN ('student', 'parent')", name=op.f("ck_account_invitations_purpose")),
        sa.ForeignKeyConstraint(["created_by_account_id"], ["accounts.id"],
                                name=op.f("fk_account_invitations_created_by_account_id_accounts")),
        sa.ForeignKeyConstraint(["operations_id"], ["operations_accounts.id"],
                                name=op.f("fk_account_invitations_operations_id_operations_accounts")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_account_invitations")),
        sa.UniqueConstraint("token_digest", name=op.f("uq_account_invitations_token_digest")),
    )
    op.create_index("ix_account_invitations_operations_id", "account_invitations", ["operations_id"])

    op.create_table(
        "enrolment_signatures",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("student_id", sa.Integer(), nullable=False),
        sa.Column("form_version", sa.String(length=32), nullable=False),
        sa.Column("form_sha256", sa.String(length=64), nullable=False),
        sa.Column("signer_name", sa.String(length=120), nullable=False),
        sa.Column("signer_relation", sa.String(length=12), nullable=False),
        sa.Column("signature_png", sa.LargeBinary(), nullable=False),
        sa.Column("recorded_by_account_id", sa.Uuid(), nullable=False),
        sa.Column("signed_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("signer_relation IN ('self', 'parent', 'guardian')",
                           name=op.f("ck_enrolment_signatures_signer_relation")),
        sa.ForeignKeyConstraint(["recorded_by_account_id"], ["accounts.id"],
                                name=op.f("fk_enrolment_signatures_recorded_by_account_id_accounts")),
        sa.ForeignKeyConstraint(["student_id"], ["students.id"],
                                name=op.f("fk_enrolment_signatures_student_id_students")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_enrolment_signatures")),
    )
    op.create_index(op.f("ix_enrolment_signatures_student_id"), "enrolment_signatures", ["student_id"])

    op.add_column("enquiries", sa.Column("vehicle_preference", sa.String(length=16), nullable=True))
    op.add_column("enquiries", sa.Column("licence_status", sa.String(length=16), nullable=True))
    op.add_column("enquiries", sa.Column("timing_preference", sa.String(length=160), nullable=True))
    op.add_column("enquiries", sa.Column("pickup_preference", sa.String(length=240), nullable=True))
    op.add_column("enquiries", sa.Column("closed_reason", sa.String(length=500), nullable=True))
    op.add_column("enquiries", sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("enquiries", sa.Column("assigned_to_id", sa.Integer(), nullable=True))
    op.add_column("enquiries", sa.Column("trial_converted_at", sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key(op.f("fk_enquiries_assigned_to_id_operations_accounts"), "enquiries",
                          "operations_accounts", ["assigned_to_id"], ["id"])
    op.create_check_constraint(
        op.f("ck_enquiries_valid_vehicle_preference"), "enquiries",
        "vehicle_preference IS NULL OR vehicle_preference IN ('two_wheeler', 'four_wheeler', 'both', 'undecided')",
    )
    op.create_check_constraint(
        op.f("ck_enquiries_valid_licence_status"), "enquiries",
        "licence_status IS NULL OR licence_status IN ('none', 'learner', 'driving', 'unknown')",
    )
    # Trials recorded before this revision were converted from enquiries that still say 'trial'.
    op.execute("UPDATE enquiries SET trial_converted_at = converted_at "
               "WHERE converted_kind = 'trial' AND trial_converted_at IS NULL")


def downgrade() -> None:
    bind = op.get_bind()
    if bind.execute(sa.text("SELECT 1 FROM accounts WHERE role = 'parent' LIMIT 1")).first():
        raise RuntimeError("Remove or convert parent accounts before downgrading v2_family.")
    op.drop_constraint(op.f("ck_enquiries_valid_licence_status"), "enquiries", type_="check")
    op.drop_constraint(op.f("ck_enquiries_valid_vehicle_preference"), "enquiries", type_="check")
    op.drop_constraint(op.f("fk_enquiries_assigned_to_id_operations_accounts"), "enquiries", type_="foreignkey")
    for column in ("trial_converted_at", "assigned_to_id", "closed_at", "closed_reason",
                   "pickup_preference", "timing_preference", "licence_status", "vehicle_preference"):
        op.drop_column("enquiries", column)

    op.drop_index(op.f("ix_enrolment_signatures_student_id"), table_name="enrolment_signatures")
    op.drop_table("enrolment_signatures")
    op.drop_index("ix_account_invitations_operations_id", table_name="account_invitations")
    op.drop_table("account_invitations")
    op.drop_index("ix_parent_links_student_id_status", table_name="parent_links")
    op.drop_index(op.f("ix_parent_links_parent_profile_id"), table_name="parent_links")
    op.drop_table("parent_links")

    op.drop_constraint(op.f("ck_accounts_account_role"), "accounts", type_="check")
    op.create_check_constraint(
        op.f("ck_accounts_account_role"), "accounts",
        "role IN ('student', 'instructor', 'manager', 'technical_staff', 'administrator')",
    )
