"""Store accounts, revocable browser sessions, guardian links and activation invitations."""

from datetime import datetime
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    Uuid,
    false,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Role(StrEnum):
    STUDENT = "student"
    PARENT = "parent"
    INSTRUCTOR = "instructor"
    MANAGER = "manager"
    TECHNICAL_STAFF = "technical_staff"
    ADMINISTRATOR = "administrator"


# Roles that may register learners, review documents and manage enquiries.
REGISTRATION_ROLES = (Role.ADMINISTRATOR, Role.MANAGER, Role.TECHNICAL_STAFF)


class OperationsAccount(Base):
    """Numeric identity shared by fleet, billing, scheduling and converted leads."""
    __tablename__ = "operations_accounts"

    id: Mapped[int] = mapped_column(primary_key=True)
    preferred_windows: Mapped[list[dict] | None] = mapped_column(JSON(none_as_null=True))
    name: Mapped[str]
    email: Mapped[str | None] = mapped_column(unique=True)
    role: Mapped[str]
    active: Mapped[bool] = mapped_column(default=True)


def operations_role(role: Role) -> str:
    return {Role.ADMINISTRATOR: "manager", Role.TECHNICAL_STAFF: "staff"}.get(role, role.value)


class Account(Base):
    __tablename__ = "accounts"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    operations_id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id"), unique=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    display_name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[Role] = mapped_column(Enum(
        Role, name="account_role", native_enum=False, create_constraint=True,
        values_callable=lambda roles: [role.value for role in roles],
    ))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Set while the password is a manager-issued temporary one; cleared by the owner's password change.
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    temporary_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    employee_phone: Mapped[str | None] = mapped_column(String(24))


class LoginSession(Base):
    __tablename__ = "login_sessions"

    token_digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[UUID] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), index=True,
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class PasswordReset(Base):
    __tablename__ = "password_resets"

    account_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    token_digest: Mapped[str] = mapped_column(String(64), unique=True)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ParentLink(Base):
    """An explicit, revocable authorization for a parent/guardian profile to see one learner.

    Links point at the guardian's operations profile so a link can exist before the
    guardian activates an account. Revoked links are kept for history.
    """

    __tablename__ = "parent_links"
    __table_args__ = (
        UniqueConstraint("parent_profile_id", "student_id", name="uq_parent_links_parent_profile_id_student_id"),
        CheckConstraint("relation IN ('mother', 'father', 'guardian', 'other')", name="relation"),
        CheckConstraint("status IN ('active', 'revoked')", name="status"),
        CheckConstraint("authorized_by IN ('student', 'staff')", name="authorized_by"),
        Index("ix_parent_links_student_id_status", "student_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    parent_profile_id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id"), index=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"))
    relation: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(12), default="active", server_default="active")
    authorized_by: Mapped[str] = mapped_column(String(12))
    authorized_by_account_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"))
    consent_note: Mapped[str | None] = mapped_column(String(500))
    contact_phone: Mapped[str | None] = mapped_column(String(18))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by_account_id: Mapped[UUID | None] = mapped_column(ForeignKey("accounts.id"))


class AccountInvitation(Base):
    """A single-use activation link for a learner or guardian profile. Only the digest is stored."""

    __tablename__ = "account_invitations"
    __table_args__ = (
        CheckConstraint("purpose IN ('student', 'parent')", name="purpose"),
        Index("ix_account_invitations_operations_id", "operations_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    token_digest: Mapped[str] = mapped_column(String(64), unique=True)
    purpose: Mapped[str] = mapped_column(String(12))
    operations_id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id"))
    email: Mapped[str | None] = mapped_column(String(254))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by_account_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
