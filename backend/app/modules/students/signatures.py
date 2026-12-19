"""Record versioned enrolment declarations signed on a phone or desktop pad.

The signer is the learner, a linked guardian, or a staff member recording an
in-person signature. Every record keeps the form version, the SHA-256 of the
declaration text, the declared signer name and the authenticated recorder.
"""

import base64
import binascii
from dataclasses import dataclass
from hashlib import sha256

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.integrations.document_storage import validate_image
from app.modules.audit.service import record_change
from app.modules.families.service import active_link
from app.modules.identity.models import REGISTRATION_ROLES, Account, Role
from app.modules.students.models import EnrolmentSignature, Student
from app.modules.students.schemas import (
    EnrolmentFormView,
    SignatureInput,
    SignatureView,
)

MAX_SIGNATURE_BYTES = 256 * 1024
PNG_HEADER = "data:image/png;base64,"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


@dataclass(frozen=True)
class FormVersion:
    title: str
    body: str


# Wording must be approved by the school before go-live; changing it means adding a new version.
FORMS: dict[str, FormVersion] = {
    "2026-01": FormVersion(
        title="Enrolment declaration",
        body=(
            "I confirm that the personal details I have given are accurate and complete. "
            "I will tell the school promptly if they change. "
            "I have been told the course, fees, lesson credits and cancellation rules that apply to me, "
            "and I agree to follow the school's safety and attendance rules during training. "
            "I consent to the school storing my documents and records for enrolment, training and licence applications."
        ),
    ),
}
CURRENT_VERSION = "2026-01"


def form_view(version: str = CURRENT_VERSION) -> EnrolmentFormView:
    form = FORMS.get(version)
    if form is None:
        raise HTTPException(404, "Enrolment form version not found.")
    return EnrolmentFormView(
        version=version, title=form.title, body=form.body,
        sha256=sha256(form.body.encode()).hexdigest(),
    )


def decode_signature(data_url: str) -> bytes:
    if not data_url.startswith(PNG_HEADER):
        raise HTTPException(422, "Sign on the pad and submit the PNG image.")
    try:
        content = base64.b64decode(data_url[len(PNG_HEADER):], validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(422, "The signature image could not be read.") from exc
    if not content.startswith(PNG_SIGNATURE) or len(content) > MAX_SIGNATURE_BYTES:
        raise HTTPException(422, "The signature must be a PNG image under 256 KB.")
    validate_image(content, signature=True)
    return content


def _own_relation(db: Session, actor: Account, student: Student) -> str | None:
    """How the actor is connected to this learner, or None when they have no access."""
    if actor.role == Role.STUDENT and student.account_id == actor.id:
        return "self"
    if actor.role == Role.PARENT and active_link(db, actor.operations_id, student.id) is not None:
        return "parent"
    return None


def _require_access(db: Session, actor: Account, student: Student) -> None:
    if actor.role not in REGISTRATION_ROLES and _own_relation(db, actor, student) is None:
        raise HTTPException(404, "Student profile not found.")


def _relation_for(db: Session, actor: Account, student: Student, requested: str | None) -> str:
    if actor.role in REGISTRATION_ROLES:
        if requested is None:
            raise HTTPException(422, "Record who signed: self, parent or guardian.")
        return requested
    relation = _own_relation(db, actor, student)
    if relation is None:
        raise HTTPException(404, "Student profile not found.")
    return relation


def sign(db: Session, actor: Account, student: Student, data: SignatureInput) -> EnrolmentSignature:
    if data.form_version != CURRENT_VERSION:
        raise HTTPException(422, "Use the current enrolment form.")
    relation = _relation_for(db, actor, student, data.signer_relation)
    form = form_view(data.form_version)
    record = EnrolmentSignature(
        student_id=student.id, form_version=form.version, form_sha256=form.sha256,
        signer_name=data.signer_name, signer_relation=relation,
        signature_png=decode_signature(data.signature_data_url),
        recorded_by_account_id=actor.id,
    )
    db.add(record)
    db.flush()
    record_change(db, actor.id, "enrolment_signature.created", "enrolment_signature", record.id)
    return record


def list_for_student(db: Session, actor: Account, student: Student) -> list[SignatureView]:
    _require_access(db, actor, student)
    rows = db.execute(
        select(EnrolmentSignature, Account.display_name)
        .join(Account, Account.id == EnrolmentSignature.recorded_by_account_id)
        .where(EnrolmentSignature.student_id == student.id)
        .order_by(EnrolmentSignature.signed_at.desc(), EnrolmentSignature.id.desc())
    ).all()
    return [
        SignatureView(
            id=row.id, student_id=row.student_id, form_version=row.form_version,
            form_sha256=row.form_sha256, signer_name=row.signer_name,
            signer_relation=row.signer_relation, recorded_by_name=name, signed_at=row.signed_at,
        )
        for row, name in rows
    ]


def image_for(db: Session, actor: Account, student: Student, signature_id: int) -> bytes:
    _require_access(db, actor, student)
    content = db.scalar(select(EnrolmentSignature.signature_png).where(
        EnrolmentSignature.id == signature_id, EnrolmentSignature.student_id == student.id))
    if content is None:
        raise HTTPException(404, "Signature not found.")
    return content
