"""Test curated learning catalog seeding, idempotency, course assignment, weak-topic recommendations and RBAC."""
from __future__ import annotations

from decimal import Decimal
import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.modules.courses.models  # noqa: F401
import app.modules.learning.models  # noqa: F401
from app.api.learning import UserRole, get_current_user
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.modules.courses.models import Course
from app.modules.learning.catalog_data import CURATED_EXAMS, CURATED_QUESTIONS, CURATED_RESOURCES
from app.modules.learning.models import (
    LearningCourseEnrolment,
    LearningExam,
    LearningExamQuestion,
    LearningQuestion,
    LearningResource,
    LearningResourceAssignment,
)
from app.modules.learning.seed_resources import seed_curated_catalog
from learning_auth import create_access_token, learning_session


@pytest.fixture()
def db_session_factory():
    url = os.getenv("TEST_DATABASE_URL") if os.getenv("FIRSTGEAR_TEST_POSTGRES") else None
    if url:
        engine = create_engine(url)
        schema = "cat_" + uuid4().hex
        with engine.begin() as conn:
            conn.exec_driver_sql("CREATE SCHEMA " + schema)
        isolated = create_engine(
            url, connect_args={"options": "-csearch_path=" + schema + ",public"}
        )
        Base.metadata.create_all(isolated, checkfirst=False)
        factory = sessionmaker(bind=isolated, autoflush=False, expire_on_commit=False)
        try:
            yield factory
        finally:
            isolated.dispose()
            with engine.begin() as conn:
                conn.exec_driver_sql("DROP SCHEMA IF EXISTS " + schema + " CASCADE")
            engine.dispose()
    else:
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=engine)
        factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
        try:
            yield factory
        finally:
            Base.metadata.drop_all(bind=engine)
            engine.dispose()


@pytest.fixture()
def client(learning_session, db_session_factory):
    def override_get_db():
        with db_session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.pop(get_db, None)


def _auth(user_id: str, role: UserRole, student_id: str | None = None) -> dict[str, str]:
    token = create_access_token(user_id=user_id, role=role, student_id=student_id)
    return {"Authorization": f"Bearer {token}"}


def test_dry_run_idempotent_seed_preserves_staff_edits_and_exam_history(
    client: TestClient, db_session_factory
):
    with db_session_factory() as db:
        dry = seed_curated_catalog(db, dry_run=True)
        assert dry.ok is True
        assert len(dry.resources_inserted) == len(CURATED_RESOURCES)
        assert len(dry.questions_inserted) == len(CURATED_QUESTIONS)
        assert len(dry.exams_inserted) == len(CURATED_EXAMS)
        # Dry run wrote zero rows
        assert db.scalars(select(LearningResource)).all() == []

        applied = seed_curated_catalog(db, dry_run=False)
        assert applied.ok is True
        assert len(applied.resources_inserted) == len(CURATED_RESOURCES)
        assert len(applied.questions_inserted) == len(CURATED_QUESTIONS)
        assert len(applied.exams_inserted) == len(CURATED_EXAMS)

    # Staff edits one curated resource and archives another
    staff = _auth("staff-1", UserRole.MANAGER)
    target_id = CURATED_RESOURCES[0]["id"]
    archive_id = CURATED_RESOURCES[1]["id"]

    patch = client.patch(
        f"/api/v1/learning/resources/{target_id}",
        headers=staff,
        json={
            "title": "Custom School Title — MoRTH Signs",
            "source_publisher": "Updated Publisher",
            "language": "en",
            "journey_stage": "pre_ll_theory",
        },
    )
    assert patch.status_code == 200
    assert patch.json()["title"] == "Custom School Title — MoRTH Signs"

    # Invalid YouTube URL rejected with 422
    bad_yt = client.patch(
        f"/api/v1/learning/resources/{target_id}",
        headers=staff,
        json={"youtube_url": "https://not-youtube.example.com/watch?v=123"},
    )
    assert bad_yt.status_code == 422

    arch = client.delete(f"/api/v1/learning/resources/{archive_id}", headers=staff)
    assert arch.status_code == 200
    assert arch.json()["is_archived"] is True

    # Student starts & submits an attempt on the curated Road-Sign Quiz
    student = _auth("stu-1", UserRole.STUDENT)
    exam_id = CURATED_EXAMS[0]["id"]
    started = client.post(f"/api/v1/learning/exams/{exam_id}/attempts", headers=student)
    assert started.status_code == 201
    attempt_id = started.json()["attempt_id"]
    # Submit all wrong answers (index 0 where wrong) to create weak topic `road_signs`
    submit = client.post(
        f"/api/v1/learning/attempts/{attempt_id}/submit",
        headers=student,
        json={"answers": []},
    )
    assert submit.status_code == 200
    assert submit.json()["score_pct"] == 0.0

    # Re-run seed -> skips everything, preserves staff edit, archived state & exam order!
    with db_session_factory() as db:
        original_order = [
            eq.question_id
            for eq in db.scalars(
                select(LearningExamQuestion)
                .where(LearningExamQuestion.exam_id == exam_id)
                .order_by(LearningExamQuestion.position.asc())
            ).all()
        ]
        rerun = seed_curated_catalog(db, dry_run=False)
        assert rerun.ok is True
        assert rerun.resources_inserted == []
        assert len(rerun.resources_skipped) == len(CURATED_RESOURCES)
        assert rerun.questions_inserted == []
        assert rerun.exams_inserted == []

        edited = db.get(LearningResource, target_id)
        archived = db.get(LearningResource, archive_id)
        assert edited is not None and edited.title == "Custom School Title — MoRTH Signs"
        assert archived is not None and archived.is_archived is True

        order_after = [
            eq.question_id
            for eq in db.scalars(
                select(LearningExamQuestion)
                .where(LearningExamQuestion.exam_id == exam_id)
                .order_by(LearningExamQuestion.position.asc())
            ).all()
        ]
        assert order_after == original_order

    # Attempt history preserved and weak-topic recommendations exclude archived resource!
    attempts = client.get("/api/v1/learning/students/stu-1/attempts", headers=student)
    assert attempts.status_code == 200
    assert attempts.json()["total"] == 1

    recs = client.get("/api/v1/learning/students/stu-1/recommended-resources", headers=student)
    assert recs.status_code == 200
    rec_items = recs.json()
    assert len(rec_items) > 0
    assert all(r["topic"] == "road_signs" for r in rec_items)
    assert all(r["resource"]["is_archived"] is False for r in rec_items)
    assert archive_id not in {r["resource"]["id"] for r in rec_items}


def test_explicit_course_assignment_category_filtering_dedup_and_missing_courses(
    client: TestClient, db_session_factory
):
    with db_session_factory() as db:
        c_2w = Course(
            name="2W Starter",
            category="two_wheeler",
            price=Decimal("4000.00"),
            duration_days=15,
            lesson_count=10,
            curriculum="2W basics",
            requirements="LL",
            additional=False,
            active=True,
        )
        c_4w = Course(
            name="4W Starter",
            category="four_wheeler",
            price=Decimal("8000.00"),
            duration_days=30,
            lesson_count=15,
            curriculum="4W basics",
            requirements="LL",
            additional=False,
            active=True,
        )
        c_comb = Course(
            name="Combined 2W + 4W",
            category="combined",
            price=Decimal("11000.00"),
            duration_days=30,
            lesson_count=20,
            curriculum="Combined",
            requirements="LL",
            additional=False,
            active=True,
        )
        db.add_all([c_2w, c_4w, c_comb])
        db.commit()
        ids = (c_2w.id, c_4w.id, c_comb.id)

        report = seed_curated_catalog(db, course_ids=[ids[0], ids[1], ids[2], 999999])
        assert report.ok is True
        assert report.missing_courses == [999999]
        # Does not create missing course
        assert db.get(Course, 999999) is None

        # Verify category filtering: 2W course gets NO four_wheeler resources; 4W gets NO two_wheeler
        assigned_2w = db.scalars(
            select(LearningResource.vehicle_category)
            .join(LearningResourceAssignment, LearningResource.id == LearningResourceAssignment.resource_id)
            .where(LearningResourceAssignment.course_id == str(ids[0]))
        ).all()
        assert "two_wheeler" in assigned_2w
        assert "both" in assigned_2w
        assert "four_wheeler" not in assigned_2w

        assigned_4w = db.scalars(
            select(LearningResource.vehicle_category)
            .join(LearningResourceAssignment, LearningResource.id == LearningResourceAssignment.resource_id)
            .where(LearningResourceAssignment.course_id == str(ids[1]))
        ).all()
        assert "four_wheeler" in assigned_4w
        assert "both" in assigned_4w
        assert "two_wheeler" not in assigned_4w

        assigned_comb = db.scalars(
            select(LearningResource.vehicle_category)
            .join(LearningResourceAssignment, LearningResource.id == LearningResourceAssignment.resource_id)
            .where(LearningResourceAssignment.course_id == str(ids[2]))
        ).all()
        assert set(assigned_comb) == {"two_wheeler", "four_wheeler", "both"}

        # Rerun skips all course assignments cleanly
        rerun = seed_curated_catalog(db, course_ids=[ids[0], ids[1], ids[2]])
        assert rerun.assignments_inserted == []
        assert len(rerun.assignments_skipped) == len(report.assignments_inserted)

        # Enrol student in 2W course -> sees starter pack cleanly without duplicates
        db.add(
            LearningCourseEnrolment(
                student_id="stu-2w",
                course_id=str(ids[0]),
                vehicle_category="two_wheeler",
                status="active",
            )
        )
        db.commit()

    stu_headers = _auth("stu-2w", UserRole.STUDENT)
    feed = client.get(
        "/api/v1/learning/students/stu-2w/resources?page_size=100",
        headers=stu_headers,
    )
    assert feed.status_code == 200
    body = feed.json()
    assert body["total"] == len(assigned_2w)
    # Filter by journey_stage works
    pre_ll = client.get(
        "/api/v1/learning/students/stu-2w/resources?journey_stage=pre_ll_theory&page_size=100",
        headers=stu_headers,
    )
    assert pre_ll.status_code == 200
    assert pre_ll.json()["total"] > 0
    assert all(i["resource"]["journey_stage"] == "pre_ll_theory" for i in pre_ll.json()["items"])

    # Road-sign reference endpoint returns grouped Mandatory / Cautionary / Informatory signs
    signs = client.get("/api/v1/learning/road-signs", headers=stu_headers)
    assert signs.status_code == 200
    sdata = signs.json()
    assert len(sdata["mandatory"]) >= 5
    assert len(sdata["cautionary"]) >= 4
    assert len(sdata["informatory"]) >= 3


def test_validation_error_aborts_without_partial_writes_and_admin_role_mapping(
    db_session_factory,
):
    bad_resources = (
        {
            "id": "bad-yt-1",
            "title": "Broken Video",
            "resource_type": "youtube",
            "vehicle_category": "both",
            "topic": "road_signs",
            "youtube_url": "https://example.com/not-a-youtube-url",
        },
    )
    with db_session_factory() as db:
        report = seed_curated_catalog(
            db, resources=bad_resources, questions=(), exams=()
        )
        assert report.ok is False
        assert len(report.validation_errors) == 1
        assert db.scalars(select(LearningResource)).all() == []

    # Verify account role `administrator` consistently maps to UserRole.ADMIN
    class FakeAccount:
        role = "administrator"
        operations_id = 42
        display_name = "School Admin"
        email = "admin@firstgear.test"

    with db_session_factory() as db:
        mapped = get_current_user(FakeAccount(), db)
        assert mapped.role == UserRole.ADMIN
        assert mapped.user_id == "42"
