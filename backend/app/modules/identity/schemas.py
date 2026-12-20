"""Validate account and session requests and expose a public account shape."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    SecretStr,
    StringConstraints,
    model_validator,
)

from app.modules.identity.models import Role

NewPassword = Annotated[SecretStr, StringConstraints(min_length=15, max_length=128)]
DisplayName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Email = Annotated[EmailStr, StringConstraints(max_length=254)]


class Signup(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Email
    display_name: DisplayName
    password: NewPassword


class AccountCreate(Signup):
    student_id: int | None = Field(default=None, gt=0)
    role: Role


class Login(BaseModel):
    email: Email
    password: Annotated[SecretStr, StringConstraints(min_length=1, max_length=128)]


class PasswordChange(BaseModel):
    current_password: Annotated[SecretStr, StringConstraints(min_length=1, max_length=128)]
    new_password: NewPassword


class AccountUpdate(BaseModel):
    role: Role
    active: bool


class AccountView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    operations_id: int
    email: Email
    display_name: str
    role: Role
    active: bool
    must_change_password: bool = False
    employee_phone: str | None = None


ClockTime = Annotated[str, Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")]


class PreferredWindow(BaseModel):
    weekdays: set[Annotated[int, Field(ge=0, le=6)]] = Field(min_length=1, max_length=7)
    start: ClockTime
    end: ClockTime

    @model_validator(mode="after")
    def ordered_hours(self):
        if self.start >= self.end:
            raise ValueError("End time must be later than start time.")
        return self


class BookingPreferences(BaseModel):
    windows: list[PreferredWindow] = Field(max_length=14)


class BookingPreferencesView(BookingPreferences):
    windows: list[PreferredWindow] = Field(max_length=100)
    configured: bool
    timezone: str


class TechnicalStaffUpdate(BaseModel):
    active: bool


class InvitationPreview(BaseModel):
    """What an activation link holder may see before choosing a password."""

    purpose: Literal["student", "parent"]
    display_name: str
    email: Email | None
    expires_at: datetime


class InvitationActivate(BaseModel):
    email: Email
    password: NewPassword


class InvitationIssued(BaseModel):
    """Returned once to the issuing staff member; the token is never stored in plain text."""

    id: int
    purpose: Literal["student", "parent"]
    token: str
    expires_at: datetime
    email: str | None


class DirectoryEntry(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    operations_id: int
    display_name: str
    email: str
    role: Role
    active: bool


class DirectoryAccessUpdate(BaseModel):
    """Learners and guardians can be suspended without deleting their history."""

    active: bool


class TemporaryPasswordInput(BaseModel):
    """Email is needed only when the walk-in profile has none yet."""

    model_config = ConfigDict(extra="forbid")

    email: Email | None = None


class TemporaryPasswordIssued(BaseModel):
    """Returned once to the issuing manager; only a hash is stored."""

    account_id: UUID
    email: str
    password: str
    expires_at: datetime
