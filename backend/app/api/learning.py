"""Translate the shared, authenticated session for learning and assessment endpoints."""
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Callable
from fastapi import Depends, HTTPException, status

from app.api.dependencies import CurrentUser as AccountUser, DatabaseSession
from app.modules.dashboard.live import instructor_students

class UserRole(StrEnum):
    """Canonical FirstGear role vocabulary shared across feature branches."""

    STUDENT = "student"
    INSTRUCTOR = "instructor"
    MANAGER = "manager"
    TECHNICAL_STAFF = "technical_staff"
    ADMIN = "admin"
    PARENT = "parent"


STAFF_ROLES: frozenset[UserRole] = frozenset({
    UserRole.INSTRUCTOR,
    UserRole.MANAGER,
    UserRole.TECHNICAL_STAFF,
    UserRole.ADMIN,
})

LEARNING_AUTHOR_ROLES: frozenset[UserRole] = frozenset({
    UserRole.INSTRUCTOR,
    UserRole.MANAGER,
    UserRole.TECHNICAL_STAFF,
    UserRole.ADMIN,
})


@dataclass(frozen=True, slots=True)
class AuthenticatedUser:
    """Verified actor for learning requests."""

    user_id: str
    role: UserRole
    student_id: str | None = None
    full_name: str | None = None
    email: str | None = None
    assigned_students: frozenset[str] | None = None

    @property
    def effective_student_id(self) -> str | None:
        if self.student_id:
            return self.student_id
        if self.role == UserRole.STUDENT:
            return self.user_id
        return None



def get_current_user(account: AccountUser, db: DatabaseSession) -> AuthenticatedUser:
    role = UserRole.ADMIN if account.role == "administrator" else UserRole(account.role)
    assigned = frozenset(instructor_students(db, account.operations_id)) if role == UserRole.INSTRUCTOR else None
    return AuthenticatedUser(assigned_students=assigned, user_id=str(account.operations_id), role=role,
                             full_name=account.display_name, email=account.email)


CurrentUser = Annotated[AuthenticatedUser, Depends(get_current_user)]


def require_roles(*allowed_roles: UserRole) -> Callable[[AuthenticatedUser], AuthenticatedUser]:
    """Dependency factory enforcing that the current user holds an allowed role."""
    allowed = frozenset(allowed_roles)

    def _checker(user: Annotated[AuthenticatedUser, Depends(get_current_user)]) -> AuthenticatedUser:
        if user.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to perform this action.",
            )
        return user

    return _checker


def assert_student_self_or_staff(user: AuthenticatedUser, target_student_id: str) -> None:
    """Ensure students can only access their own records while staff can view authorized students."""
    if user.role == UserRole.INSTRUCTOR and user.assigned_students is not None:
        if target_student_id not in user.assigned_students:
            raise HTTPException(403, "This student is not assigned to you.")
    if user.role in STAFF_ROLES:
        return
    if user.role == UserRole.STUDENT and user.effective_student_id == target_student_id:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Students may only access their own records.",
    )
