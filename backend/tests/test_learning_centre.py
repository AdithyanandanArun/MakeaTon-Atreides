"""Test Issue #21: learning centre resources, PDF uploads, assignments and deduplicated completions."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.modules.learning.models  # noqa: F401
from app.core.config import get_settings
from app.api.learning import UserRole
from learning_auth import create_access_token, learning_session
from app.db.base import Base
from app.db.session import get_db
from app.main import app


@pytest.fixture()
def client(learning_session, tmp_path, monkeypatch):
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    get_settings.cache_clear()

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_get_db():
        with TestingSession() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.pop(get_db, None)
        Base.metadata.drop_all(bind=engine)
        engine.dispose()
        get_settings.cache_clear()


def _auth(user_id: str, role: UserRole, student_id: str | None = None) -> dict[str, str]:
    token = create_access_token(user_id=user_id, role=role, student_id=student_id)
    return {"Authorization": f"Bearer {token}"}


def test_rbac_blocks_unauthenticated_and_student_authoring(client: TestClient):
    assert client.get("/api/v1/learning/resources").status_code == 401

    student_headers = _auth("stu-1", UserRole.STUDENT)
    resp = client.post(
        "/api/v1/learning/resources",
        headers=student_headers,
        json={
            "title": "Unauthorized Lesson",
            "resource_type": "theory_lesson",
            "content_body": "Should fail",
        },
    )
    assert resp.status_code == 403

    # Instructor, manager and technical staff are all allowed to author resources.
    for idx, role in enumerate(
        (UserRole.INSTRUCTOR, UserRole.MANAGER, UserRole.TECHNICAL_STAFF), start=1
    ):
        ok = client.post(
            "/api/v1/learning/resources",
            headers=_auth(f"staff-{idx}", role),
            json={
                "title": f"Traffic Rule {idx}",
                "resource_type": "traffic_rule",
                "vehicle_category": "both",
                "topic": "right_of_way",
                "content_body": "Always yield to pedestrians at zebra crossings.",
            },
        )
        assert ok.status_code == 201


def test_manage_all_resource_types_and_pdf_upload(client: TestClient):
    instructor_headers = _auth("inst-1", UserRole.INSTRUCTOR)
    student_headers = _auth("stu-1", UserRole.STUDENT)

    # 1. Invalid YouTube URL rejected
    bad_yt = client.post(
        "/api/v1/learning/resources",
        headers=instructor_headers,
        json={
            "title": "Bad Video",
            "resource_type": "youtube",
            "youtube_url": "https://example.com/not-youtube",
        },
    )
    assert bad_yt.status_code == 422

    # 2. Valid YouTube resource
    yt_resp = client.post(
        "/api/v1/learning/resources",
        headers=instructor_headers,
        json={
            "title": "Mirror-Signal-Maneuver Guide",
            "description": "Short walkthrough of safe lane changes",
            "resource_type": "youtube",
            "vehicle_category": "four_wheeler",
            "topic": "lane_discipline",
            "youtube_url": "https://youtu.be/dQw4w9WgXcQ",
            "estimated_minutes": 12,
        },
    )
    assert yt_resp.status_code == 201
    yt_data = yt_resp.json()
    assert yt_data["youtube_video_id"] == "dQw4w9WgXcQ"

    # 3. Road sign resource
    sign_resp = client.post(
        "/api/v1/learning/resources",
        headers=instructor_headers,
        json={
            "title": "Stop Sign",
            "resource_type": "road_sign",
            "vehicle_category": "both",
            "topic": "road_signs",
            "road_sign_code": "M-01",
            "road_sign_category": "mandatory",
            "content_body": "Octagonal red sign requiring a complete stop before the stop line.",
        },
    )
    assert sign_resp.status_code == 201
    assert sign_resp.json()["road_sign_code"] == "M-01"

    # 4. PDF resource + validation + upload + private download
    pdf_resp = client.post(
        "/api/v1/learning/resources",
        headers=instructor_headers,
        json={
            "title": "Kerala Motor Vehicles Rules Handbook",
            "resource_type": "pdf",
            "vehicle_category": "both",
            "topic": "traffic_rules",
        },
    )
    assert pdf_resp.status_code == 201
    pdf_id = pdf_resp.json()["id"]
    assert pdf_resp.json()["has_pdf"] is False

    # Reject invalid non-PDF payload
    bad_upload = client.post(
        f"/api/v1/learning/resources/{pdf_id}/pdf",
        headers=instructor_headers,
        files={"file": ("notes.txt", b"plain text not pdf", "text/plain")},
    )
    assert bad_upload.status_code == 422

    # Accept genuine PDF bytes
    fake_pdf = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"
    good_upload = client.post(
        f"/api/v1/learning/resources/{pdf_id}/pdf",
        headers=instructor_headers,
        files={"file": ("handbook.pdf", fake_pdf, "application/pdf")},
    )
    assert good_upload.status_code == 200
    assert good_upload.json()["has_pdf"] is True
    assert good_upload.json()["pdf_filename"] == "handbook.pdf"

    # Authenticated student can download published PDF; unauthenticated gets 401
    assert client.get(f"/api/v1/learning/resources/{pdf_id}/pdf").status_code == 401
    dl = client.get(f"/api/v1/learning/resources/{pdf_id}/pdf", headers=student_headers)
    assert dl.status_code == 200
    assert dl.content == fake_pdf
    assert "no-store" in dl.headers["cache-control"]
    assert not list(get_settings().upload_dir.rglob("*.pdf"))
    replacement = fake_pdf + b"\n% second edition"
    assert client.post(
        f"/api/v1/learning/resources/{pdf_id}/pdf", headers=instructor_headers,
        files={"file": ("new.pdf", replacement, "application/pdf")},
    ).status_code == 200
    assert client.get(f"/api/v1/learning/resources/{pdf_id}/pdf", headers=student_headers).content == replacement

    # Archive hides resource from students
    arch = client.delete(f"/api/v1/learning/resources/{pdf_id}", headers=instructor_headers)
    assert arch.status_code == 200
    assert arch.json()["is_archived"] is True
    assert client.get(f"/api/v1/learning/resources/{pdf_id}", headers=student_headers).status_code == 404


def test_overlapping_assignments_deduplicated_and_single_completion_tracked(client: TestClient):
    manager_headers = _auth("mgr-1", UserRole.MANAGER)
    instructor_headers = _auth("inst-1", UserRole.INSTRUCTOR)
    stu1_headers = _auth("stu-1", UserRole.STUDENT)
    stu2_headers = _auth("stu-2", UserRole.STUDENT)

    # Create two resources
    r1 = client.post(
        "/api/v1/learning/resources",
        headers=manager_headers,
        json={
            "title": "Mandatory Road Signs Primer",
            "resource_type": "theory_lesson",
            "vehicle_category": "both",
            "topic": "road_signs",
            "content_body": "Study all mandatory signs before the learner's licence test.",
        },
    ).json()
    r2 = client.post(
        "/api/v1/learning/resources",
        headers=manager_headers,
        json={
            "title": "Two-Wheeler Balance Drill",
            "resource_type": "youtube",
            "vehicle_category": "two_wheeler",
            "topic": "vehicle_controls",
            "youtube_url": "https://www.youtube.com/watch?v=abcdefghijk",
        },
    ).json()

    # Enrol stu-1 in two active courses
    for course_id in ("course-lmv-101", "course-mcwg-102"):
        res = client.post(
            "/api/v1/learning/enrolments",
            headers=manager_headers,
            json={"student_id": "stu-1", "course_id": course_id, "vehicle_category": "both"},
        )
        assert res.status_code == 201

    now = datetime.now(UTC)
    early_due = (now + timedelta(days=3)).isoformat()
    late_due = (now + timedelta(days=10)).isoformat()

    # Assign r1 via BOTH courses AND directly to stu-1 (3 overlapping assignments!)
    a1 = client.post(
        "/api/v1/learning/assignments",
        headers=manager_headers,
        json={
            "resource_id": r1["id"],
            "target_type": "course",
            "course_id": "course-lmv-101",
            "due_at": late_due,
        },
    )
    assert a1.status_code == 201

    # Duplicate exact course assignment blocked with 409
    dup = client.post(
        "/api/v1/learning/assignments",
        headers=manager_headers,
        json={
            "resource_id": r1["id"],
            "target_type": "course",
            "course_id": "course-lmv-101",
        },
    )
    assert dup.status_code == 409

    a2 = client.post(
        "/api/v1/learning/assignments",
        headers=manager_headers,
        json={
            "resource_id": r1["id"],
            "target_type": "course",
            "course_id": "course-mcwg-102",
        },
    )
    assert a2.status_code == 201

    a3 = client.post(
        "/api/v1/learning/assignments",
        headers=instructor_headers,
        json={
            "resource_id": r1["id"],
            "target_type": "student",
            "student_id": "stu-1",
            "due_at": early_due,
            "notes": "Focus on regulatory signs before Friday.",
        },
    )
    assert a3.status_code == 201

    # Assign r2 only to course-mcwg-102
    assert (
        client.post(
            "/api/v1/learning/assignments",
            headers=manager_headers,
            json={
                "resource_id": r2["id"],
                "target_type": "course",
                "course_id": "course-mcwg-102",
            },
        ).status_code
        == 201
    )

    # stu-1 sees exactly 2 unique resources (r1 deduplicated with 3 sources & earliest due_at)
    feed = client.get("/api/v1/learning/students/stu-1/resources", headers=stu1_headers)
    assert feed.status_code == 200
    body = feed.json()
    assert body["total"] == 2
    by_id = {item["resource"]["id"]: item for item in body["items"]}
    assert len(by_id[r1["id"]]["assignment_sources"]) == 3
    assert by_id[r1["id"]]["due_at"] is not None
    assert by_id[r1["id"]]["completion"]["status"] == "not_started"

    # stu-2 cannot view stu-1's resources or update stu-1's completion
    assert client.get("/api/v1/learning/students/stu-1/resources", headers=stu2_headers).status_code == 403
    assert (
        client.put(
            f"/api/v1/learning/students/stu-1/completions/{r1['id']}",
            headers=stu2_headers,
            json={"status": "completed"},
        ).status_code
        == 403
    )

    # stu-2 cannot mark completion on an unassigned resource
    assert (
        client.put(
            f"/api/v1/learning/students/stu-2/completions/{r1['id']}",
            headers=stu2_headers,
            json={"status": "completed"},
        ).status_code
        == 403
    )

    # stu-1 marks r1 in_progress then completed -> summary updates cleanly without duplication
    prog = client.put(
        f"/api/v1/learning/students/stu-1/completions/{r1['id']}",
        headers=stu1_headers,
        json={"status": "in_progress", "progress_percent": 60},
    )
    assert prog.status_code == 200
    assert prog.json()["progress_percent"] == 60
    assert prog.json()["started_at"] is not None
    assert prog.json()["completed_at"] is None

    done = client.put(
        f"/api/v1/learning/students/stu-1/completions/{r1['id']}",
        headers=stu1_headers,
        json={"status": "completed"},
    )
    assert done.status_code == 200
    assert done.json()["progress_percent"] == 100
    assert done.json()["completed_at"] is not None

    summary = client.get("/api/v1/learning/students/stu-1/summary", headers=stu1_headers)
    assert summary.status_code == 200
    assert summary.json() == {
        "student_id": "stu-1",
        "total_assigned": 2,
        "completed_count": 1,
        "in_progress_count": 0,
        "not_started_count": 1,
        "completion_rate_pct": 50.0,
    }
