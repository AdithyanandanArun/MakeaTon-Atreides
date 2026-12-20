"""Expose account, authentication and session management endpoints."""

from secrets import compare_digest
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import func, select

from app.api.contracts import Page
from app.api.dependencies import (
    CurrentUser,
    DatabaseSession,
    OperationsUser,
    PasswordChangeUser,
    SessionToken,
    require_roles,
)
from app.core.config import get_settings
from app.core.pagination import Pagination
from app.core.security import SESSION_COOKIE
from app.modules.identity import employees, invitations, recovery, service
from app.modules.identity.models import REGISTRATION_ROLES, Account, Role
from app.modules.identity.schemas import (
    AccountCreate,
    AccountUpdate,
    AccountView,
    BookingPreferences,
    BookingPreferencesView,
    DirectoryAccessUpdate,
    DirectoryEntry,
    InvitationActivate,
    InvitationPreview,
    Login,
    Email,
    NewPassword,
    PasswordChange,
    Signup,
    TechnicalStaffUpdate,
    TemporaryPasswordIssued,
)


def disable_auth_response_caching(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(
    prefix="/auth", tags=["identity"], dependencies=[Depends(disable_auth_response_caching)],
)
administrator = require_roles(Role.ADMINISTRATOR)
Administrator = Annotated[Account, Depends(administrator)]
RegistrationStaffAccount = Annotated[Account, Depends(require_roles(*REGISTRATION_ROLES))]


class OwnerSetupStatus(BaseModel):
    owner_exists: bool
    setup_enabled: bool


class OwnerRegistration(Signup):
    setup_code: SecretStr = Field(min_length=1, max_length=128)


class ForgotPasswordRequest(BaseModel):
    email: Email


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=43, max_length=43, pattern=r"^[A-Za-z0-9_-]+$")
    password: NewPassword


@router.post("/forgot-password", status_code=202)
def forgot_password(data: ForgotPasswordRequest, db: DatabaseSession, background_tasks: BackgroundTasks):
    settings = get_settings()
    if not recovery.delivery_enabled(settings):
        raise HTTPException(503, "Password reset email is unavailable.")
    delivery = recovery.request_reset(db, data.email)
    if delivery:
        background_tasks.add_task(recovery.send_reset_link, settings, *delivery)
    return {"message": "If an active account uses that email, a reset link will be sent."}


@router.post("/reset-password", status_code=204)
def reset_password(data: ResetPasswordRequest, db: DatabaseSession, response: Response):
    recovery.complete_reset(db, data.token, data.password.get_secret_value())
    clear_session(response)


@router.get("/owner-setup", response_model=OwnerSetupStatus)
def owner_setup_status(db: DatabaseSession):
    exists = service.owner_exists(db)
    return OwnerSetupStatus(
        owner_exists=exists,
        setup_enabled=not exists and get_settings().firstgear_owner_setup_code is not None,
    )


@router.post("/owner-setup", status_code=201, response_model=AccountView)
def register_first_owner(data: OwnerRegistration, db: DatabaseSession):
    code = get_settings().firstgear_owner_setup_code
    if code is None or not compare_digest(code.get_secret_value().encode(), data.setup_code.get_secret_value().encode()):
        raise HTTPException(403, "First-time setup requires a valid setup code.")
    service.lock_initial_owner_setup(db)
    if service.owner_exists(db):
        raise HTTPException(409, "The school already has an Owner account. Sign in to continue.")
    return service.create_account(db, data, Role.ADMINISTRATOR)


@router.post("/signup", status_code=201, response_model=AccountView)
def signup(data: Signup, db: DatabaseSession):
    if not service.owner_exists(db):
        raise HTTPException(409, "The school’s Owner must set up the first account before student registration.")
    return service.create_account(db, data, Role.STUDENT)


@router.post("/login", response_model=AccountView)
def login(data: Login, db: DatabaseSession, response: Response, previous: SessionToken):
    account = service.authenticate(db, data.email, data.password.get_secret_value())
    service.revoke_session(db, previous, commit=False)
    token, max_age = service.start_session(db, account)
    response.set_cookie(
        SESSION_COOKIE, token, max_age=max_age, httponly=True,
        secure=get_settings().session_cookie_secure, samesite="strict",
    )
    return account


def clear_session(response: Response) -> None:
    response.delete_cookie(
        SESSION_COOKIE, httponly=True, samesite="strict",
        secure=get_settings().session_cookie_secure,
    )


@router.post("/logout", status_code=204)
def logout(db: DatabaseSession, token: SessionToken, response: Response):
    service.revoke_session(db, token)
    clear_session(response)


@router.get("/me", response_model=AccountView)
def me(account: PasswordChangeUser):
    return account


@router.put("/password", status_code=204)
def change_password(data: PasswordChange, account: PasswordChangeUser, db: DatabaseSession, response: Response):
    service.change_password(
        db, account, data.current_password.get_secret_value(), data.new_password.get_secret_value(),
    )
    clear_session(response)


@router.get("/accounts", response_model=Page[AccountView])
def list_accounts(db: DatabaseSession, actor: Administrator, page: Annotated[Pagination, Depends()]):
    total = db.scalar(select(func.count()).select_from(Account))
    accounts = db.scalars(
        select(Account).order_by(Account.created_at.desc(), Account.id)
        .offset(page.offset).limit(page.page_size)
    )
    return Page[AccountView](
        items=[AccountView.model_validate(account) for account in accounts],
        total=total, page=page.page, page_size=page.page_size,
    )


@router.post("/accounts", status_code=201, response_model=AccountView)
def create_account(data: AccountCreate, db: DatabaseSession, actor: Administrator):
    return service.create_account(db, data, data.role, actor.id)


@router.put("/accounts/{account_id}", response_model=AccountView)
def update_account(account_id: UUID, data: AccountUpdate, db: DatabaseSession, actor: Administrator):
    return service.update_account(db, account_id, actor, data)


@router.post("/employees", status_code=201, response_model=TemporaryPasswordIssued)
def create_employee(data: employees.EmployeeCreate, db: DatabaseSession, actor: Administrator):
    return employees.provision(db, actor, data)


@router.post("/employees/{account_id}/temporary-password", response_model=TemporaryPasswordIssued)
def reset_employee_password(account_id: UUID, db: DatabaseSession, actor: Administrator):
    return employees.reset_password(db, actor, account_id)


PeopleManager = Annotated[Account, Depends(require_roles(Role.MANAGER, Role.ADMINISTRATOR))]


def preferences_view(profile, db):
    from app.modules.scheduling.service import settings_for

    return BookingPreferencesView(
        windows=profile.preferred_windows or [], configured=profile.preferred_windows is not None,
        timezone=settings_for(db)["timezone_name"],
    )


@router.get("/me/booking-preferences", response_model=BookingPreferencesView)
def booking_preferences(profile: OperationsUser, db: DatabaseSession):
    return preferences_view(profile, db)


@router.put("/me/booking-preferences", response_model=BookingPreferencesView)
def save_booking_preferences(data: BookingPreferences, profile: OperationsUser, db: DatabaseSession):
    from app.modules.instructors.models import StudentMatchingPreference

    profile.preferred_windows = data.model_dump(mode="json")["windows"]
    if profile.role == "student":
        matching = db.get(StudentMatchingPreference, profile.id, with_for_update=True)
        if matching:
            matching.windows = [{"weekday": day, "opens": w.start, "closes": w.end}
                                for w in data.windows for day in sorted(w.weekdays)]
    db.commit()
    return preferences_view(profile, db)


@router.get("/technical-staff", response_model=Page[AccountView])
def technical_staff(db: DatabaseSession, actor: PeopleManager, page: Annotated[Pagination, Depends()]):
    scope = select(Account).where(Account.role == Role.TECHNICAL_STAFF)
    total = db.scalar(select(func.count()).select_from(scope.subquery()))
    return Page[AccountView](
        items=[AccountView.model_validate(row) for row in db.scalars(
            scope.order_by(Account.display_name, Account.id).offset(page.offset).limit(page.page_size)
        )], total=total, page=page.page, page_size=page.page_size,
    )


@router.post("/technical-staff", status_code=201, response_model=AccountView)
def create_technical_staff(data: Signup, db: DatabaseSession, actor: PeopleManager):
    return service.create_account(db, data, Role.TECHNICAL_STAFF, actor.id)


@router.patch("/technical-staff/{account_id}", response_model=AccountView)
def update_technical_staff(account_id: UUID, data: TechnicalStaffUpdate, db: DatabaseSession, actor: PeopleManager):
    target = db.get(Account, account_id, with_for_update=True, populate_existing=True)
    if target is None or target.role != Role.TECHNICAL_STAFF:
        raise HTTPException(404, "Technical staff account not found.")
    return service.update_account(db, account_id, actor, AccountUpdate(role=target.role, active=data.active))


@router.get("/invitations/{token}", response_model=InvitationPreview)
def preview_invitation(token: str, db: DatabaseSession):
    """Show who an activation link is for without revealing any other record."""
    invitation, profile = invitations.preview(db, token)
    return InvitationPreview(
        purpose=invitation.purpose, display_name=profile.name,
        email=invitation.email, expires_at=invitation.expires_at,
    )


@router.post("/invitations/{token}/activate", status_code=201, response_model=AccountView)
def activate_invitation(token: str, data: InvitationActivate, db: DatabaseSession):
    """Let a walk-in learner or guardian choose their own password exactly once."""
    return invitations.activate(db, token, data.email, data.password.get_secret_value())


@router.get("/directory", response_model=Page[DirectoryEntry])
def directory(db: DatabaseSession, actor: RegistrationStaffAccount, page: Annotated[Pagination, Depends()],
              q: Annotated[str | None, Query(max_length=120)] = None,
              role: Role | None = None, active: bool | None = None):
    """Search learner, guardian and staff accounts without loading the whole user base."""
    scope = service.directory_scope(select(Account), q, role, active)
    total = db.scalar(select(func.count()).select_from(scope.subquery()))
    accounts = db.scalars(scope.order_by(Account.display_name, Account.id)
                          .offset(page.offset).limit(page.page_size))
    return Page[DirectoryEntry](
        items=[DirectoryEntry.model_validate(row) for row in accounts],
        total=total, page=page.page, page_size=page.page_size,
    )


@router.patch("/directory/{account_id}", response_model=DirectoryEntry)
def update_directory_access(account_id: UUID, data: DirectoryAccessUpdate, db: DatabaseSession,
                            actor: PeopleManager):
    """Managers suspend or restore learner and guardian logins; staff accounts stay under administration."""
    return DirectoryEntry.model_validate(
        service.set_learner_or_guardian_access(db, actor, account_id, data.active)
    )
