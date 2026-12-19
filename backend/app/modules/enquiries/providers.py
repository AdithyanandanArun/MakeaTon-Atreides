"""Turn each lead provider's raw record into one common shape before it is de-duplicated.

Adapters only parse; they never touch the database. Add a provider by writing a
`parse` function and registering it in `ADAPTERS`.
"""

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from app.modules.enquiries.models import digits_of

SOURCES = ("walk_in", "phone", "website", "referral", "social_media", "other", "whatsapp", "parent")


class RecordRejected(ValueError):
    """The provider record cannot become an enquiry; the message says why."""


@dataclass
class ImportedLead:
    external_id: str
    name: str
    phone: str
    email: str | None
    source: str
    source_detail: str | None
    notes: str | None
    received_at: datetime | None
    warnings: list[str]


@dataclass(frozen=True)
class Adapter:
    key: str
    label: str
    source: str
    parse: Callable[[dict[str, Any]], ImportedLead]


def _text(value: Any, limit: int) -> str | None:
    if value is None or isinstance(value, (dict, list)):
        return None
    value = str(value).strip()
    return value[:limit] or None


def _first(record: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        value = record.get(key)
        if value not in (None, ""):
            return value
    return None


def _timestamp(value: Any) -> datetime | None:
    """Accept ISO text (naive values are read as UTC) or epoch seconds; ignore anything else."""
    if value in (None, ""):
        return None
    try:
        if isinstance(value, (int, float)) or str(value).strip().isdecimal():
            return datetime.fromtimestamp(float(value), tz=timezone.utc)
        parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except (ValueError, OverflowError, OSError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _email(value: Any, warnings: list[str]) -> str | None:
    text = _text(value, 320)
    if text is None:
        return None
    local, separator, domain = text.partition("@")
    if not separator or not local or "." not in domain or domain.startswith(".") or domain.endswith("."):
        warnings.append("Ignored an invalid email address.")
        return None
    return text


def _lead(adapter_source: str, *, external_id: Any, name: Any, phone: Any, email: Any, detail: Any, notes: Any,
          received: Any, default_name: str | None = None) -> ImportedLead:
    warnings: list[str] = []
    phone_text = _text(phone, 32)
    if phone_text is None or len(digits_of(phone_text)) < 5:
        raise RecordRejected("A phone number with at least five digits is required.")
    name_text = _text(name, 160) or default_name
    if name_text is None:
        raise RecordRejected("A name is required.")
    received_at = _timestamp(received)
    ref = _text(external_id, 160)
    if ref is None:
        # No provider id: derive a stable one so replaying the same record is still recognised.
        basis = "|".join([digits_of(phone_text), (_text(email, 320) or "").lower(),
                          name_text.lower(), received_at.isoformat() if received_at else ""])
        ref = "derived-" + hashlib.sha256(basis.encode()).hexdigest()[:32]
    return ImportedLead(
        external_id=ref, name=name_text, phone=phone_text, email=_email(email, warnings),
        source=adapter_source, source_detail=_text(detail, 160), notes=_text(notes, 4000),
        received_at=received_at, warnings=warnings,
    )


def parse_website_form(record: dict[str, Any]) -> ImportedLead:
    return _lead(
        "website", external_id=_first(record, "submission_id", "id"),
        name=_first(record, "full_name", "name"),
        phone=_first(record, "phone", "mobile", "phone_number"),
        email=_first(record, "email", "email_address"),
        detail=_first(record, "page", "campaign", "utm_campaign"),
        notes=_first(record, "message", "comments", "notes"),
        received=_first(record, "submitted_at", "created_at"),
    )


def parse_whatsapp(record: dict[str, Any]) -> ImportedLead:
    phone = _first(record, "wa_id", "from", "phone")
    return _lead(
        "whatsapp", external_id=_first(record, "message_id", "id"),
        name=_first(record, "profile_name", "name"), default_name=_text(phone, 160),
        phone=phone, email=None, detail=_first(record, "business_number"),
        notes=_first(record, "text", "body", "message"),
        received=_first(record, "timestamp", "received_at"),
    )


def parse_meta_lead_ads(record: dict[str, Any]) -> ImportedLead:
    """Facebook/Instagram lead ads: answers arrive as `field_data: [{name, values: [...]}]`."""
    answers: dict[str, Any] = {}
    fields = record.get("field_data")
    for field in fields if isinstance(fields, list) else []:
        if isinstance(field, dict) and isinstance(field.get("values"), list) and field["values"]:
            answers[str(field.get("name", "")).lower()] = field["values"][0]
    return _lead(
        "social_media", external_id=_first(record, "leadgen_id", "id"),
        name=_first(answers, "full_name", "name"),
        phone=_first(answers, "phone_number", "phone"),
        email=_first(answers, "email"),
        detail=_first(record, "campaign_name", "ad_name", "form_name"),
        notes=None, received=_first(record, "created_time"),
    )


def parse_generic(record: dict[str, Any]) -> ImportedLead:
    """Spreadsheet or CSV rows that already use this app's field names."""
    source = _text(record.get("source"), 24)
    return _lead(
        source if source in SOURCES else "other", external_id=_first(record, "external_id", "id"),
        name=record.get("name"), phone=record.get("phone"), email=record.get("email"),
        detail=record.get("source_detail"), notes=record.get("notes"), received=record.get("received_at"),
    )


ADAPTERS: dict[str, Adapter] = {
    adapter.key: adapter
    for adapter in (
        Adapter("website_form", "Website enquiry form", "website", parse_website_form),
        Adapter("whatsapp", "WhatsApp Business messages", "whatsapp", parse_whatsapp),
        Adapter("meta_lead_ads", "Facebook / Instagram lead ads", "social_media", parse_meta_lead_ads),
        Adapter("generic", "Spreadsheet rows (generic fields)", "other", parse_generic),
    )
}
