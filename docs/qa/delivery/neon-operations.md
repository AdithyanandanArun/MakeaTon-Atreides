**Test Evidence & Coverage Gaps**
- Ran `pytest` on `test_automation.py`, `test_payplus.py`, `test_seats_cancellation_policy.py`, `test_scheduling_v2.py`: **1 failed, 32 passed**.
- **Live failure**: `test_automation.py:92` (`test_reserves_once_with_credit_and_lead`) fails because `backend/app/modules/automation/service.py:100` changed lead time to `minimum_notice_minutes` (60m) instead of `cancellation_notice_hours` (24h).
- **Missing coverage**: all suites run single-threaded on SQLite; `test_seats_cancellation_policy.py` mocks `scheduling.service` with `SimpleNamespace`. No tests cover `HTTPSProvider`, Postgres lock-order/concurrency races, `tick()` mid-pass errors, non-UTC offsets in `staffpay`, or shared-seat credit/reallocation edge cases.

**Confirmed Issues**

1. **Automation Savepoint & Batch Transaction Errors**
   - `backend/app/modules/automation/service.py:139-149` wraps `scheduling.create_booking` in `begin_nested()`, but `backend/app/modules/scheduling/service.py:459-467` calls `db.rollback()` on `IntegrityError`/exceptions—rolling back the outer transaction, dropping `FOR UPDATE` locks before `followup()` writes.
   - `backend/app/modules/automation/service.py:311-329` (`tick`) has no `try/except` around `_expire`/`_place`; one failing record aborts the remaining batch.
   - *Regression tests*: Force `IntegrityError`/`HTTPException` inside `create_booking` during `_book_one` and verify outer transaction/locks stay intact; inject failure on first `_expire` item and verify subsequent items still expire.

2. **Provider Retry, Lock-Hold & Deadlock Risks**
   - `backend/app/modules/automation/provider.py:76` sends static `Idempotency-Key: firstgear-auto-call-{call_id}`, ignoring `request.key` (`auto-{id}-{attempts}` at `automation/service.py:296`), breaking retries after provider errors.
   - `backend/app/modules/automation/service.py:319-328` re-selects `status="placed"` (re-dialing answered/in-flight calls after 15m) and performs synchronous 5s HTTP I/O while holding `FOR UPDATE` locks.
   - AB-BA Postgres deadlock: `tick()` locks `AutoBooking`→`AutoCall` (`automation/service.py:322-323`), while `call_outcome` locks `AutoCall`→`AutoBooking` (`automation/router.py:165`, `automation/service.py:239`).
   - *Regression tests*: Assert distinct retry idempotency keys in `HTTPSProvider`; verify `placed` calls are not re-dialed; Postgres concurrency test running `tick()` against `call_outcome`.

3. **Scheduling, Credit & Timezone Bugs**
   - `backend/app/modules/automation/service.py:100` books slots 3–24h ahead that students cannot reschedule (`scheduling/service.py:670-672`).
   - `backend/app/modules/automation/service.py:185-190` allows student cancellation of expired-but-unreaped provisional bookings without checking `expires_at`, hitting `late_cancellation=True` (`scheduling/service.py:648-650`, also hardcoded to 3h instead of `late_cancellation_minutes`) and burning credit.
   - `automation/service.py:114` uses UTC `now.date()` for eligibility; `automation/service.py:276` and `scheduling/service.py:288` hardcode `Asia/Kolkata` instead of `SchedulingSettings.timezone_name`.
   - `scheduling/service.py:1383` (`reallocate_bookings`) flushes restored statuses without catching `IntegrityError` (500 instead of 409); `join_session` (`scheduling/service.py:498-504`) skips vehicle/instructor re-eligibility checks.
   - *Regression tests*: Student cancels provisional booking past `expires_at` before `tick()` and asserts credit refund; non-IST `timezone_name` and custom `late_cancellation_minutes` tests; `join_session` against a disabled vehicle.

4. **Staff Payroll Races, Timezones & Accounting Leak**
   - `backend/app/modules/reports/staffpay.py:265-275` (`add_rate`) lacks `FOR UPDATE` and `IntegrityError` handling (500 or corrupted `effective_to` under concurrency).
   - `staffpay.py:222` (`_decide`) locks only one entry, allowing concurrent approve + correction to create overlapping approved/paid entries.
   - `staffpay.py:305-311` (`pay_out`) returns 409 instead of idempotent replay if a concurrent duplicate with the same `idempotency_key` waits on `FOR UPDATE` and then sees 0 unpaid rows.
   - `staffpay.py:184-202,343-350` omit `_utc()` normalization in `entries`, `correct`, and `staff_accrual`; `staff_accrual` (`:343-349`) lacks a `STAFF_ROLES` filter, counting approved instructor punches as `missing_rate_count`.
   - *Regression tests*: Concurrent `add_rate` and same-key `pay_out` Postgres tests; non-UTC offset tests for `correct`/`entries`/`staff_accrual`; approved instructor punch excluded from `staff_accrual`.
