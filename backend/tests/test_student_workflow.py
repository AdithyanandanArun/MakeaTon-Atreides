"""Exercise the core workflow with the published operations table shapes."""

import os
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text

from app.db.session import SessionLocal, engine
from app.main import app
from app.modules.identity.models import Role
from app.modules.identity.schemas import Signup
from app.modules.identity.service import create_account

pytestmark = pytest.mark.skipif(
    os.environ.get("FIRSTGEAR_TEST_POSTGRES") != "1",
    reason="Requires a migrated disposable PostgreSQL database.",
)

CONTRACT_TABLES = {
    "courses": "id int PRIMARY KEY, name text, category text, active bool, additional bool, lesson_count int",
    "bookings": """id int PRIMARY KEY, student_id int, category text, status text, kind text,
                   start_at timestamptz, end_at timestamptz, vehicle_id int, instructor_id int""",
    "driving_readiness_records": "id text PRIMARY KEY, student_id text, vehicle_category text, status text, created_at timestamptz",
    "instructors": "id int PRIMARY KEY, active bool",
    "allocations": "student_id int PRIMARY KEY, instructor_id int",
}


@pytest.fixture
def downstream_tables():
    schemas = inspect(engine)
    assert not any(schemas.has_table(name) for name in CONTRACT_TABLES), (
        "Run the core contract test before installing the downstream schema."
    )
    with engine.begin() as connection:
        for name, definition in CONTRACT_TABLES.items():
            connection.execute(text(f"CREATE TABLE {name} ({definition})"))
    try:
        yield
    finally:
        with engine.begin() as connection:
            for name in reversed(CONTRACT_TABLES):
                connection.execute(text(f"DROP TABLE {name}"))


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


def test_registration_to_driving_licence(downstream_tables):
    with TestClient(app) as student, TestClient(app) as admin, TestClient(app) as instructor, TestClient(app) as other:
        sign_in(student, Role.STUDENT)
        sign_in(admin, Role.ADMINISTRATOR)
        instructor_id = sign_in(instructor, Role.INSTRUCTOR)
        sign_in(other, Role.STUDENT)
        root = "/api/v1/students"
        profile = checked(student.put(f"{root}/me", json={"phone": "+919876543210"}))
        student_id = profile["id"]
        operational_instructor = student_id
        booking_base = student_id * 10
        record_path = f"{root}/{student_id}"
        checked(instructor.get(record_path), 404)

        submitted = checked(student.post(f"{root}/me/registrations", json={
            "categories": ["four_wheeler", "two_wheeler"], "path": "trial",
        }))
        four = next(row for row in submitted["registrations"] if row["category"] == "four_wheeler")
        two = next(row for row in submitted["registrations"] if row["category"] == "two_wheeler")
        now = datetime.now(UTC)
        with engine.begin() as connection:
            connection.execute(text("INSERT INTO courses VALUES (1, 'Road training', 'both', true, false, 1)"))
            connection.execute(text("INSERT INTO instructors VALUES (:instructor, true)"),
                               {"instructor": operational_instructor})
            connection.execute(text("INSERT INTO allocations VALUES (:student, :instructor)"),
                               {"student": student_id, "instructor": operational_instructor})
            for row_id, category, kind, status, offset in (
                (1, "four_wheeler", "trial", "completed", -5),
                (2, "two_wheeler", "trial", "completed", -5),
                (3, "four_wheeler", "practical", "completed", -4),
                (4, "four_wheeler", "test", "confirmed", -3),
                (5, "four_wheeler", "test", "confirmed", -2),
            ):
                at = now + timedelta(hours=offset)
                connection.execute(text("""INSERT INTO bookings VALUES
                    (:id, :student, :category, :status, :kind, :starts, :ends, 1, :instructor)"""),
                    {"id": booking_base + row_id, "student": student_id, "category": category, "status": status,
                     "kind": kind, "starts": at, "ends": at + timedelta(minutes=45), "instructor": operational_instructor})
            connection.execute(text("""INSERT INTO driving_readiness_records VALUES
                ('decision', :student, 'four_wheeler', 'ready_for_test', :at)"""),
                {"student": str(student_id), "at": now})
        checked(admin.put(f"/api/v1/audit/instructor-links/{instructor_id}", json={"instructor_id": operational_instructor}), 204)
        checked(instructor.get(record_path))
        checked(other.get(record_path), 404)

        for row, booking_id in ((four, 1), (two, 2)):
            path = f"{record_path}/registrations/{row['id']}"
            checked(admin.post(f"{path}/convert", json={"booking_id": booking_base + booking_id}))
            checked(admin.post(f"{path}/review", json={"status": "approved", "course_id": 1}))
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
            "starts_at": (now - timedelta(hours=5)).isoformat(), "location": "Test centre",
        }))
        checked(admin.put(f"{learner_path}/result", json={"attempt_number": 1, "outcome": "passed"}))
        learner_doc = proof(student, admin, documents, "learner_licence")
        checked(admin.put(f"{learner_path}/licence", json={
            "document_id": learner_doc, "number": "LICENCE-TEST",
            "valid_from": (now - timedelta(days=30)).date().isoformat(),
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
        checked(admin.post(f"{driving_path}/appointments", json={**appointment, "booking_id": booking_base + 4}))
        checked(admin.put(f"{driving_path}/result", json={
            "attempt_number": 1, "outcome": "failed", "failure_reason": "Missed course marker",
        }))
        checked(admin.post(f"{driving_path}/appointments", json={
            "starts_at": (now - timedelta(hours=2)).isoformat(), "location": "Test centre", "booking_id": booking_base + 5,
        }))
        checked(admin.put(f"{driving_path}/result", json={"attempt_number": 1, "outcome": "passed"}), 409)
        checked(admin.put(f"{driving_path}/result", json={"attempt_number": 2, "outcome": "passed"}))
        driving_doc = proof(student, admin, documents, "driving_licence")
        issued = checked(admin.put(f"{driving_path}/licence", json={
            "document_id": driving_doc, "number": "DRIVING-TEST",
            "valid_from": now.date().isoformat(), "valid_until": (now + timedelta(days=365)).date().isoformat(),
        }))
        assert issued["status"] == "issued"
        assert [row["outcome"] for row in issued["attempts"]] == ["failed", "passed"]
        assert issued["attempts"][-1]["vehicle_id"] == 1
        checked(student.get("/api/v1/audit"), 403)
        checked(instructor.get("/api/v1/audit"), 403)
        events = checked(admin.get("/api/v1/audit", params={
            "action": "document.verified", "target_id": str(driving_doc),
        }))
        assert events["total"] == 1
        assert "private proof" not in str(events)


def test_operations_mutations_audit_with_transaction(downstream_tables):
    from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

    class ContractBase(DeclarativeBase):
        pass

    class BookingContract(ContractBase):
        __tablename__ = "bookings"
        id: Mapped[int] = mapped_column(primary_key=True)
        status: Mapped[str]

    class PaymentContract(ContractBase):
        __tablename__ = "billing_payments"
        id: Mapped[int] = mapped_column(primary_key=True)
        amount: Mapped[int]

    PaymentContract.__table__.create(engine)
    try:
        with TestClient(app) as admin:
            actor_id = sign_in(admin, Role.ADMINISTRATOR)
            with SessionLocal() as db:
                db.info["actor_id"] = UUID(actor_id)
                booking = BookingContract(id=7, status="confirmed")
                payment = PaymentContract(id=7, amount=1)
                db.add_all([booking, payment])
                db.commit()
                booking.status = "cancelled"
                db.commit()
                payment.amount = 2
                db.flush()
                db.rollback()

            response = checked(admin.get("/api/v1/audit", params={"actor_id": actor_id}))
            assert {row["action"] for row in response["items"]} == {
                "booking.created", "payment.created", "booking.updated",
            }
    finally:
        PaymentContract.__table__.drop(engine)
