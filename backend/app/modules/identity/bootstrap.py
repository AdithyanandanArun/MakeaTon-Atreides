"""Create the first administrator interactively after applying migrations."""

from getpass import getpass

from fastapi import HTTPException
from pydantic import ValidationError

from app.db.session import SessionLocal
from app.modules.identity.models import Role
from app.modules.identity.schemas import Signup
from app.modules.identity.service import create_account


def main() -> None:
    try:
        data = Signup(
            email=input("Administrator email: "),
            display_name=input("Display name: "),
            password=getpass("Initial password: "),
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
