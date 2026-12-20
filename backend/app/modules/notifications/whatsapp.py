"""WhatsApp Business: Meta webhook (inbound leads, delivery receipts, STOP opt-out) and staff sends."""
from __future__ import annotations

import hmac
import json
import logging
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select

from app.api.dependencies import DatabaseSession
from app.api.learning import AuthenticatedUser, UserRole, require_roles
from app.integrations import whatsapp as wa
from app.integrations.notifications import adapter_registry
from app.modules.enquiries.models import Enquiry, EnquiryEvent
from app.modules.enquiries.service import import_leads
from app.modules.students.models import Student

from .models import NotificationDelivery, Preference
from .schemas import NotificationCreate
from .service import emit_notification

router = APIRouter(prefix="/integrations/whatsapp", tags=["whatsapp"])
OfficeUser = Annotated[AuthenticatedUser, Depends(require_roles(
    UserRole.MANAGER, UserRole.TECHNICAL_STAFF, UserRole.ADMIN))]
OPT_OUT_WORDS = {"STOP", "UNSUBSCRIBE", "STOP ALL", "OPT OUT"}
MAX_WEBHOOK_BYTES = 1_000_000
WELCOME_REPLY = (
    "Thanks for contacting FirstGear! We help learners book driving lessons and manage their training. "
    "Visit https://firstgear-a3cz.onrender.com to sign up and see the available courses. "
    "Reply here if you have a question."
)
logger = logging.getLogger(__name__)


# ---- status -----------------------------------------------------------------------------------
class WhatsAppStatus(BaseModel):
    sending_enabled: bool
    template: str | None
    webhook_ready: bool
    webhook_path: str = "/api/v1/integrations/whatsapp/webhook"


@router.get("/status", response_model=WhatsAppStatus)
def whatsapp_status(_actor: OfficeUser) -> WhatsAppStatus:
    config = wa.WhatsAppConfig.from_env()
    secret, verify = wa.webhook_secrets()
    return WhatsAppStatus(sending_enabled=config is not None,
                          template=config.template_name if config else None,
                          webhook_ready=bool(secret and verify))


# ---- Meta webhook -------------------------------------------------------------------------------
@router.get("/webhook")
def verify_subscription(
    mode: str = Query("", alias="hub.mode"),
    token: str = Query("", alias="hub.verify_token"),
    challenge: str = Query("", alias="hub.challenge", max_length=256),
):
    """Meta calls this once when the webhook URL is saved in the app dashboard."""
    _, verify = wa.webhook_secrets()
    if not verify or mode != "subscribe" or not hmac.compare_digest(token, verify):
        raise HTTPException(403, "Webhook verification failed.")
    return Response(challenge, media_type="text/plain")


@router.post("/webhook")
async def receive_webhook(request: Request, db: DatabaseSession):
    """Accept signed Meta events. Unsigned or forged requests change nothing."""
    secret, _ = wa.webhook_secrets()
    if not secret:
        raise HTTPException(503, "WhatsApp webhook is not configured.")
    body = await request.body()
    if len(body) > MAX_WEBHOOK_BYTES:
        raise HTTPException(413, "Webhook payload is too large.")
    if not wa.verify_signature(secret, body, request.headers.get("x-hub-signature-256")):
        raise HTTPException(401, "Invalid webhook signature.")
    try:
        event = json.loads(body)
    except ValueError:
        raise HTTPException(400, "Invalid webhook payload.") from None
    leads, receipts, opt_outs = parse_event(event)
    result = import_leads(db, "whatsapp", leads, None) if leads else {"created": 0, "duplicates": 0, "rows": []}
    updated = apply_receipts(db, receipts)
    stopped = apply_opt_outs(db, opt_outs)
    db.commit()
    client = wa.configured_client() if result["created"] else None
    if client is not None:
        for row in result["rows"]:
            lead = leads[row["index"]]
            if (row["status"] != "created" or lead["wa_id"] in opt_outs
                    or lead["phone_number_id"] != client.config.phone_number_id):
                continue
            to = wa.normalize_number(lead["wa_id"], client.config.default_country_code)
            if to is None:
                continue
            # Commit the enquiry before contacting Meta so a replay cannot send a second welcome.
            try:
                ref = await run_in_threadpool(client.send_text, to, WELCOME_REPLY)
            except wa.WhatsAppError:
                logger.warning("WhatsApp welcome reply failed for enquiry %s", row["enquiry_id"])
                continue
            db.add(EnquiryEvent(
                enquiry_id=row["enquiry_id"], kind="contact", channel="whatsapp", direction="outbound",
                provider=wa.PROVIDER, external_id=ref[:160], summary=WELCOME_REPLY,
            ))
            db.commit()
    return {"received": len(leads), "created": result["created"], "duplicates": result["duplicates"],
            "receipts": updated, "opted_out": stopped}


def _message_text(message: dict) -> str | None:
    kind = message.get("type")
    if kind == "text":
        return (message.get("text") or {}).get("body")
    if kind == "button":
        return (message.get("button") or {}).get("text")
    if kind == "interactive":
        reply = message.get("interactive") or {}
        chosen = reply.get("button_reply") or reply.get("list_reply") or {}
        return chosen.get("title")
    return f"[{kind or 'unknown'} message]"


def parse_event(event: dict) -> tuple[list[dict], list[dict], list[str]]:
    """Flatten Meta's entry/changes envelope into lead records, delivery receipts and opt-outs."""
    leads, receipts, opt_outs = [], [], []
    entries = event.get("entry") if isinstance(event, dict) else None
    for entry in entries if isinstance(entries, list) else []:
        for change in entry.get("changes") or [] if isinstance(entry, dict) else []:
            value = change.get("value") if isinstance(change, dict) else None
            if not isinstance(value, dict) or change.get("field", "messages") != "messages":
                continue
            names = {c.get("wa_id"): (c.get("profile") or {}).get("name")
                     for c in value.get("contacts") or [] if isinstance(c, dict)}
            metadata = value.get("metadata") or {}
            for message in value.get("messages") or []:
                if not isinstance(message, dict) or not message.get("id") or not message.get("from"):
                    continue
                text = _message_text(message)
                if text and text.strip().upper() in OPT_OUT_WORDS:
                    opt_outs.append(message["from"])
                timestamp = message.get("timestamp")
                received = (datetime.fromtimestamp(int(timestamp), UTC).isoformat()
                            if str(timestamp or "").isdecimal() else None)
                leads.append({
                    "message_id": message["id"], "wa_id": message["from"],
                    "profile_name": names.get(message["from"]), "text": text,
                    "business_number": metadata.get("display_phone_number"), "timestamp": received,
                    "phone_number_id": metadata.get("phone_number_id"),
                })
            for receipt in value.get("statuses") or []:
                if isinstance(receipt, dict) and receipt.get("id") and receipt.get("status"):
                    receipts.append(receipt)
    return leads, receipts, opt_outs


def apply_receipts(db, receipts: list[dict]) -> int:
    """Record Meta's sent/delivered/read/failed receipts on the matching delivery attempt."""
    updated = 0
    for receipt in receipts:
        row = db.scalar(select(NotificationDelivery).where(
            NotificationDelivery.channel == "whatsapp",
            NotificationDelivery.detail == f"wamid:{receipt['id']}"[:240]).with_for_update())
        if row is None:
            continue
        state = str(receipt["status"])[:20]
        entry = {"at": datetime.now(UTC).isoformat(), "status": state, "provider": row.provider}
        if state == "failed":
            row.status = "failed"
            codes = [e.get("code") for e in receipt.get("errors") or [] if isinstance(e, dict)]
            entry["codes"] = [c for c in codes if isinstance(c, int)][:3]
        row.history = [*row.history, entry]
        updated += 1
    return updated


def apply_opt_outs(db, numbers: list[str]) -> int:
    """A learner replying STOP withdraws WhatsApp consent for every student with that number."""
    stopped = 0
    for number in set(numbers):
        target = wa.normalize_number(number)
        if not target:
            continue
        candidates = db.execute(select(Student.id, Student.phone).where(Student.phone.like(f"%{target[-4:]}")))
        for student_id, phone in candidates:
            if wa.normalize_number(phone) != target:
                continue
            pref = db.get(Preference, student_id)
            if pref is None:
                db.add(Preference(user_id=student_id, whatsapp=False))
            elif pref.whatsapp:
                pref.whatsapp = False
            stopped += 1
    return stopped


# ---- staff sends -------------------------------------------------------------------------------
class SendMessage(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    student_id: int | None = Field(default=None, gt=0)
    enquiry_id: int | None = Field(default=None, gt=0)
    text: str = Field(min_length=2, max_length=1000)

    @model_validator(mode="after")
    def one_target(self):
        if (self.student_id is None) == (self.enquiry_id is None):
            raise ValueError("Choose either a student or an enquiry.")
        return self


class SendResult(BaseModel):
    status: Literal["queued", "sent", "skipped"]
    detail: str | None = None
    reference: str | None = None


@router.post("/messages", response_model=SendResult, status_code=202)
def send_message(data: SendMessage, db: DatabaseSession, actor: OfficeUser) -> SendResult:
    """Message a consenting learner (queued, tracked, retried) or reply to a WhatsApp enquiry."""
    client = wa.configured_client()
    if client is None:
        raise HTTPException(503, "WhatsApp sending is not configured.")
    if data.student_id is not None:
        if db.get(Student, data.student_id) is None:
            raise HTTPException(404, "Student not found.")
        pref = db.get(Preference, data.student_id)
        if not (pref and pref.whatsapp):
            raise HTTPException(409, "This learner has not agreed to WhatsApp messages.")
        if adapter_registry.get("whatsapp") is None or not adapter_registry.get("whatsapp").is_enabled:
            wa.register_from_env(adapter_registry)
        result = emit_notification(db, NotificationCreate(
            recipient_user_id=str(data.student_id), event_type="callback",
            title="Message from FirstGear", body=data.text, channels=["whatsapp"],
        ), created_by=actor.user_id)
        delivery = next((d for d in result.notification.deliveries if d.channel == "whatsapp"), None)
        if delivery is not None and delivery.status == "skipped":
            return SendResult(status="skipped", detail=delivery.detail)
        return SendResult(status="queued", detail="Delivery is tracked in the learner's notifications.")

    enquiry = db.get(Enquiry, data.enquiry_id)
    if enquiry is None:
        raise HTTPException(404, "Enquiry not found.")
    to = wa.normalize_number(enquiry.phone, client.config.default_country_code)
    if to is None:
        raise HTTPException(409, "This enquiry has no usable WhatsApp number.")
    try:
        ref = client.send_text(to, data.text)
    except wa.WhatsAppError as error:
        # 409 (not 5xx) so the office sees the safe reason, e.g. an expired token or closed 24-hour window.
        raise HTTPException(409, str(error)) from None
    db.add(EnquiryEvent(
        enquiry_id=enquiry.id, kind="contact", channel="whatsapp", direction="outbound",
        provider=wa.PROVIDER, external_id=ref[:160], actor_id=int(actor.user_id), summary=data.text,
    ))
    db.commit()
    return SendResult(status="sent", reference=ref)
