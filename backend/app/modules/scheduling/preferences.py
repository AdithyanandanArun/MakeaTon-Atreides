"""Load preferences once per availability search, never once per candidate."""
from sqlalchemy import select

from app.modules.instructors.models import (
    InstructorMatchingProfile, StudentMatchingPreference, VehicleTransmission,
)


class SlotPreferences:
    def __init__(self, db, student_id, windows):
        pref = db.get(StudentMatchingPreference, student_id) if student_id else None
        self.windows = windows
        if pref and pref.windows:
            self.windows = [
                {"weekdays": [w["weekday"]], "start": w["opens"], "end": w["closes"]}
                for w in pref.windows
            ]
        self.vehicles = self.coaches = None
        if pref and pref.transmission:
            self.vehicles = set(db.scalars(select(VehicleTransmission.vehicle_id).where(
                VehicleTransmission.transmission == pref.transmission)))
        if pref and (pref.woman_instructor or pref.male_instructor):
            self.coach_label = "woman instructor" if pref.woman_instructor else "male instructor"
            self.coaches = set(db.scalars(select(InstructorMatchingProfile.instructor_id).where(
                InstructorMatchingProfile.woman.is_(pref.woman_instructor))))
        self.active = bool(self.windows) or self.vehicles is not None or self.coaches is not None

    def mismatches(self, vehicle, instructor, preferred_time):
        reasons = []
        if self.windows and not preferred_time:
            reasons.append("time window")
        if self.vehicles is not None and vehicle not in self.vehicles:
            reasons.append("transmission")
        if self.coaches is not None and instructor not in self.coaches:
            reasons.append(self.coach_label)
        return reasons
