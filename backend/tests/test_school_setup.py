"""Owner onboarding reads current setup and leaves the existing school untouched."""
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401 - register the shared model metadata
from app.db.base import Base
from app.db.session import get_db
from app.modules.billing.models import BillingSettings
from app.modules.courses.models import Course
from app.modules.dashboard.api import router as dashboard_router
from app.modules.fleet.models import Vehicle
from app.modules.identity.models import Role
from app.modules.identity.router import router as identity_router
from app.modules.identity.schemas import Signup
from app.modules.identity.service import create_account
from app.modules.instructors.models import Instructor
from app.modules.routes.models import Route
from app.modules.scheduling.models import Booking
from app.modules.scheduling.policy import SchoolPolicy
from app.modules.students.models import Student


def test_school_setup_owner_only_and_tracks_saved_steps():
    db_engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(db_engine)
    session = sessionmaker(bind=db_engine)
    app = FastAPI()
    app.include_router(identity_router)
    app.include_router(dashboard_router)

    def use_db():
        with session() as db:
            yield db

    app.dependency_overrides[get_db] = use_db
    password = "school setup regression password"
    with session() as db:
        for role in (Role.ADMINISTRATOR, Role.MANAGER):
            create_account(db, Signup(email=f"{role}@example.com", display_name=role, password=password), role)

    path = "/dashboard/school-setup"
    try:
        with TestClient(app) as owner, TestClient(app) as manager:
            assert owner.get(path).status_code == 401
            for client, role in ((owner, Role.ADMINISTRATOR), (manager, Role.MANAGER)):
                assert client.post("/auth/login", json={"email": f"{role}@example.com", "password": password}).status_code == 200
            assert manager.get(path).status_code == 403
            response = owner.get(path)
            assert response.status_code == 200
            assert response.json() == {
                "school_policy": False, "billing_settings": False, "course": False,
                "instructor_account": False, "instructor_profile": False, "vehicle": False,
                "route": False, "has_school_activity": False,
            }

            with session() as db:
                coach = create_account(db, Signup(email="coach@example.com", display_name="Coach", password=password), Role.INSTRUCTOR)
                learner = create_account(db, Signup(email="learner@example.com", display_name="Learner", password=password), Role.STUDENT)
                coach_id, learner_id = coach.operations_id, learner.operations_id
            flags = owner.get(path).json()
            assert flags["instructor_account"] and not flags["instructor_profile"]

            with session.begin() as db:
                db.add_all([
                    SchoolPolicy(id=1), BillingSettings(id=1, supplier_name="Test school"),
                    Course(name="Car lesson", category="four_wheeler", price=Decimal("450.00"), duration_days=1,
                           lesson_count=1, curriculum="Controls", requirements="", active=True, additional=False),
                    Instructor(id=coach_id, qualifications="Car", categories=["four_wheeler"],
                               weekdays=[0, 1, 2, 3, 4], opens="08:00", closes="17:00", leave=[], active=True),
                    Route(name="City loop", categories=["four_wheeler"], pickups=["School"], dropoffs=["School"],
                          checkpoints=[], distance_km=2, duration_minutes=45, difficulty="beginner", active=True),
                ])
                vehicle = Vehicle(plate="TEST-SETUP", category="four_wheeler", active=True)
                db.add(vehicle)
                db.flush()
                vehicle_id = vehicle.id
            flags = owner.get(path).json()
            assert not flags.pop("has_school_activity")
            assert all(flags.values())

            with session.begin() as db:
                db.add(Student(id=learner_id, phone="5550101"))
                db.flush()
                now = datetime.now(UTC)
                db.add(Booking(student_id=learner_id, instructor_id=coach_id, vehicle_id=vehicle_id,
                               category="four_wheeler", kind="trial", status="confirmed",
                               start_at=now, end_at=now + timedelta(minutes=45)))
                db.get(Vehicle, vehicle_id).active = False
            flags = owner.get(path).json()
            assert flags["has_school_activity"] and not flags["vehicle"]
    finally:
        db_engine.dispose()
