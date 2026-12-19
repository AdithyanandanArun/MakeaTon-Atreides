# Coaching delivery evidence

- The timetable lesson record shows pickup and drop-off and links to the practical skills and readiness screen. Existing booking visibility scopes the record to the assigned instructor or authorized operations staff.
- Existing assessments record category-specific ratings, learner-facing feedback and next focus, allow the recording instructor to adjust feedback, and keep formal readiness decisions separate from mastery.
- Private handoff entries are stored separately and returned only by an assessor-only endpoint after the existing assignment check. An assigned replacement can read the student's handoffs; a different instructor cannot add notes to another instructor's assessment. Learner and guardian progress responses do not include handoffs.
- Parent practical progress uses the existing guardian link on every request and returns only category, counts, skill scores/trends, mastery and readiness status. Revocation takes effect on the next request.
- Migration `v3_coaching` follows `v2_assurance`; it adds the private handoff table. This shared branch has parallel v3 migration heads and needs the integration owner to merge them before a single-head upgrade.

## Verification

- `cd backend && ../.venv/bin/python -m pytest tests/test_coaching.py -q`: 2 passed using an in-memory SQLite database. Tests invoke endpoints and role dependency directly, checking replacement and unrelated instructor access, student/parent role denial, guardian scope and revocation.
- `cd frontend && npm run build`: passed (Vite reports ignored React Router module directives).
- Existing `tests/test_practical_assessments.py` could not complete: the installed Python 3.14/Starlette TestClient hangs entering its asynchronous portal. HTTP integration and mobile browser interaction remain unverified. No external database was used.

## Known gaps

- Existing assessment creation accepts nonnumeric legacy identifiers without checking a scheduling booking; production numeric IDs are checked. Legacy imports need a separate trusted workflow or removal of this compatibility path.
- Ratings cannot be revised after submission; the existing adjustment flow edits learner-facing feedback and next focus. There is no audit trail of rating corrections.
- Assignment scope follows the existing dashboard definition, including historical completed bookings. If former instructors must lose access immediately on reassignment, assignment policy needs tightening across the application.
- Handoff history is limited to the latest 100 entries without pagination. No automated browser or end-to-end HTTP test was possible in this environment.
