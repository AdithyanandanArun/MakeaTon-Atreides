"""Exercise the core workflow against the integrated PostgreSQL schema."""

import os
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db.session import SessionLocal
from app.main import app
from app.modules.audit.models import AuditEvent
from app.modules.billing.models import Payment
from app.modules.identity.models import Role
from app.modules.identity.schemas import Signup
from app.modules.identity.service import create_account
from app.modules.instructors.service import SCHOOL
from app.modules.scheduling.models import Booking

pytestmark = pytest.mark.skipif(
    os.environ.get("FIRSTGEAR_TEST_POSTGRES") != "1",
    reason="Requires a migrated disposable PostgreSQL database.",
)

def checked(response, status=200):
    assert response.status_code == status, response.text
    return response.json() if response.content else None


def sign_in(client, role):
    credentials = {
        "email": f"{role.value}-{uuid4().hex}@example.com",
        "display_name": role.value,
        "password": "workflow test passphrase",
    }
    if role == Role.STUDENT:
        created = checked(client.post("/api/v1/auth/signup", json=credentials), 201)
    else:
        with SessionLocal() as db:
            account = create_account(db, Signup(**credentials), role)
            created = {"id": str(account.id)}
    checked(client.post("/api/v1/auth/login", json=credentials))
    return created["id"]


def proof(student, admin, path, kind):
    uploaded = checked(student.post(path, data={"kind": kind},
                                    files={"file": ("proof.pdf", b"%PDF-1.4\nprivate proof")}), 201)
    doc_id = uploaded["id"]
    checked(admin.put(f"{path}/{doc_id}/review", json={"status": "verified"}))
    return doc_id


def test_registration_to_driving_licence():
    with TestClient(app) as student, TestClient(app) as admin, TestClient(app) as instructor, TestClient(app) as other:
        sign_in(admin, Role.ADMINISTRATOR)
        sign_in(student, Role.STUDENT)
        instructor_id = sign_in(instructor, Role.INSTRUCTOR)
        sign_in(other, Role.STUDENT)
        root = "/api/v1/students"
        profile = checked(student.put(f"{root}/me", json={"phone": "+919876543210"}))
        student_id = profile["id"]
        operational_instructor = checked(instructor.get("/api/v1/auth/me"))["operations_id"]
        record_path = f"{root}/{student_id}"
        checked(instructor.get(record_path), 404)

        submitted = checked(student.post(f"{root}/me/registrations", json={
            "categories": ["four_wheeler", "two_wheeler"], "path": "trial",
        }))
        four = next(row for row in submitted["registrations"] if row["category"] == "four_wheeler")
        two = next(row for row in submitted["registrations"] if row["category"] == "two_wheeler")
        now = datetime.now(UTC)
        today = now.astimezone(SCHOOL).date()
        course = checked(admin.post("/api/v1/courses", json={
            "name": "Road training", "category": "combined", "price": 1000, "duration_days": 10,
            "lesson_count": 1, "curriculum": "Roads", "requirements": "",
        }))
        checked(admin.post("/api/v1/instructors", json={
            "id": operational_instructor, "qualifications": "A", "categories": ["two_wheeler", "four_wheeler"],
            "weekdays": list(range(7)), "opens": "06:00", "closes": "21:00",
        }))
        checked(admin.put(f"/api/v1/instructors/allocation/{student_id}?instructor_id={operational_instructor}"))
        ids = {}
        for category in ("four_wheeler", "two_wheeler"):
            vehicle = checked(admin.post("/api/v1/fleet/vehicles", json={
                "category": category, "plate": uuid4().hex[:10].upper(),
            }), 201)
            ids[category] = vehicle["id"]
        reservations = {}
        with SessionLocal.begin() as db:
            for number, category, kind, status, offset in (
                (1, "four_wheeler", "trial", "completed", -6),
                (2, "two_wheeler", "trial", "completed", -5),
                (3, "four_wheeler", "practical", "completed", -4),
                (4, "four_wheeler", "test", "confirmed", -3),
                (5, "four_wheeler", "test", "confirmed", -2),
            ):
                at = now + timedelta(hours=offset)
                booking = Booking(student_id=student_id, instructor_id=operational_instructor,
                                  vehicle_id=ids[category], category=category, status=status,
                                  kind=kind, start_at=at, end_at=at + timedelta(minutes=45))
                db.add(booking)
                db.flush()
                reservations[number] = booking.id
        rubrics = checked(instructor.get("/api/v1/assessments/rubrics?vehicle_category=four_wheeler"))
        checked(instructor.post("/api/v1/assessments/lessons", json={
            "lesson_id": str(reservations[3]), "student_id": str(student_id),
            "vehicle_category": "four_wheeler", "objectives": "Test preparation",
            "feedback": "Demonstrated safe driving.", "test_recommendation": "recommended_for_test",
            "skill_ratings": [{"rubric_item_id": row["id"], "score": 5} for row in rubrics],
        }), 201)
        checked(instructor.post(f"/api/v1/assessments/students/{student_id}/readiness", json={
            "vehicle_category": "four_wheeler", "status": "ready_for_test", "rationale": "Ready to test",
        }), 201)
        checked(admin.put(f"/api/v1/audit/instructor-links/{instructor_id}", json={"instructor_id": operational_instructor}), 204)
        checked(instructor.get(record_path))
        checked(other.get(record_path), 404)

        for row, booking_id in ((four, 1), (two, 2)):
            path = f"{record_path}/registrations/{row['id']}"
            checked(admin.post(f"{path}/convert", json={"booking_id": reservations[booking_id]}))
            checked(admin.post(f"{path}/review", json={"status": "approved", "course_id": course["id"]}))
        assert len(checked(student.get(f"{root}/me"))["registrations"]) == 2

        documents = f"{record_path}/documents"
        licence = f"{record_path}/licensing"
        eligibility = f"{licence}/eligibility/four_wheeler"
        assert not checked(student.get(eligibility))["eligible"]
        checked(admin.post(licence, json={"kind": "learner", "category": "four_wheeler"}), 409)
        identity = proof(student, admin, documents, "identity")
        proof(student, admin, documents, "address")
        checked(other.get(f"{documents}/{identity}/file"), 404)
        checked(instructor.get(f"{documents}/{identity}/file"), 404)

        learner = checked(admin.post(licence, json={"kind": "learner", "category": "four_wheeler"}))
        learner_path = f"{licence}/{learner['id']}"
        checked(admin.put(f"{learner_path}/submission", json={"external_reference": "LL-TEST-1"}))
        checked(admin.put(f"{learner_path}/submission", json={"external_reference": "LL-TEST-1"}))
        packet = admin.get(f"{learner_path}/paperwork")
        assert packet.status_code == 200 and "LL-TEST-1" in packet.text
        assert packet.headers["cache-control"] == "private, no-store"
        checked(student.get(f"{learner_path}/paperwork"), 403)
        checked(admin.post(f"{learner_path}/appointments", json={
            "starts_at": (now - timedelta(days=32)).isoformat(), "location": "Test centre",
        }))
        checked(admin.put(f"{learner_path}/result", json={"attempt_number": 1, "outcome": "passed"}))
        learner_doc = proof(student, admin, documents, "learner_licence")
        checked(admin.put(f"{learner_path}/licence", json={
            "document_id": learner_doc, "number": "LICENCE-TEST",
            "valid_from": (today - timedelta(days=31)).isoformat(),
            "valid_until": (now + timedelta(days=30)).date().isoformat(),
        }))
        assert checked(student.get(eligibility))["eligible"]
        assert not checked(student.get(f"{licence}/eligibility/two_wheeler"))["eligible"]
        assert not checked(student.get(eligibility, params={"on": (now + timedelta(days=31)).date()}))["eligible"]

        driving = checked(admin.post(licence, json={"kind": "driving", "category": "four_wheeler"}))
        driving_path = f"{licence}/{driving['id']}"
        checked(admin.put(f"{driving_path}/submission", json={"external_reference": "DL-TEST-1"}))
        appointment = {"starts_at": (now - timedelta(hours=3)).isoformat(), "location": "Test centre"}
        checked(admin.post(f"{driving_path}/appointments", json=appointment), 422)
        checked(admin.post(f"{driving_path}/appointments", json={**appointment, "booking_id": reservations[4]}))
        checked(admin.put(f"{driving_path}/result", json={
            "attempt_number": 1, "outcome": "failed", "failure_reason": "Missed course marker",
        }))
        checked(admin.post(f"{driving_path}/appointments", json={
            "starts_at": (now - timedelta(hours=2)).isoformat(), "location": "Test centre", "booking_id": reservations[5],
        }))
        checked(admin.put(f"{driving_path}/result", json={"attempt_number": 1, "outcome": "passed"}), 409)
        checked(admin.put(f"{driving_path}/result", json={"attempt_number": 2, "outcome": "passed"}))
        driving_doc = proof(student, admin, documents, "driving_licence")
        issued = checked(admin.put(f"{driving_path}/licence", json={
            "document_id": driving_doc, "number": "DRIVING-TEST",
            "valid_from": today.isoformat(), "valid_until": (now + timedelta(days=365)).date().isoformat(),
        }))
        assert issued["status"] == "issued"
        dashboard = checked(student.get("/api/v1/dashboard/student?vehicle_category=four_wheeler"))
        assert dashboard["licence_issued"] and dashboard["driving_test_attempts"] == 2
        assert dashboard["registration_status"] == "enrolled"
        assert dashboard["documents_status"] == "verified"
        assert dashboard["learners_licence_number"] == "LICENCE-TEST"
        assert checked(instructor.get("/api/v1/dashboard/instructor"))["assigned_students_count"] == 1
        assert checked(student.get("/api/v1/notifications"))["total"] >= 3
        checked(other.get(f"/api/v1/dashboard/students/{student_id}/summary"), 403)
        assert [row["outcome"] for row in issued["attempts"]] == ["failed", "passed"]
        assert issued["attempts"][-1]["vehicle_id"] == ids["four_wheeler"]
        checked(student.get("/api/v1/audit"), 403)
        checked(instructor.get("/api/v1/audit"), 403)
        events = checked(admin.get("/api/v1/audit", params={
            "action": "document.verified", "target_id": str(driving_doc),
        }))
        assert events["total"] == 1
        assert "private proof" not in str(events)


def test_operations_mutations_audit_with_transaction():
    with TestClient(app) as admin, TestClient(app) as student:
        actor_id = sign_in(admin, Role.ADMINISTRATOR)
        sign_in(student, Role.STUDENT)
        student_id = checked(student.put("/api/v1/students/me", json={"phone": "919998887777"}))["id"]
        course = checked(admin.post("/api/v1/courses", json={
            "name": "Driving", "category": "four_wheeler", "price": 500, "lesson_count": 2,
            "duration_days": 3, "curriculum": "Road", "requirements": "",
        }))
        invoice = checked(admin.post("/api/v1/billing/invoices", json={
            "course_id": course["id"], "student_id": student_id, "category": "four_wheeler",
        }), 201)
        payment = checked(admin.post(f"/api/v1/billing/invoices/{invoice['id']}/payments", json={
            "amount": 500, "method": "cash", "idempotency_key": uuid4().hex,
        }), 201)
        with SessionLocal() as db:
            db.info["actor_id"] = UUID(actor_id)
            stored = db.get(Payment, payment["id"])
            stored.amount = 400
            db.flush()
            assert db.scalar(select(AuditEvent).filter_by(actor_id=UUID(actor_id), action="payment.updated"))
            db.rollback()
        events = checked(admin.get("/api/v1/audit", params={"actor_id": actor_id, "target_type": "payment"}))
        assert [row["action"] for row in events["items"]] == ["payment.created"]
