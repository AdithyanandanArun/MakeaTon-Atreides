# Auto-booking and confirmation calls: delivery evidence

## Delivered
- `backend/app/modules/automation/` (`models`, `provider`, `service`, `router`), migration `v3_autobook` (down_revision `v2_assurance`), `frontend/src/app/Automation.jsx` (default export `({user, request})`), `backend/tests/test_automation.py`.
- Integration points left to the owner: include `app.modules.automation.router.router` in `app/api/router.py`; run `automation.service.tick(db, now)` from the worker; import `app.modules.automation.models` in `migrations/env.py`; set `AUTOMATION_WEBHOOK_SECRET`; add the page to `Operations.jsx`.

## Behaviour and where it is proven
| Requirement | Implementation | Test |
|---|---|---|
| Staff per-student deadline, opt-in | `PUT /automation/students/{id}` (staff); `PUT /automation/me` (student opt-in, separate call consent) | `test_confirm_after_expiry_rejected_and_student_scope` |
| Lock student vs self-booking | `_book_one` takes `FOR UPDATE` on the student row (same lock scheduling takes) and closes the setting if a future practical booking already exists | `test_self_booking_wins_and_deadline_lead_closes` |
| Current eligibility and preferences | licensing eligibility and the student's saved `preferred_windows` are read at tick time; mismatched slots are skipped | `test_preferences_are_current_and_respected` |
| Reserve once, sufficient lead | unique partial index on one provisional row per student; setting moves `armed -> booked`; slot must start after the 3h cutoff and the cancellation-notice lead | `test_reserves_once_with_credit_and_lead` |
| Provisional state, staff follow-up | `automation_bookings.status='provisional'`, `needs_followup`, `GET /automation/bookings?followup_only=true`, staff notified | same, plus Automation.jsx |
| Exact 3h expiry returns credit | `expires_at = lesson start - 3h`; tick at `expires_at - 1us` keeps, at `expires_at` cancels through `scheduling.cancel_booking` (credit released, not consumed) | `test_exact_three_hour_expiry_returns_credit` |
| Changes via scheduling API | confirm/cancel/reschedule call `scheduling.cancel_booking` / `reschedule_booking`; scheduling code is untouched | `test_human_outcome_and_reschedule_use_scheduling` |
| Provider adapter, no live calls | `provider.CallProvider` protocol; default `SandboxProvider` returns a local ref and touches no network; `set_provider()` swaps it | `test_call_retries_back_off_then_fall_back_to_human` |
| Retries and in-app fallback | 3 attempts, back-off 15/30/45 min, then in-app notification plus a staff `Call` row | same |
| Opt-out | withdrawing call consent cancels pending calls; in-app prompt only, no staff call | `test_opt_out_stops_calls_and_uses_in_app_only` |
| Authenticated idempotent outcomes | `POST /automation/calls/{id}/outcome` needs `x-automation-signature: sha256=HMAC(body)`; `event_id` is a primary key; replay returns the stored result, a changed body gets 409; no secret gives 503 | `test_outcomes_are_authenticated_and_idempotent`, `test_unconfigured_secret_rejects` |
| Outcomes confirm / reschedule / human | `service.record_outcome` | `test_human_outcome_and_reschedule_use_scheduling` |

## Run
`cd backend && DATABASE_URL=sqlite:// TEST_DATABASE_URL= SCHEDULING_TEST_DATABASE_URL= ../.venv/bin/python -m pytest tests/test_automation.py tests/test_scheduling.py tests/test_notifications.py -q`
Result: all passed on SQLite (see final run in the session). No PostgreSQL database, `.env` or browser was used.

## Not verified
- PostgreSQL row locking and the partial unique index under real concurrency (SQLite ignores `FOR UPDATE`).
- Alembic upgrade of `v3_autobook` was only import-checked, and it shares the `v2_assurance` parent with other v3 revisions (multiple heads until joined).
- `Automation.jsx` was only syntax-compiled with esbuild, not rendered.
- The default scheduler booking carries no "provisional" status: the provisional state lives in `automation_bookings`, because scheduling's status check constraint has no such value.
