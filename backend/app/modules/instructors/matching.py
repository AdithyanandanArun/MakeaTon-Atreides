"""Advisory matching; caller remains responsible for booking conflicts and approval."""
from datetime import time
from sqlalchemy import select
from app.modules.fleet.models import Vehicle
from .models import InstructorMatchingProfile, StudentMatchingPreference, VehicleTransmission
from .service import InstructorCalendar, SCHOOL


def rank_suggestions(db, student_id, category, start_at, end_at, vehicle_ids):
    if start_at.tzinfo is None or end_at.tzinfo is None or end_at <= start_at:
        raise ValueError("An ordered, timezone-aware interval is required")
    preference = db.get(StudentMatchingPreference, student_id)
    calendar = InstructorCalendar(db, start_at, end_at)
    vehicles = db.execute(select(Vehicle, VehicleTransmission.transmission).outerjoin(
        VehicleTransmission, VehicleTransmission.vehicle_id == Vehicle.id
    ).where(Vehicle.id.in_(vehicle_ids), Vehicle.active.is_(True), Vehicle.category == category)).all()
    profiles = {p.instructor_id: p for p in db.scalars(select(InstructorMatchingProfile))}
    start, end = start_at.astimezone(SCHOOL), end_at.astimezone(SCHOOL)
    suggestions = []
    for instructor_id in calendar.instructors:
        if not calendar.eligible(instructor_id, category, start_at, end_at):
            continue
        for vehicle, transmission in vehicles:
            mismatches = []
            if preference:
                if preference.transmission and preference.transmission != transmission:
                    mismatches.append("transmission" if transmission else "transmission_unknown")
                if preference.male_instructor and (instructor_id not in profiles or profiles[instructor_id].woman):
                    mismatches.append("male_instructor")
                if preference.woman_instructor and not (profiles.get(instructor_id) and profiles[instructor_id].woman):
                    mismatches.append("woman_instructor")
                if preference.windows and not any(
                    w["weekday"] == start.weekday() and start.date() == end.date()
                    and time.fromisoformat(w["opens"]) <= start.time()
                    and end.time() <= time.fromisoformat(w["closes"])
                    for w in preference.windows
                ):
                    mismatches.append("time_window")
            suggestions.append({"instructor_id": instructor_id, "vehicle_id": vehicle.id,
                "transmission": transmission, "mismatches": mismatches,
                "requires_approval": bool(mismatches)})
    return sorted(suggestions, key=lambda s: (len(s["mismatches"]), s["instructor_id"], s["vehicle_id"]))
