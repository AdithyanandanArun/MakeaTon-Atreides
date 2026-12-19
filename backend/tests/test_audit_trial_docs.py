"""Prove verified learner documents survive trial conversion on SQLite."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import select

from app.modules.documents.models import Document
from app.modules.documents.service import verified_documents
from app.modules.identity.models import Account, OperationsAccount, Role
from app.modules.scheduling.models import Booking
from app.modules.students import service as student_service
from app.modules.students.models import Registration, Student
from test_learning_exams import db_session_factory  # noqa: F401


def test_trial_conversion_retains_verified_documents_without_duplicates(db_session_factory):
    actor_id = uuid4()
    with db_session_factory() as db:
        actor = Account(
            id=actor_id, email="trial-docs@example.test", display_name="Manager",
            operations_id=2, password_hash="unused", role=Role.ADMINISTRATOR,
        )
        student = Student(id=1, phone="9000000001")
        registration = Registration(
            student_id=student.id, category="four_wheeler", status="trial_requested",
        )
        db.add_all([
            OperationsAccount(id=1, role="student", name="Learner"),
            OperationsAccount(id=2, role="manager", name="Office"),
            actor, student, registration,
        ])
        booking_id = 905
        db.add(Booking(
            id=booking_id, student_id=student.id, vehicle_id=4, category="four_wheeler",
            kind="trial", status="completed", start_at=datetime.now(UTC) - timedelta(hours=2),
            end_at=datetime.now(UTC) - timedelta(hours=1),
        ))
        now = datetime.now(UTC)
        db.add_all([
            Document(
                student_id=student.id, uploader_id=actor.id, kind=kind,
                filename=f"{kind}.pdf", media_type="application/pdf", content=f"{kind}-proof".encode(),
                status="verified", created_at=now - timedelta(minutes=index),
            )
            for index, kind in enumerate(("identity", "address"))
        ])
        db.commit()

        before = verified_documents(db, student.id)
        before_ids = {kind: document.id for kind, document in before.items()}
        before_contents = {kind: document.content for kind, document in before.items()}
        assert set(before) == {"identity", "address"}

        student_service.convert_trial(db, student, registration, booking_id, actor)
        db.expire_all()

        after = verified_documents(db, student.id)
        saved_registration = db.get(Registration, registration.id)
        document_rows = db.scalars(select(Document).where(Document.student_id == student.id)).all()

        assert saved_registration.status == "submitted"
        assert saved_registration.trial_booking_id == booking_id
        assert {kind: document.id for kind, document in after.items()} == before_ids
        assert {kind: document.content for kind, document in after.items()} == before_contents
        assert len(document_rows) == 2
