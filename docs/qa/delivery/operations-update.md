# FirstGear local operations release

This updates the earlier delivery notes. Use the complete test branch together. Database revisions for the five feature areas converge at v4_operations, followed by v4_transfer and v4_teaching_start. Apply Alembic through head before starting the API and worker. A code revert should preserve applied migration files and stored records. Restore a tested database backup if a destructive downgrade is unavoidable.

## Functional checks

Paths below use the /api/v1 prefix. The commit list since ff7cfe6 provides the changed file inventory with git log --name-status ff7cfe6..HEAD.

| Area | Implementation and access | Try this | Automated coverage |
|---|---|---|---|
| Scheduling | scheduling/service.py and Matching.jsx reuse booking validation, physical reservations and the credit ledger. Automatic requests with both resources unspecified can share turns. Explicit assignments keep their requested start. | Request the same morning with 15 eligible learners. Inspect different turns and credit entries. Try a transmission mismatch and a stale waitlist offer. | test_peak_postgres, test_peakops, test_monday_peak, test_school_pilot, test_scheduling |
| Recovery | recovery/router.py and Recovery.jsx add proposals and per-seat decisions. Staff use /recovery/cases/{case}/bookings/{booking}/transfer-options and transfer-proposals. Students see /recovery/student/proposals and post a consent decision for their own seat. | Report a breakdown. Propose a compatible transfer. Sign in as the affected student, accept in Lesson changes, then refresh responses and apply as staff. A changed destination needs a fresh proposal. | test_disrupt, test_recovery, test_transfer |
| Time and pay | reports/staffpay.py, attendance.py, Finance.jsx and PunchPanel.jsx add expected shifts and breaks under /reports/payroll/staff/entries/{id}. Personal clocks use the signed-in operations ID. | Punch in and out from Account. Add a break inside the shift. Review flags and approve as manager. Paid time is locked. | test_clockops, test_payplus |
| Reports | reports/service.py and api.py feed ReportsPage.jsx, /reports/summary and PDF and CSV exports. Existing receipt allocations separate school collections, taxes and government fees. | As owner, compare net income with receipts less refunds, tax, government fees, incurred expenses and paid wages. Reimbursements are shown separately and do not deduct the same expense again. Inspect allocation warnings. | test_ledgerops, test_finance_v2, test_report_periods, test_reports |
| Billing | billing/gateway.py, Checkout.jsx and operationId.js reuse scoped invoice balances. /billing/checkout/mode defaults to manual. | A student selects an outstanding invoice. Record payment at the desk. Leave CHECKOUT_PROVIDER unset for manual mode. Only use sandbox in development, with simulated money. | test_checkout, test_payment_races |
| Fleet | fleet/plus.py, Garage.jsx and FleetPlus.jsx add configurable category weights and downtime targets at /fleet/score-targets. | As manager, compare scores before and after reweighting. Downtime starts at zero weight to preserve historical defaults. | test_fleetops, test_fleetplus |
| Coaching | assessments/service.py, LessonAssessmentPage.jsx and Family.jsx expose coaching-progress and scoped guardian timelines. Saved assessments retain the suggestion and override reason. | Change an objective and give a reason. Save offline and reconnect with the same account and form open. Editing cancels the queued send. Ambiguous writes need manual verification. | test_coachops, test_coaching, reconnect.mjs |
| Licensing | licensing/service.py and LicenceApplicationsPage.jsx add post-result guidance and private /students/{id}/licensing/{application}/review. | Check extra practice after failure and a relevant course and review prompt after passing. | test_learnerops |
| Monitoring | core/http_policy.py, core/errors.py, api/router.py, App.jsx and api/client.js add safe error references, slow request logs and authenticated /monitoring/frontend-crash. | Use an isolated failing endpoint to compare its request reference with server logs. | test_watchops, test_http_policy |

## Limits

Calling and Google Maps are left for the separate integration pass. No live gateway or external provider was exercised. Digital consent needs an active learner account. Transfers are limited to compatible future scheduled lessons. Offline drafts are tab-scoped. Closing a tab does not guarantee delivery. The local browser runs use synthetic accounts and Playwright Chromium. They do not certify physical phones, live school traffic, or production rollout.

## Verification on 20 December 2026

- Ran the PostgreSQL-enabled suite against a disposable database with school pilot enabled. All 349 tests passed with four deprecation warnings. The pilot checks 120 attempts across 12 cars, six scooters and ten instructors. The automatic morning race separately tests 15 learners with five available pairs after a sick instructor and maintenance exclusion. It stubs licence eligibility to isolate resource contention.
- Alembic upgrade and schema check passed. On a migrated disposable copy, row counts and hashes matched for 14 learners, 3 bookings, 7 invoices, 9 credit movements and 18 vehicles.
- The React production build passed. This JavaScript application has no standalone TypeScript project check. Browser tests passed for 120 role and page combinations, the delivery flows, four offline-save scenarios, and 130 layout checks at 320 and 390 pixels. Use FIRSTGEAR_DEMO_PASSWORD with the browser scripts in frontend/tests against a local synthetic database. The admission suite creates demo records.
- Mingle showed the authenticated time clock, fleet desk, payroll, reports, matching profiles and recovery queue on port 8195. Docker Compose reported healthy API, worker and database services. The database health endpoint returned connected.
- Ruff reported 104 findings across changed Python files, including existing code, import ordering and pytest fixture naming. Undefined-name checks passed. No lint rules were disabled.
