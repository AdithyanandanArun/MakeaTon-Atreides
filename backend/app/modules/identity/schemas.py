"""Validate account and session requests and expose a public account shape."""

from typing import Annotated
from uuid import UUID

from pydantic import Field, BaseModel, ConfigDict, EmailStr, SecretStr, StringConstraints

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
