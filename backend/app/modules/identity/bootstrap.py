"""Create the first administrator interactively after applying migrations.

With ``--from-env`` the email and password come from ``FIRSTGEAR_ADMIN_EMAIL`` and
``FIRSTGEAR_ADMIN_PASSWORD`` and nothing happens once any administrator exists.
Setting ``FIRSTGEAR_ADMIN_RESET=1`` as well recovers a hosted school whose
administrator password is lost: the named administrator's password is replaced and
their sessions revoked, or that administrator is created if the email is unused.
Remove the reset variable after one successful start.
"""

import argparse
import os
from getpass import getpass

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import func, select

from app.core.security import password_hash
from app.db.session import SessionLocal
from app.modules.identity.models import Account, Role
from app.modules.identity.schemas import Signup
from app.modules.identity.service import create_account, lock_initial_owner_setup, owner_exists, revoke_account_sessions


def reset_requested() -> bool:
    return os.environ.get("FIRSTGEAR_ADMIN_RESET", "").strip().lower() in {"1", "true", "yes"}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--from-env", action="store_true")
    from_env = parser.parse_args().from_env
    reset = from_env and reset_requested()
    try:
        if from_env and not reset:
            with SessionLocal() as db:
                if db.scalar(select(Account.id).where(Account.role == Role.ADMINISTRATOR).limit(1)):
                    return
        data = Signup(
            email=os.environ.get("FIRSTGEAR_ADMIN_EMAIL", "") if from_env else input("Administrator email: "),
            display_name="Administrator" if from_env else input("Display name: "),
            password=os.environ.get("FIRSTGEAR_ADMIN_PASSWORD", "") if from_env else getpass("Initial password: "),
        )
        with SessionLocal() as db:
            lock_initial_owner_setup(db)
            if from_env and not reset and owner_exists(db):
                return
            if reset:
                existing = db.scalar(
                    select(Account).where(func.lower(Account.email) == data.email.lower()).with_for_update()
                )
                if existing is not None:
                    if existing.role != Role.ADMINISTRATOR:
                        raise SystemExit("FIRSTGEAR_ADMIN_EMAIL belongs to a non-administrator. No changes made.")
                    existing.password_hash = password_hash.hash(data.password.get_secret_value())
                    existing.active = True
                    existing.must_change_password = False
                    existing.temporary_expires_at = None
                    revoke_account_sessions(db, existing.id)
                    db.commit()
                    print(f"Reset administrator {existing.email}. Remove FIRSTGEAR_ADMIN_RESET.")
                    return
            account = create_account(db, data, Role.ADMINISTRATOR)
    except ValidationError as exc:
        fields = ", ".join(str(error["loc"][0]) for error in exc.errors())
        raise SystemExit(f"Check these fields: {fields}") from None
    except HTTPException as exc:
        raise SystemExit(exc.detail) from None
    print(f"Created administrator {account.email}.")


if __name__ == "__main__":
    main()
