# Student timeline delivery evidence

## Implementation

- `GET /api/v1/dashboard/students/{student_id}/timeline` uses the existing dashboard router and self-or-staff authorization. The six-stage journey and existing summary/report contracts remain unchanged.
- Seven milestones use linked enquiry, category registration/trial, current identity and address documents plus enrolment signature, learner licence, completed practical bookings and course lesson requirement, driving test result, and issued driving licence. Rejected/expired proof and failed applications are blocked. Dates come from those records; missing evidence or timestamps remain unknown. Licence validity dates are labelled “Valid from”.
- The earliest future confirmed category booking or uncancelled outstanding licence test is the next appointment. Imported lifecycle snapshots can supply licence/practical progress and appointments, but cannot prove enquiry, trial or signature.
- Dashboard renders a connected horizontal desktop/vertical mobile timeline, links to the relevant workflow, and suggests focus from the latest instructor assessment, weak/declining skills and recorded theory average.
- `v3_timeline` descends from `v2_assurance`; it is a no-op because the timeline reads existing tables.

## Verification

- `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONPATH=. ../.venv/bin/python -m pytest -q tests/test_dashboard_timeline.py` from `backend`: **2 passed** on in-memory SQLite. Covers live document/signature evidence, direct enrolment, status transitions, undated milestones, next appointment ordering, imported snapshots and self-or-staff guard.
- `ruff check` on new backend timeline, test and migration: passed.
- `npm run build` from `frontend`: passed (Vite warns that React Router's `use client` directives are ignored in the bundle).
- `alembic heads`: `v3_timeline` is present. Other parallel v3 heads also exist on the shared branch and require the branch integrator's merge revision before a single `upgrade head` can be used.
- Existing dashboard/journey/instructor HTTP tests were attempted with SQLite overrides but did not complete: Starlette `TestClient` stalled entering its AnyIO blocking portal before the first request. The same issue affected the new HTTP fixture, so the focused authorization test calls the existing router function directly. HTTP integration and browser/responsive visual checks remain unverified here.

## Data limitations

- An unlinked enquiry is shown as unrecorded, not inferred from registration. Imported snapshots do not establish signature or trial evidence, so these stages remain incomplete. A missing early stage may remain current even when later evidence exists.
- Completed trial and practical dates use recorded booking start times; document completion is dated only when both verification reviews and signature have timestamps. The practical requirement is unknown without a linked course. No date is invented for imported milestones.
- The objective suggestions are descriptive and rule-based; they do not predict readiness or replace instructor judgement. Historical skill and theory data are only as complete as their source records.
- No external database or demo was accessed. No commit was created.
