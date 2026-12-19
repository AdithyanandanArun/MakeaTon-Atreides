# Instructor matching delivery

## Helper contract

`app.modules.instructors.matching.rank_suggestions(db, student_id, category, start_at, end_at, vehicle_ids) -> list[dict]` is a synchronous, read-only advisory helper. Pass a SQLAlchemy session, numeric student ID, `two_wheeler` or `four_wheeler`, timezone-aware datetimes with `end_at > start_at`, and an iterable of vehicle IDs. The caller must authorize the student and validate that the student exists. The helper raises `ValueError` for an invalid or naive interval.

Each result contains `instructor_id`, `vehicle_id`, `transmission` (`manual`, `automatic`, or null), `mismatches`, and `requires_approval`. Results with fewer mismatches come first, then instructor ID and vehicle ID. Mismatches are `transmission`, `transmission_unknown`, `woman_instructor`, and `time_window`. Any mismatch requires approval; unknown transmission never counts as a preferred transmission match. No preferences means no mismatch. Only active instructors and active vehicles of the requested category are considered. Instructor recurring shifts, legacy working hours and leave dates, and overlapping availability blocks (including sick leave) are honored. Windows use weekday 0 = Monday and school time Asia/Kolkata, with the entire interval inside a window. Shifts can represent separate morning and evening periods.

Suggestions are advisory: this helper does not check existing bookings, vehicle maintenance, other scheduling constraints, or create a booking or approval. The integrating scheduler must check those and enforce approval for alternatives. Gender is self-reported operational metadata; missing records are treated as not matching a woman preference.

## API

All paths are under `/api/v1/instructors`. Staff may manage any student's preferences; students may access only their own numeric operations ID. Staff alone may update instructor and vehicle metadata.

- `GET` / `PUT /matching/preferences/{student_id}`: body for PUT is `{"transmission":"automatic", "woman_instructor":true, "windows":[{"weekday":0,"opens":"09:00","closes":"12:00"}]}`. Transmission may be `manual`, `automatic`, or null; an empty windows list means no time preference.
- `PUT /matching/instructors/{instructor_id}`: `{"woman":true}`.
- `PUT /matching/vehicles/{vehicle_id}`: `{"transmission":"automatic"}`. Metadata is keyed to existing fleet vehicle IDs.
- `POST /matching/suggestions`: `{"student_id":1,"category":"four_wheeler","start_at":"2026-01-05T04:00:00Z","end_at":"2026-01-05T04:30:00Z","vehicle_ids":[10,11]}`. The response is the helper's list. Student access follows the same rule as preferences.
- Existing `/{instructor_id}/shifts` and `/{instructor_id}/blocks` endpoints manage recurring shifts and absences; block reasons can record sick or leave.

The standalone `frontend/src/app/Matching.jsx` default export accepts `{ user, request }` in the same form as Operations and provides a suggestion search. It is intentionally not wired into navigation. Preferences and metadata can be managed via the API; the component does not yet provide editing controls.

## Evidence and gaps

- `cd backend && ../.venv/bin/python -m pytest -q tests/test_instructor_matching.py tests/test_scheduling_v2.py`: 9 passed, using in-memory SQLite. Covers ranked preferences, unknown transmission, block overlap, time window alternatives, validation, authorization, existing shifts and migration upgrade/downgrade.
- `cd frontend && npm run build`: passed. Because the new standalone component is not yet imported by Operations, it was separately compiled with `./node_modules/.bin/esbuild src/app/Matching.jsx --bundle --format=esm --external:react --outfile=/tmp/firstgear-matching-check.js`.
- Migration `v3_matching` branches from `v2_assurance`; the release owner must merge revision heads as appropriate. No external database or demo was accessed.
- Vehicle transmission must be populated through the matching endpoint; fleet itself does not currently expose transmission. No booking collision, vehicle availability, approval persistence, or automation integration is implemented here.
