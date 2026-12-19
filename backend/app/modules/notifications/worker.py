"""Run with python -m app.modules.notifications.worker [--once]."""
import argparse
import logging
from datetime import UTC, datetime, time, timedelta
from time import sleep
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.modules.billing.models import Invoice
from app.modules.fleet.service import due_alerts
from app.modules.identity.models import OperationsAccount
from app.modules.licensing.models import Application, TestAttempt
from app.modules.scheduling.models import Booking, SchedulingEvent, SchedulingSettings
from app.modules.scheduling.special import SpecialSession

from .models import Call, EventReceipt, Preference
from .schemas import NotificationCreate
from .service import dispatch_pending, stage_notification


def _emit(db, recipients, event, key, title, body, **payload):
    for uid in set(recipients) - {None}:
        stage_notification(db, NotificationCreate(
            recipient_user_id=str(uid), event_type=event, title=title, body=body,
            payload=payload, dedupe_key=f"worker:{key}:{uid}",
        ))


def _staff(db):
    return set(db.scalars(select(OperationsAccount.id).where(
        OperationsAccount.active, OperationsAccount.role.in_(("manager", "staff"))
    )))


def process_events(db: Session):
    """Consume each scheduling event once in the same transaction as its inbox entries."""
    query = (select(SchedulingEvent).where(~select(EventReceipt.event_id).where(
        EventReceipt.event_id == SchedulingEvent.id).exists())
        .order_by(SchedulingEvent.id).limit(200).with_for_update(skip_locked=True))
    for event in db.scalars(query):
        db.add(EventReceipt(event_id=event.id))
        booking = db.get(Booking, event.booking_id) if event.booking_id else None
        if not booking:
            continue
        kind = event.event_type
        recipients = set()
        if kind.startswith("lesson.journey."):
            state = kind.split(".")[-1]
            if state != booking.journey_state or state == "completed" or booking.status == "cancelled":
                continue
            recipients.add(booking.student_id)
            title = "Journey update"
            body = f"Lesson #{booking.id} · {state.replace('_', ' ')}."
        elif kind == "lesson.completed":
            recipients.add(booking.student_id)
            title, body = "Lesson complete", "Review your lesson progress and next steps."
        elif kind in ("booking.confirmed", "booking.cancelled", "booking.rescheduled", "booking.reallocated"):
            recipients.add(booking.instructor_id)
            if kind == "booking.rescheduled":
                recipients.add(booking.student_id)
            if kind in ("booking.reallocated", "booking.rescheduled"):
                recipients.add(event.payload.get("previous", {}).get("instructor_id"))
            title = kind.replace(".", " ").capitalize()
            body = f"Review lesson #{booking.id} in your schedule."
        else:
            continue
        _emit(db, recipients, "lesson_cancellation" if kind == "booking.cancelled" else "lesson_booking",
              f"schedule:{event.id}", title, body, booking_id=booking.id)


def process_calls(db: Session, now: datetime):
    staff = _staff(db)
    calls = select(Call).where(Call.status == "scheduled", Call.scheduled_at <= now)
    for call in db.scalars(calls.execution_options(yield_per=100)):
        _emit(db, staff | {call.created_by} - {call.student_id}, "callback", f"call:{call.id}",
              "Callback due", f"Open the call queue for a {call.purpose} call.", call_id=call.id)


def reminders(db: Session, now: datetime):
    settings = db.get(SchedulingSettings, 1)
    zone = ZoneInfo(settings.timezone_name if settings else "Asia/Kolkata")
    today = now.astimezone(zone).date()
    tomorrow = today + timedelta(days=1)
    end = datetime.combine(tomorrow + timedelta(days=1), time.min, zone).astimezone(UTC)
    staff = _staff(db)
    lessons = select(Booking).where(Booking.status == "confirmed", Booking.kind != "maintenance",
                                    Booking.start_at > now, Booking.start_at < end)
    special = select(SpecialSession).where(
        SpecialSession.status == "reserved", SpecialSession.start_at > now, SpecialSession.start_at < end)

    def lesson_alert(start, kind, recipients, key, **payload):
        local = (start if start.tzinfo else start.replace(tzinfo=UTC)).astimezone(zone)
        for uid in recipients:
            if uid is None:
                continue
            pref = db.get(Preference, uid)
            if pref and not pref.lesson_reminders:
                continue
            _emit(db, [uid], "lesson_reminder", f"{key}:{local.isoformat()}",
                  "Upcoming lesson", f"{kind.title()} · {local:%d %b, %H:%M %Z}.", **payload)

    for row in db.scalars(lessons.execution_options(yield_per=100)):
        lesson_alert(row.start_at, row.kind, (row.student_id, row.instructor_id),
                     f"lesson:{row.id}", booking_id=row.id)
    for row in db.scalars(special.execution_options(yield_per=100)):
        lesson_alert(row.start_at, row.session_type, (row.student_id,),
                     f"special:{row.id}", special_session_id=row.id)

    exams = select(TestAttempt, Application.student_id).join(Application).where(
        TestAttempt.outcome.is_(None), TestAttempt.starts_at > now, TestAttempt.starts_at < end)
    for exam, student_id in db.execute(exams.execution_options(yield_per=100)):
        _emit(db, staff | {student_id}, "test_appointment", f"exam:{exam.id}:{exam.starts_at}",
              "Upcoming RTO appointment", "Check your test schedule and required documents.",
              application_id=exam.application_id)
    invoices = select(Invoice).where(Invoice.status.in_(("unpaid", "partially_paid")),
                                     Invoice.due_at < end, Invoice.total_amount > 0)
    for row in db.scalars(invoices.execution_options(yield_per=100)):
        _emit(db, [row.student_id], "payment_reminder", f"invoice:{row.id}:{row.due_at}",
              "Payment reminder", f"Review the balance on invoice {row.invoice_number}.",
              invoice_id=row.id)
    for row in due_alerts(db):
        _emit(db, staff, "fleet_alert", f"fleet:{row['source']}:{row['id']}:{row['expires']}",
              "Fleet deadline", f"{row['plate']} · {row['kind']} due {row['expires']}.",
              vehicle_id=row["vehicle_id"])
    from app.modules.licensing.service import stage_expiry_reminders
    stage_expiry_reminders(db, today)


def run(once=False):
    # Import every mapped FK target in this standalone process as in the ASGI process.
    from app.api import router  # noqa: F401
    iteration = 0
    while True:
        tasks = [process_events, dispatch_pending]
        if iteration % 6 == 0:
            tasks.append(lambda db: process_calls(db, datetime.now(UTC)))
        if iteration % 90 == 0:
            tasks.append(lambda db: reminders(db, datetime.now(UTC)))
        for task in tasks:
            try:
                with SessionLocal.begin() as db:
                    task(db)
            except Exception:
                if once:
                    raise
                logging.getLogger(__name__).exception("Notification worker batch failed: %s", task.__name__)
        if once:
            break
        iteration += 1
        sleep(10)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    run(parser.parse_args().once)
