from datetime import datetime, UTC
from sqlalchemy import select
from fastapi import HTTPException
from app.modules.identity.models import Account
from .models import Student


def convert(db, name, phone, kind):
    phone = "".join(c for c in phone if c.isdecimal())
    if not phone or kind not in ("trial", "enrolment"):
        raise HTTPException(422, "Invalid conversion details")
    student = db.scalar(select(Student).filter_by(phone=phone).with_for_update())
    if not student:
        account = Account(name=name, role="student")
        db.add(account)
        db.flush()
        student = Student(id=account.id, phone=phone)
        db.add(student)
    if kind == "trial" and not student.trial_at:
        student.trial_at = datetime.now(UTC)
    if kind == "enrolment" and not student.enrolled_at:
        student.enrolled_at = datetime.now(UTC)
    db.flush()
    return student
