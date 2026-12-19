"""Create a local driving school through the real APIs on a fresh development database."""

import os
from datetime import UTC, datetime, timedelta
from getpass import getpass
from io import BytesIO
from zoneinfo import ZoneInfo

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
    def post(endpoint, **body):
        return request(admin, "POST", endpoint, body)

    def put(path, **body):
        return request(admin, "PUT", path, body)

    post("/auth/login", email="admin@example.com", password=password)
    now = datetime.now(UTC)
    today = now.astimezone(ZoneInfo("Asia/Kolkata")).date()
    category = "four_wheeler"
    scooter = "two_wheeler"
    profiles = {}
    for alias, role, name in (
        ("manager", "manager", "Ananya Rao"),
        ("staff", "technical_staff", "Nikhil Patil"),
        ("parent", "parent", "Meera Joshi"),
    ):
        profiles[alias] = post(
            "/auth/accounts",
            email=f"{alias}@example.com",
            password=password,
            display_name=name,
            role=role,
        )
    coaches = []
    for i, name in enumerate(
        (
            "Dev Kulkarni",
            "Kavita Sharma",
            "Adil Khan",
            "Riya Shah",
            "Ravi Jadhav",
            "Asha Nair",
            "Ishaan Patel",
            "Zara Ali",
            "Arjun Jain",
            "Nisha Roy",
        ),
        start=1,
    ):
        alias = "coach" if i == 1 else f"coach{i}"
        coach_id = post(
            "/auth/accounts",
            email=f"{alias}@example.com",
            password=password,
            display_name=name,
            role="instructor",
        )["operations_id"]
        coaches.append(coach_id)
        morning = i <= 5
        post(
            "/instructors",
            id=coach_id,
            qualifications="LMV, MCWG",
            categories=[category, scooter],
            weekdays=list(range(7)),
            opens="06:00" if morning else "13:00",
            closes="13:00" if morning else "20:00",
        )
    coach = coaches[0]
    settings = request(admin, "GET", "/scheduling/settings")
    settings.update(
        practical_duration_minutes=45,
        cancellation_notice_hours=3,
        late_cancellation_minutes=180,
    )
    put("/scheduling/settings", **settings)
    for weekday in range(7):
        post(
            "/scheduling/recurring-schedules",
            weekday=weekday,
            start_time="06:00",
            end_time="20:00",
        )
    request(
        student,
        "POST",
        "/auth/signup",
        {
            "email": "student@example.com",
            "password": password,
            "display_name": "Ira Joshi",
        },
    )
    request(
        student,
        "POST",
        "/auth/login",
        {"email": "student@example.com", "password": password},
    )
    sid = request(student, "PUT", "/students/me", {"phone": "9876543210"})["id"]
    request(
        student,
        "POST",
        "/students/me/guardians",
        {"parent_email": "parent@example.com", "relation": "mother"},
    )
    reg = request(
        student,
        "POST",
        "/students/me/registrations",
        {"categories": [category], "path": "direct"},
    )["registrations"][0]
    courses = {row["name"]: row for row in request(admin, "GET", "/courses")}
    course = courses["Car Learner"]
    root = f"/students/{sid}"
    post(
        f"{root}/registrations/{reg['id']}/review",
        status="approved",
        course_id=course["id"],
    )
    purchase = post("/courses/enrolments", course_id=course["id"], student_id=sid)
    put(f"/instructors/allocation/{sid}?instructor_id={coach}")
    pickup, dropoff = "Aundh, Pune", "Baner, Pune"
    route = post(
        "/routes",
        name="West Pune loop",
        categories=[category, scooter],
        pickups=[pickup, "Pashan, Pune"],
        dropoffs=[dropoff, pickup],
        checkpoints=["University Road, Pune"],
        distance_km=9,
        duration_minutes=45,
        difficulty="beginner",
    )
    post(
        "/routes",
        name="Kothrud traffic practice",
        categories=[category, scooter],
        pickups=["Karve Nagar, Pune"],
        dropoffs=["Kothrud, Pune"],
        checkpoints=["Paud Road, Pune"],
        distance_km=7,
        duration_minutes=45,
        difficulty="intermediate",
    )

    vehicles = []
    for index in range(1, 19):
        car = index <= 12
        vehicle = post(
            "/fleet/vehicles",
            category=category if car else scooter,
            plate=f"DEMO-MH-{index:02}",
            model="Swift" if car else "Activa",
            dual_control=car,
        )
        vehicles.append(vehicle["id"])
        post(
            "/fleet/documents",
            vehicle_id=vehicle["id"],
            kind="Insurance",
            reference=f"DEMO-POL-{index}",
            expires=(today + timedelta(days=15 + index * 6)).isoformat(),
        )
    for kind in (category, scooter):
        post("/fleet/requirements", category=kind, kind="Insurance", required=True)
    post(
        "/fleet/expenses",
        vehicle_id=vehicles[0],
        category="fuel",
        details="Training fleet petrol",
        reference="DEMO-PUMP-1",
        amount=2100,
        litres=20,
        unit_price=105,
        odometer=12540,
    )
    post(
        "/fleet/expenses",
        vehicle_id=vehicles[1],
        category="maintenance",
        details="Oil and filter service",
        reference="DEMO-SERVICE-1",
        amount=1750,
        parts=1250,
        labour=500,
        next_due=(today + timedelta(days=90)).isoformat(),
    )
    invoice = post(
        "/billing/invoices",
        course_id=course["id"],
        student_id=sid,
        category=category,
        enrolment_id=purchase["id"],
        payer_id=profiles["parent"]["operations_id"],
        payer_name=profiles["parent"]["display_name"],
        source="walk_in",
    )
    post(
        f"/billing/invoices/{invoice['id']}/payments",
        amount=2500,
        method="cash",
        idempotency_key="demo-course-deposit",
    )
    post(
        f"/billing/invoices/{invoice['id']}/payments",
        amount=5000,
        method="upi",
        reference="DEMO-UPI-1",
        idempotency_key="demo-course-balance",
    )

    def proof(kind):
        pdf = BytesIO()
        page = Canvas(pdf)
        page.drawString(50, 750, "FirstGear - fictional demo document - " + kind)
        page.save()
        doc = request(
            student,
            "POST",
            root + "/documents",
            data={"kind": kind},
            files={"file": ("demo.pdf", pdf.getvalue(), "application/pdf")},
        )
        put(f"{root}/documents/{doc['id']}/review", status="verified")
        return doc["id"]

    proof("identity")
    proof("address")
    application = post(root + "/licensing", kind="learner", category=category)
    path = f"{root}/licensing/{application['id']}"
    put(path + "/submission", external_reference="DEMO-LL-01")
    post(
        path + "/appointments",
        starts_at=(now - timedelta(days=1)).isoformat(),
        location="Demo RTO",
    )
    put(path + "/result", attempt_number=1, outcome="passed")
    put(
        path + "/licence",
        document_id=proof("learner_licence"),
        number="DEMO-LEARNER",
        valid_from=today.isoformat(),
        valid_until=(today + timedelta(days=180)).isoformat(),
    )
    resource = post(
        "/learning/resources",
        title="Before your first lesson",
        resource_type="theory_lesson",
        vehicle_category=category,
        content_body="Review the dashboard controls with your instructor.",
    )
    post(
        "/learning/assignments",
        resource_id=resource["id"],
        target_type="course",
        course_id=str(course["id"]),
    )
    questions = []
    for prompt, options, correct, explanation in (
        (
            "Before changing lanes, what should you check?",
            ["Only the road ahead", "Mirrors and blind spots"],
            1,
            "A vehicle can be outside the field of view of your mirrors.",
        ),
        (
            "At a stop sign, what is the first action?",
            ["Come to a complete stop", "Sound the horn"],
            0,
            "Stop fully and check for traffic before proceeding.",
        ),
    ):
        question = post(
            "/learning/questions",
            prompt=prompt,
            options=options,
            correct_option_index=correct,
            explanation=explanation,
            topic="Safety",
        )
        questions.append(question["id"])
    exam = post(
        "/learning/exams",
        title="Ready for the road",
        exam_type="practice_exam",
        question_ids=questions,
        time_limit_minutes=5,
    )
    post(f"/learning/exams/{exam['id']}/assignments", student_ids=[sid])
    tomorrow = (now.astimezone(ZoneInfo("Asia/Kolkata")) + timedelta(days=1)).replace(
        hour=9, minute=0, second=0, microsecond=0
    )
    for day in (0, 2):
        start = tomorrow + timedelta(days=day)
        post(
            "/scheduling/bookings",
            student_id=sid,
            instructor_id=coach,
            vehicle_id=vehicles[0],
            route_id=route["id"],
            category=category,
            kind="practical",
            pickup=pickup,
            dropoff=dropoff,
            start_at=start.isoformat(),
            end_at=(start + timedelta(minutes=45)).isoformat(),
        )

    for index, (name, source) in enumerate(
        (("Anuj Bhat", "phone"), ("Leena Das", "website"), ("Rohan Verma", "walk_in"))
    ):
        phone = f"980000000{index}"
        lead = post(
            "/enquiries",
            name=name,
            phone=phone,
            source=source,
            notes="Interested in weekend lessons",
            follow_up_at=(now + timedelta(hours=index - 1)).isoformat(),
        )
        if source == "walk_in":
            record = post(
                "/students/admissions",
                name=name,
                phone=phone,
                categories=[scooter],
                enquiry_id=lead["id"],
                path="trial",
            )
            start = tomorrow + timedelta(hours=1)
            post(
                "/scheduling/bookings",
                student_id=record["student"]["id"],
                instructor_id=coaches[1],
                vehicle_id=vehicles[-1],
                route_id=route["id"],
                category=scooter,
                kind="trial",
                pickup=pickup,
                dropoff=dropoff,
                start_at=start.isoformat(),
                end_at=(start + timedelta(hours=1)).isoformat(),
            )

    dashboard = request(student, "GET", "/dashboard/student")
    if dashboard["learners_licence_status"] != "verified":
        raise RuntimeError("Demo licence was not verified.")
    request(student, "POST", "/auth/logout")
    request(
        student,
        "POST",
        "/auth/login",
        {"email": "parent@example.com", "password": password},
    )
    family = request(student, "GET", f"/students/parent/children/{sid}")
    if len(family["upcoming_sessions"]) != 2 or len(family["invoices"]) != 1:
        raise RuntimeError(
            "The parent dashboard is missing the student's timetable or invoice."
        )
    request(student, "POST", "/auth/logout")
    request(admin, "POST", "/auth/logout")
    return sid, coach, course["id"]


def main():
    if get_settings().app_env != "development" or engine.url.host not in (
        "127.0.0.1",
        "localhost",
    ):
        raise SystemExit("The demo is limited to local development databases.")
    with engine.begin() as connection:
        # Keep commits made by individual API handlers inside one database transaction.
        def session():
            return SessionLocal(
                bind=connection, join_transaction_mode="create_savepoint"
            )

        def demo_db():
            with session() as db:
                yield db

        with session() as db:
            if db.scalar(select(Account.id).limit(1)):
                raise SystemExit(
                    "Accounts already exist. No changes made. Use a fresh database for the demo."
                )
            password = os.getenv("FIRSTGEAR_DEMO_PASSWORD") or getpass(
                "Demo password (15+ characters): "
            )
            create_account(
                db,
                Signup(
                    email="admin@example.com",
                    display_name="Demo Admin",
                    password=password,
                ),
                Role.ADMINISTRATOR,
            )
        app.dependency_overrides[get_db] = demo_db
        try:
            with TestClient(app) as admin, TestClient(app) as student:
                sid, coach, course = populate(admin, student, password)
        finally:
            app.dependency_overrides.pop(get_db, None)
    print(f"Student ID {sid}, instructor ID {coach}, course ID {course}")
    print(
        "Demo logins at example.com: admin, manager, staff, parent, student, coach, coach2–coach10."
    )


if __name__ == "__main__":
    main()
