"""Store accounts and revocable browser sessions."""

from datetime import datetime
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, JSON, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Role(StrEnum):
    STUDENT = "student"
    INSTRUCTOR = "instructor"
    MANAGER = "manager"
    TECHNICAL_STAFF = "technical_staff"
    ADMINISTRATOR = "administrator"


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


class LoginSession(Base):
    __tablename__ = "login_sessions"

    token_digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[UUID] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), index=True,
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
