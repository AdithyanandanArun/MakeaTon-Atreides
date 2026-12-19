# payplus — staff time, approval and payouts (evidence)

Branch `test`, SQLite only (no PostgreSQL binary on this host; no external DB, `.env` or browser touched).

## Delivered
- **Punch clock** (`/reports/payroll/staff/punch-in|punch-out|entries`): `staff`/`manager` only; instructors get 403. One open punch per person, enforced by a partial unique index (race-safe). Punch-out after 16 h is refused, so it needs a correction.
- **Flags** computed on read: `missed_punch_out` (open > 16 h), `overlap` (with the person's own other non-rejected entries). Either flag blocks approval.
- **Corrections** (`.../entries/{id}/correction`): own entry or manager; keeps original in/out, requires a reason, voids earlier approval, impossible once paid.
- **Approval** (`approve`/`reject`): manager only, never one's own time, pending entries only. Rejection needs a note.
- **Rate history**: `/rates` inserts a period, closing the previous one and keeping later ones; duplicates start → 409.
- **Payouts** (`/payouts`): approved + unpaid entries starting in the period, priced at the rate in force at punch-in, frozen on the entry. Duplicate-safe: idempotency key (replay returns the same payout; reuse with other data → 409), row locks, `payout_id` filter; a second run finds nothing to pay.
- **Instructor pay**: teaching hours need approval (manager-recorded hours are auto-approved; `POST /reports/payroll/teaching/{id}/approve` for others). Bookings with the same instructor and slot are one shared session: only the first record is `payable` (partial unique index on `session_key`). Payroll runs and accrual use approved + payable records only.
- **Reports**: summary gains `breakdowns` = by_service, by_method, by_learner (cash, net of refunds), tax and fees (invoice lines by issue date), payroll (instructor vs staff); `payroll_due/paid` include staff pay. CSV export includes them.
- **Frontend**: `ReportsPage` breakdown cards plus manager `PayrollPanel` (approvals, rate periods, payout); standalone `src/features/reports/PunchPanel.jsx` (default export, optional `request` prop).
- **Migration** `v3_payplus` (down_revision `v2_assurance`), registered through the existing reports router in `app/api/router.py`.

## Mounting PunchPanel on the account page
`import PunchPanel from "../reports/PunchPanel"; … {["staff","manager"].includes(user.role) && <PunchPanel request={request} />}`

## Verification
- `../.venv/bin/python -m pytest tests/test_payplus.py tests/test_reports.py tests/test_finance_v2.py tests/test_audit_money.py tests/test_report_periods.py` — all pass; full backend suite: 171 passed, 67 skipped (PostgreSQL-only) at last full run.
- `npx vite build` in `frontend/` succeeds.
- `test_payplus.py` covers: punch flow/instructor exclusion, missed + overlap blocking and correction, back-dated rate period, replayed/conflicting payout keys, post-payout correction block, unapproved instructor hours excluded, shared session paid once.

## Not verified
- Migration not executed (no PostgreSQL available); written by hand, check with `alembic upgrade head` on `fg_payplus_test`.
- No browser run of the UI; panels only compile.
- Shift straddling a rate change is paid at the start rate (`shortcut:` note in `staffpay.py`).
- `special` simulator/theory sessions have no instructor, so "shared session" is defined as same instructor + same slot.
