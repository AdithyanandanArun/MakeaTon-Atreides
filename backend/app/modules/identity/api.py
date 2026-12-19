from datetime import UTC, datetime, timedelta
from typing import Literal
import jwt
from fastapi import APIRouter, HTTPException
from pwdlib import PasswordHash
from sqlalchemy import select
from pydantic import BaseModel, Field
from app.api.dependencies import DatabaseSession, CurrentUser, staff, signing_key
from app.core.config import get_settings
from app.modules.students.models import Student
from .models import Account

router = APIRouter()
passwords = PasswordHash.recommended()


class Credentials(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+$")
    password: str = Field(min_length=10, max_length=256)


class NewAccount(Credentials):
    name: str = Field(min_length=1)
    role: Literal["manager", "staff", "instructor", "student"]
    student_id: int | None = None


def public(a):
    return dict(id=a.id, name=a.name, email=a.email, role=a.role, active=a.active)


@router.post("/login")
def login(data: Credentials, db: DatabaseSession):
    account = db.scalar(
        select(Account).filter_by(email=data.email.lower(), active=True)
    )
    if (
        not account
        or not account.password_hash
        or not passwords.verify(data.password, account.password_hash)
    ):
        raise HTTPException(401, "Invalid email or password.")
    expires = datetime.now(UTC) + timedelta(
        minutes=get_settings().access_token_expire_minutes
    )
    return dict(
        user=public(account),
        token=jwt.encode(
            {"sub": str(account.id), "exp": expires}, signing_key(), algorithm="HS256"
        ),
    )


@router.get("/accounts")
def accounts(db: DatabaseSession, user: CurrentUser):
    staff(user, True)
    return [public(a) for a in db.scalars(select(Account).order_by(Account.id))]


@router.post("/accounts")
def add(data: NewAccount, db: DatabaseSession, user: CurrentUser):
    staff(user, True)
    if data.role == "student":
        a = db.get(Account, data.student_id) if data.student_id else None
        if not a or a.role != "student" or a.email or not db.get(Student, a.id):
            raise HTTPException(422, "Select a converted student without a login.")
    else:
        a = Account(name=data.name, role=data.role)
    a.email = data.email.lower()
    a.password_hash = passwords.hash(data.password)
    db.add(a)
    db.commit()
    return public(a)


@router.patch("/accounts/{account_id}")
def toggle(account_id: int, active: bool, db: DatabaseSession, user: CurrentUser):
    staff(user, True)
    account = db.get(Account, account_id)
    if not account or account_id == user.id:
        raise HTTPException(422, "Choose another account.")
    account.active = active
    db.commit()
    return public(account)


if __name__ == "__main__":
    from getpass import getpass
    from app.db.session import SessionLocal

    with SessionLocal() as db:
        data = Credentials(
            email=input("Manager email: "),
            password=getpass("Password (10+ characters): "),
        )
        db.add(
            Account(
                name="Manager",
                email=data.email.lower(),
                role="manager",
                password_hash=passwords.hash(data.password),
            )
        )
        db.commit()
