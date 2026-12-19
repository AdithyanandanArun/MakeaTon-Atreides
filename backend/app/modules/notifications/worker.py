"""Run with python -m app.modules.notifications.worker [--once]."""
import argparse
import logging
from datetime import UTC, datetime, time, timedelta
from time import sleep
from uuid import uuid4
import importlib

from sqlalchemy.exc import IntegrityError
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.modules.billing.models import Invoice
from app.modules.fleet.service import due_alerts
from app.modules.identity.models import OperationsAccount
from app.modules.licensing.models import Application, TestAttempt
from app.modules.scheduling.models import Booking, SchedulingEvent, SchedulingSettings
from app.modules.scheduling.special import SpecialSession

from .jobs import Job
from .models import Call, EventReceipt, Preference
from .schemas import NotificationCreate
from .service import dispatch_pending as _dispatch_pending, stage_notification
from app.integrations.notifications import adapter_registry
from app.integrations.whatsapp import register_from_env as register_whatsapp


_registered = False


def dispatch_pending(db):
    """Deliver due external notifications. Only opt-in, environment-configured adapters send."""
    global _registered
    if not _registered:
        register_whatsapp(adapter_registry)
        _registered = True
    return _dispatch_pending(db, registry=adapter_registry)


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


LEASE = timedelta(minutes=5)


def enqueue(db: Session, kind: str, unique_key: str, now: datetime | None = None):
    """Insert once even when producers race; caller owns the transaction."""
    existing = db.scalar(select(Job).where(Job.unique_key == unique_key))
    if existing:
        if existing.kind != kind:
            raise ValueError("Job key already belongs to a different kind")
        return existing
    now = now or datetime.now(UTC)
    try:
        with db.begin_nested():
            job = Job(kind=kind, unique_key=unique_key, available_at=now,
                      created_at=now, updated_at=now)
            db.add(job)
            db.flush()
        return job
    except IntegrityError:
        existing = db.scalar(select(Job).where(Job.unique_key == unique_key))
        if existing is None or existing.kind != kind:
            raise
        return existing


def claim(db: Session, now: datetime):
    """Commit the claim before doing work; expired leases can be reclaimed."""
    query = (select(Job).where(or_(
        (Job.status == "pending") & (Job.available_at <= now),
        (Job.status == "running") & (Job.lease_until <= now),
    )).order_by(Job.available_at, Job.created_at, Job.id)
        .with_for_update(skip_locked=True).limit(1))
    while job := db.scalar(query):
        if job.attempts >= job.max_attempts:
            job.status, job.lease_token, job.lease_until = "failed", None, None
            job.last_error, job.updated_at = "Lease expired or retry limit reached.", now
            db.flush()
            continue
        job.status = "running"
        job.attempts += 1
        job.lease_token = str(uuid4())
        job.lease_until, job.updated_at = now + LEASE, now
        return job.id, job.lease_token
    return None


def automation_batch(db: Session, now: datetime):
    """Use the automation service's consent, retry and expiry rules."""
    from app.modules.automation import service as auto
    return auto.tick(db, now)


def reconcile(db: Session, now: datetime):
    try:
        gateway = importlib.import_module("app.modules.billing.gateway")
    except ModuleNotFoundError as exc:
        if exc.name != "app.modules.billing.gateway":
            raise
        return
    handler = getattr(gateway, "reconcile_due", None)
    if handler is not None:
        result = handler(db)
        if isinstance(result, dict) and result.get("errors"):
            raise RuntimeError("Payment reconciliation reported errors")


def execute_claim(job_id: str, token: str):
    """Fence the lease with a row lock until effects and success commit together."""
    try:
        with SessionLocal.begin() as db:
            job = db.scalar(select(Job).where(Job.id == job_id).with_for_update())
            if not job or job.status != "running" or job.lease_token != token:
                return
            now = datetime.now(UTC)
            tasks = {"events": lambda: process_events(db),
                     "dispatch": lambda: dispatch_pending(db),
                     "calls": lambda: process_calls(db, now),
                     "reminders": lambda: reminders(db, now)}
            if job.kind in ("automation", "reconcile"):
                # Automation commits per reservation; keep the job row locked separately.
                with SessionLocal() as automation_db:
                    if job.kind == "automation":
                        automation_batch(automation_db, now)
                    else:
                        reconcile(automation_db, now)
                        automation_db.commit()
            else:
                tasks[job.kind]()
            job.status, job.lease_token, job.lease_until = "succeeded", None, None
            job.last_error, job.updated_at = None, datetime.now(UTC)
    except Exception as exc:
        with SessionLocal.begin() as db:
            job = db.scalar(select(Job).where(Job.id == job_id).with_for_update())
            if job and job.status == "running" and job.lease_token == token:
                now = datetime.now(UTC)
                job.status = "failed" if job.attempts >= job.max_attempts else "pending"
                job.available_at = now + timedelta(seconds=min(3600, 10 * 2 ** (job.attempts - 1)))
                job.lease_token, job.lease_until = None, None
                job.last_error = type(exc).__name__
                job.updated_at = now
        raise


def run(once=False):
    # Register mapped FK targets in the standalone process.
    from app.api import router  # noqa: F401
    periods = {"automation": 10, "events": 10, "dispatch": 10,
               "calls": 60, "reminders": 900, "reconcile": 900}
    while True:
        # All worker replicas share the same durable key for a UTC time bucket.
        now = datetime.now(UTC)
        with SessionLocal.begin() as db:
            for kind, seconds in periods.items():
                enqueue(db, kind, f"{kind}:{int(now.timestamp()) // seconds}", now)
        # Bound each pass so a backlog cannot starve scheduling indefinitely.
        for _ in range(25):
            with SessionLocal.begin() as db:
                claimed = claim(db, datetime.now(UTC))
            if not claimed:
                break
            try:
                execute_claim(*claimed)
            except Exception:
                if once:
                    raise
                logging.getLogger(__name__).exception("Notification job failed")
        if once:
            break
        sleep(10)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    run(parser.parse_args().once)
