"""Timeline contract and live-record regression coverage, using only in-memory SQLite."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.learning import AuthenticatedUser, UserRole
from app.db.base import Base
from app.modules.dashboard.models import StudentLifecycleSnapshot
from app.modules.dashboard.router import get_student_timeline
from app.modules.dashboard.timeline import build_timeline
from app.modules.documents.models import Document, DocumentReview
from app.modules.enquiries.models import Enquiry
from app.modules.identity.models import OperationsAccount
from app.modules.licensing.models import Application
from app.modules.licensing.models import TestAttempt as LicenceTestAttempt
from app.modules.scheduling.models import Booking
from app.modules.students.models import EnrolmentSignature, Registration, Student


def test_timeline_scope_and_imported_data():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    future = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    with Session(engine) as db:
        db.add(
            StudentLifecycleSnapshot(
                student_id="timeline-owner",
                vehicle_category="four_wheeler",
                registration_status="enrolled",
                documents_status="missing",
                pending_documents=[],
                learners_licence_status="verified",
                learners_licence_attempts=0,
                practical_lessons_completed=0,
                practical_lessons_required=15,
                driving_test_status="not_started",
                driving_test_attempts=0,
                licence_issued=False,
                next_booking={"booking_id": "b", "scheduled_at": future},
                upcoming_appointments=[],
            )
        )
        db.commit()
        owner = AuthenticatedUser(user_id="timeline-owner", role=UserRole.STUDENT)
        other = AuthenticatedUser(user_id="timeline-other", role=UserRole.STUDENT)
        with pytest.raises(HTTPException) as error:
            get_student_timeline("timeline-owner", db, other, None)
        assert error.value.status_code == 403
        body = get_student_timeline("timeline-owner", db, owner, None)
        assert len(body["stages"]) == 8
        assert body["stages"][3]["status"] != "completed"
        assert body["stages"][4]["status"] == "completed"
        assert body["stages"][4]["date"] is None
        assert body["next_appointment"]["label"] == "Lesson"
    engine.dispose()


def test_live_timeline_evidence_and_next_appointment():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    now = datetime.now(UTC)
    with Session(engine) as db:
        db.add(OperationsAccount(id=42, name="Learner", role="student"))
        db.add(Student(id=42, phone="123", enrolled_at=now))
        enquiry = Enquiry(
            id=1,
            name="Learner",
            phone="123",
            source="phone",
            created_at=now - timedelta(days=10),
        )
        db.add(enquiry)
        db.add(
            Registration(
                student_id=42, category="four_wheeler", status="approved", enquiry_id=1
            )
        )
        actor = uuid4()
        for index, kind in enumerate(("identity", "address")):
            document = Document(
                id=uuid4(),
                student_id=42,
                uploader_id=actor,
                kind=kind,
                filename="proof",
                media_type="image/png",
                content=b"proof",
                status="verified",
            )
            db.add(document)
            db.add(
                DocumentReview(
                    document_id=document.id,
                    reviewer_id=actor,
                    status="verified",
                    reviewed_at=now - timedelta(days=2 - index),
                )
            )
        db.add(
            EnrolmentSignature(
                student_id=42,
                form_version="1",
                form_sha256="a" * 64,
                signer_name="Learner",
                signer_relation="self",
                signature_png=b"x",
                recorded_by_account_id=actor,
                signed_at=now - timedelta(days=1),
            )
        )
        app = Application(
            student_id=42, category="four_wheeler", kind="learner", status="scheduled"
        )
        db.add(app)
        db.flush()
        db.add(
            LicenceTestAttempt(
                application_id=app.id,
                number=1,
                starts_at=now + timedelta(days=1),
                location="RTO",
            )
        )
        db.add(
            Booking(
                student_id=42,
                category="four_wheeler",
                kind="trial",
                status="confirmed",
                vehicle_id=1,
                start_at=now + timedelta(days=3),
                end_at=now + timedelta(days=3, hours=1),
            )
        )
        db.commit()
        result = build_timeline(db, "42", "four_wheeler")
        assert [s["status"] for s in result["stages"]] == [
            "completed",
            "completed",
            "completed",
            "completed",
            "current",
            "upcoming",
            "upcoming",
            "upcoming",
        ]
        assert result["stages"][3]["date"].date() == (now - timedelta(days=1)).date()
        assert result["stages"][5]["date"] is None
        assert result["next_appointment"]["label"] == "Learner licence test"
        assert result["next_appointment"]["location"] == "RTO"
        document.status = "rejected"
        app.status = "failed"
        db.commit()
        result = build_timeline(db, "42", "four_wheeler")
        assert result["stages"][3]["status"] == "blocked"
        assert result["stages"][4]["status"] == "blocked"
        assert result["stages"][3]["date"] is None
    engine.dispose()
