"""Compare phone numbers by their digits so formatting never creates duplicate learners."""

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.modules.students.models import Student

MIN_DIGITS = 8
MAX_DIGITS = 15


def digits_only(value: str) -> str:
    return "".join(character for character in value if character.isdecimal())


def same_phone(left: str, right: str) -> bool:
    """Match full numbers exactly, and numbers with and without a country code by their last digits."""
    first, second = digits_only(left), digits_only(right)
    if not first or not second:
        return False
    size = min(len(first), len(second), 10)
    if size < MIN_DIGITS:
        return first == second
    return first[-size:] == second[-size:]


def lock_phone(db: Session, phone: str) -> None:
    """Serialize concurrent admissions for one number so two requests cannot both create a profile."""
    if db.get_bind().dialect.name != "postgresql":
        return
    key = digits_only(phone)[-MIN_DIGITS:]
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": f"learner-phone:{key}"})


def matching_students(db: Session, phone: str) -> list[Student]:
    digits = digits_only(phone)
    if not digits:
        return []
    fragment = digits[-MIN_DIGITS:]
    rows = db.scalars(select(Student).where(Student.phone.contains(fragment)).order_by(Student.id))
    return [row for row in rows if same_phone(row.phone, phone)]
