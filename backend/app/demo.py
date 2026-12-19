"""Create a local driving school through the real APIs on a fresh development database."""
import os
from datetime import UTC, datetime, timedelta
from getpass import getpass
from io import BytesIO

from fastapi.testclient import TestClient
from reportlab.pdfgen.canvas import Canvas
from sqlalchemy import select

from app.core.config import get_settings
from app.db.session import SessionLocal, engine, get_db
from app.main import app
from app.modules.identity.models import Account, Role
from app.modules.identity.schemas import Signup
from app.modules.identity.service import create_account


def request(client, method, path, body=None, **kwargs):
    response = client.request(method, "/api/v1" + path, json=body, **kwargs)
    if not response.is_success:
        raise RuntimeError(f"{method} {path} failed: {response.text}")
    return response.json() if response.content else None


def populate(admin, student, password):
    def post(path, **body):
        return request(admin, "POST", path, body)

    def put(path, **body):
        return request(admin, "PUT", path, body)

    post("/auth/login", email="admin@example.com", password=password)
    coach = post("/auth/accounts", email="coach@example.com", password=password,
                 display_name="Demo Coach", role="instructor")["operations_id"]
    request(student, "POST", "/auth/signup", dict(
        email="student@example.com", password=password, display_name="Demo Student"))
    request(student, "POST", "/auth/login", dict(email="student@example.com", password=password))
    sid = request(student, "PUT", "/students/me", dict(phone="9876543210"))["id"]
    category = "four_wheeler"
    reg = request(student, "POST", "/students/me/registrations",
                  dict(categories=[category], path="direct"))["registrations"][0]
    course = post("/courses", name="City driving", category=category, price=2000, lesson_count=5,
                  duration_days=30, curriculum="Controls, junctions and parking", requirements="")
    root = f"/students/{sid}"
    post(f"{root}/registrations/{reg['id']}/review", status="approved", course_id=course["id"])
    post("/instructors", id=coach, qualifications="LMV", categories=[category],
         weekdays=list(range(7)), opens="07:00", closes="19:00")
    put(f"/instructors/allocation/{sid}?instructor_id={coach}")
    post("/routes", name="City Loop", categories=[category], pickups=["North Gate"],
         dropoffs=["South Gate"], distance_km=6, duration_minutes=60, difficulty="beginner")
    post("/fleet/vehicles", category=category, plate="DEMO-01")
    invoice = post("/billing/invoices", course_id=course["id"], student_id=sid, category=category)
    post(f"/billing/invoices/{invoice['id']}/payments", amount=2000, method="cash",
         idempotency_key="demo-city-course-payment")

    def proof(kind):
        pdf = BytesIO()
        page = Canvas(pdf)
        page.drawString(50, 750, "FirstGear - fictional demo document - " + kind)
        page.save()
        doc = request(student, "POST", root + "/documents", data={"kind": kind},
                      files={"file": ("demo.pdf", pdf.getvalue(), "application/pdf")})
        put(f"{root}/documents/{doc['id']}/review", status="verified")
        return doc["id"]

    proof("identity")
    proof("address")
    now = datetime.now(UTC)
    application = post(root + "/licensing", kind="learner", category=category)
    path = f"{root}/licensing/{application['id']}"
    put(path + "/submission", external_reference="DEMO-LL-01")
    post(path + "/appointments", starts_at=(now - timedelta(days=1)).isoformat(), location="Demo RTO")
    put(path + "/result", attempt_number=1, outcome="passed")
    put(path + "/licence", document_id=proof("learner_licence"), number="DEMO-LEARNER",
        valid_from=now.date().isoformat(), valid_until=(now + timedelta(days=180)).date().isoformat())
    resource = post("/learning/resources", title="Before your first lesson", resource_type="theory_lesson",
                    vehicle_category=category, content_body="Review the dashboard controls with your instructor.")
    post("/learning/assignments", resource_id=resource["id"], target_type="course", course_id=str(course["id"]))
    dashboard = request(student, "GET", "/dashboard/student")
    if dashboard["learners_licence_status"] != "verified":
        raise RuntimeError("Demo licence was not verified.")
    print(f"Student ID {sid}, instructor ID {coach}, course ID {course['id']}")


def main():
    if get_settings().app_env != "development" or engine.url.host not in ("127.0.0.1", "localhost"):
        raise SystemExit("The demo is limited to local development databases.")
    with engine.begin() as connection:
        # Keep commits made by individual API handlers inside one database transaction.
        def session():
            return SessionLocal(bind=connection, join_transaction_mode="create_savepoint")

        def demo_db():
            with session() as db:
                yield db

        with session() as db:
            if db.scalar(select(Account.id).limit(1)):
                raise SystemExit("Accounts already exist. No changes made. Use a fresh database for the demo.")
            password = os.getenv("FIRSTGEAR_DEMO_PASSWORD") or getpass("Demo password (15+ characters): ")
            create_account(db, Signup(email="admin@example.com", display_name="Demo Admin",
                                      password=password), Role.ADMINISTRATOR)
        app.dependency_overrides[get_db] = demo_db
        try:
            with TestClient(app) as admin, TestClient(app) as student:
                populate(admin, student, password)
        finally:
            app.dependency_overrides.pop(get_db, None)


if __name__ == "__main__":
    main()
