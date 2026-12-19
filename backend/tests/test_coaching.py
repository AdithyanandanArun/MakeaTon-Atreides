"""Exercise coaching privacy and guardian revocation against isolated SQLite."""
from uuid import UUID

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401 -- register mapped tables
from app.api.learning import AuthenticatedUser, UserRole, require_roles
from app.db.base import Base
from app.modules.assessments.models import LessonAssessment
from app.modules.assessments.router import add_handoff, list_handoffs, parent_progress
from app.modules.assessments.schemas import HandoffCreate, PracticalVehicleCategory
from app.modules.identity.models import ParentLink


@pytest.fixture
def db():
    engine = create_engine("sqlite://", poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as session:
        yield session
    engine.dispose()


def actor(uid, role, assigned=None):
    return AuthenticatedUser(user_id=uid, role=role, assigned_students=assigned)


def test_handoff_private_and_replacement_access(db):
    original = actor("11", UserRole.INSTRUCTOR, frozenset({"1"}))
    replacement = actor("12", UserRole.INSTRUCTOR, frozenset({"1"}))
    unrelated = actor("13", UserRole.INSTRUCTOR, frozenset({"2"}))
    a = LessonAssessment(lesson_id="1", lesson_status="completed", student_id="1", instructor_id="11",
                         vehicle_category="four_wheeler", objectives="Practice", feedback="Good", weaknesses=[],
                         next_lesson_focus="Turns", test_recommendation="needs_more_practice")
    db.add(a)
    db.commit()
    add_handoff(a.id, HandoffCreate(note="Private teaching adjustment"), db, original)
    assert list_handoffs("1", db, replacement)[0].note == "Private teaching adjustment"
    with pytest.raises(HTTPException) as denied:
        list_handoffs("1", db, unrelated)
    assert denied.value.status_code == 403
    with pytest.raises(HTTPException):
        add_handoff(a.id, HandoffCreate(note="Not my lesson"), db, replacement)
    role_check = require_roles(UserRole.INSTRUCTOR, UserRole.MANAGER, UserRole.ADMIN)
    for role in (UserRole.STUDENT, UserRole.PARENT):
        with pytest.raises(HTTPException):
            role_check(actor("1", role))


def test_guardian_progress_requires_active_link(db):
    link = ParentLink(parent_profile_id=20, student_id=1, relation="guardian", status="active",
                      authorized_by="staff", authorized_by_account_id=UUID("00000000-0000-0000-0000-000000000001"))
    db.add(link)
    db.commit()
    category = PracticalVehicleCategory.FOUR_WHEELER
    result = parent_progress(1, db, actor("20", UserRole.PARENT), category)
    assert set(result) == {"vehicle_category", "assessed_lessons_count", "overall_mastery_pct", "skills", "readiness_status", "timeline"}
    assert result["timeline"] == []
    with pytest.raises(HTTPException):
        parent_progress(1, db, actor("21", UserRole.PARENT), category)
    link.status = "revoked"
    db.commit()
    with pytest.raises(HTTPException):
        parent_progress(1, db, actor("20", UserRole.PARENT), category)
