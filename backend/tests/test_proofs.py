"""Regression coverage for proof history and enrolment signatures on SQLite."""
import base64
from datetime import date, timedelta
from uuid import uuid4

import pytest
from fastapi import HTTPException, Response
from sqlalchemy import select

from app.modules.audit.models import AuditEvent
from app.modules.documents import router, service
from app.modules.documents.models import DocumentKind
from app.modules.documents.schemas import ReviewDecision
from app.modules.identity.models import Account, OperationsAccount, Role
from app.modules.students import signatures
from app.modules.students.models import Student
from app.modules.students.schemas import SignatureInput
from image_samples import sample_image
from test_learning_exams import db_session_factory  # noqa: F401


def seed(db):
    actor = Account(id=uuid4(), email='proofs@example.test', display_name='Manager',
                    operations_id=2, password_hash='unused', role=Role.ADMINISTRATOR)
    outsider = Account(id=uuid4(), email='other@example.test', display_name='Other',
                       operations_id=3, password_hash='unused', role=Role.STUDENT)
    student = Student(id=1, phone='9000000001')
    db.add_all([OperationsAccount(id=1, role='student', name='Learner'),
                OperationsAccount(id=2, role='manager', name='Manager'),
                OperationsAccount(id=3, role='student', name='Other'), actor, outsider, student])
    db.commit()
    return actor, outsider, student


def test_replacement_history_expiry_and_access(db_session_factory):
    with db_session_factory() as db:
        actor, outsider, student = seed(db)
        first = service.upload(db, student, actor, DocumentKind.PHOTO, ('photo.png', 'image/png', sample_image()))
        service.review(db, first, actor, ReviewDecision(status='rejected', reason='Unclear photo'))
        second = service.upload(db, student, actor, DocumentKind.PHOTO, ('new.png', 'image/png', sample_image()))
        checklist = router.checklist(student.id, db, actor, Response())
        assert DocumentKind.PHOTO in checklist.missing
        assert next(d for d in checklist.documents if d.kind == DocumentKind.PHOTO).id == second.id
        history = router.document_history(student.id, db, actor, Response())
        assert [d.id for d in history] == [second.id, first.id]
        assert router.review_history(student.id, first.id, db, actor)[0].reason == 'Unclear photo'
        assert router.download(student.id, first.id, db, actor, True).body == sample_image()
        with pytest.raises(HTTPException) as exc:
            router.document_history(student.id, db, outsider, Response())
        assert exc.value.status_code == 404
        with pytest.raises(HTTPException) as exc:
            router.download(student.id, first.id, db, outsider, True)
        assert exc.value.status_code == 404
        second.status = 'verified'
        second.expires_on = date.today() - timedelta(days=1)
        db.commit()
        checklist = router.checklist(student.id, db, actor, Response())
        assert DocumentKind.PHOTO in checklist.missing
        assert checklist.documents[0].status == 'expired'


def test_signature_current_version_and_audit(db_session_factory, monkeypatch):
    with db_session_factory() as db:
        actor, _, student = seed(db)
        monkeypatch.setitem(signatures.FORMS, 'old', signatures.FormVersion('Old', 'Old wording'))
        data = dict(signer_name='Learner', signer_relation='self',
                    signature_data_url='data:image/png;base64,' + base64.b64encode(sample_image()).decode())
        with pytest.raises(HTTPException) as exc:
            signatures.sign(db, actor, student, SignatureInput(form_version='old', **data))
        assert exc.value.status_code == 422
        record = signatures.sign(db, actor, student, SignatureInput(form_version=signatures.CURRENT_VERSION, **data))
        db.commit()
        event = db.scalar(select(AuditEvent).where(AuditEvent.action == 'enrolment_signature.created'))
        assert event.actor_id == actor.id and event.target_id == str(record.id)
        assert record.form_version == signatures.CURRENT_VERSION
        assert record.form_sha256 == signatures.form_view().sha256
