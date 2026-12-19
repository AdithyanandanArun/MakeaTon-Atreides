"""Create the first administrator interactively after applying migrations."""

from getpass import getpass
import argparse
import os

from sqlalchemy import select

from fastapi import HTTPException
from pydantic import ValidationError

from app.db.session import SessionLocal
from app.modules.identity.models import Account, Role
from app.modules.identity.schemas import Signup
from app.modules.identity.service import create_account


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--from-env", action="store_true")
    from_env = parser.parse_args().from_env
    try:
        if from_env:
            with SessionLocal() as db:
                if db.scalar(select(Account.id).where(Account.role == Role.ADMINISTRATOR).limit(1)):
                    return
        data = Signup(
            email=os.environ.get("FIRSTGEAR_ADMIN_EMAIL", "") if from_env else input("Administrator email: "),
            display_name="Administrator" if from_env else input("Display name: "),
            password=os.environ.get("FIRSTGEAR_ADMIN_PASSWORD", "") if from_env else getpass("Initial password: "),
        )
        with SessionLocal() as db:
            account = create_account(db, data, Role.ADMINISTRATOR)
    except ValidationError as exc:
        fields = ", ".join(str(error["loc"][0]) for error in exc.errors())
        raise SystemExit(f"Check these fields: {fields}") from None
    except HTTPException as exc:
        raise SystemExit(exc.detail) from None
    print(f"Created administrator {account.email}.")


if __name__ == "__main__":
    main()
