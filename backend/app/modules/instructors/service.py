from zoneinfo import ZoneInfo
from datetime import time
from app.modules.identity.models import OperationsAccount as Account
from .models import Instructor

SCHOOL = ZoneInfo("Asia/Kolkata")


def eligible(db, instructor_id, category, start_at, end_at):
    i = db.get(Instructor, instructor_id)
    start, end = start_at.astimezone(SCHOOL), end_at.astimezone(SCHOOL)
    return bool(
        i
        and i.active
        and db.get(Account, i.id).active
        and category in i.categories
        and start.date() == end.date()
        and start.weekday() in i.weekdays
        and start.date().isoformat() not in i.leave
        and time.fromisoformat(i.opens)
        <= start.time()
        < end.time()
        <= time.fromisoformat(i.closes)
    )
