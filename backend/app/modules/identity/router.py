"""Expose account, authentication and session management endpoints."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from sqlalchemy import func, select

from app.api.contracts import Page
from app.api.dependencies import CurrentUser, DatabaseSession, SessionToken, require_roles
from app.core.config import get_settings
from app.core.pagination import Pagination
from app.core.security import SESSION_COOKIE
from app.modules.identity import service
from app.modules.identity.models import Account, Role
from app.modules.identity.schemas import AccountCreate, AccountUpdate, AccountView, Login, PasswordChange, Signup

def disable_auth_response_caching(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(
    prefix="/auth", tags=["identity"], dependencies=[Depends(disable_auth_response_caching)],
)
administrator = require_roles(Role.ADMINISTRATOR)
Administrator = Annotated[Account, Depends(administrator)]


@router.post("/signup", status_code=201, response_model=AccountView)
def signup(data: Signup, db: DatabaseSession):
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
def me(account: CurrentUser):
    return account


@router.put("/password", status_code=204)
def change_password(data: PasswordChange, account: CurrentUser, db: DatabaseSession, response: Response):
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
