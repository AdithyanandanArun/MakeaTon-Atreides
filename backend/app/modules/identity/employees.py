"""Provision employee access and the first payroll rate in one transaction."""
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy.orm import Session

from app.core.security import new_session_token, password_hash
from app.modules.audit.models import InstructorAccountLink
from app.modules.audit.service import record_change
from app.modules.billing.models import InstructorRate
from app.modules.identity.models import Account, Role
from app.modules.identity.schemas import DisplayName, Email, Signup, TemporaryPasswordIssued
from app.modules.identity.service import create_account, revoke_account_sessions
from app.modules.identity.temporary import TEMPORARY_LIFETIME
from app.modules.instructors.api import InstructorDetails
from app.modules.instructors.models import Instructor
from app.modules.reports.models import StaffRate

EMPLOYEE_ROLES = (Role.MANAGER, Role.TECHNICAL_STAFF, Role.INSTRUCTOR)


class EmployeeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName
    email: Email
    phone: Annotated[str, StringConstraints(
        strip_whitespace=True, pattern=r"^\+?[0-9][0-9 ()-]{4,21}[0-9]$"
    )] | None = None
    role: Literal[Role.MANAGER, Role.TECHNICAL_STAFF, Role.INSTRUCTOR]
    hourly_rate: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    instructor: InstructorDetails | None = None

    @model_validator(mode="after")
    def validate_instructor_profile(self):
        if self.role == Role.INSTRUCTOR:
            if self.instructor is None:
                raise ValueError("Enter the instructor’s qualifications, vehicle categories and working hours.")
            if self.instructor.opens >= self.instructor.closes:
                raise ValueError("The instructor’s closing time must be after the opening time.")
        elif self.instructor is not None:
            raise ValueError("Instructor details are only for instructor accounts.")
        return self


def _credential(account: Account, password: str, expires_at: datetime) -> TemporaryPasswordIssued:
    return TemporaryPasswordIssued(
        account_id=account.id, email=account.email, password=password, expires_at=expires_at,
    )


def provision(db: Session, owner: Account, data: EmployeeCreate) -> TemporaryPasswordIssued:
    password = new_session_token()
    now = datetime.now(UTC)
    expires_at = now + TEMPORARY_LIFETIME
    account = create_account(
        db, Signup(email=data.email, display_name=data.display_name, password=password),
        data.role, owner.id, commit=False, temporary_expires_at=expires_at,
    )
    account.employee_phone = data.phone
    if data.instructor is not None:
        db.add(Instructor(id=account.operations_id, **data.instructor.model_dump(mode="json")))
        db.flush()
        db.add(InstructorAccountLink(account_id=account.id, instructor_id=account.operations_id))
        db.add(InstructorRate(instructor_id=account.operations_id, hourly_rate=data.hourly_rate,
                              effective_from=now, created_by_id=owner.operations_id))
    else:
        db.add(StaffRate(staff_id=account.operations_id, hourly_rate=data.hourly_rate,
                         effective_from=now, created_by_id=owner.operations_id))
    record_change(db, owner.id, "account.temporary_password_issued", "account", account.id)
    result = _credential(account, password, expires_at)
    db.commit()
    return result


def reset_password(db: Session, owner: Account, account_id: UUID) -> TemporaryPasswordIssued:
    account = db.get(Account, account_id, with_for_update=True)
    if account is None or account.role not in EMPLOYEE_ROLES:
        raise HTTPException(404, "Employee account not found.")
    if not account.active:
        raise HTTPException(409, "Activate this employee before resetting their password.")
    password = new_session_token()
    expires_at = datetime.now(UTC) + TEMPORARY_LIFETIME
    account.password_hash = password_hash.hash(password)
    account.must_change_password = True
    account.temporary_expires_at = expires_at
    revoke_account_sessions(db, account.id)
    record_change(db, owner.id, "account.temporary_password_reset", "account", account.id)
    result = _credential(account, password, expires_at)
    db.commit()
    return result
