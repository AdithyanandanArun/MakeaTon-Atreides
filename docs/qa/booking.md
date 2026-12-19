# Scheduling and fleet audit

Tested the unmodified V2 implementation on PostgreSQL 16 with a new database ending in `_test` and an isolated schema per scenario. Run from `backend` with the three test URL variables set to that database and the PostgreSQL opt-in enabled.

```sh
python -m pytest -q tests/test_scheduling*.py tests/test_special_scheduling.py tests/test_fleet.py
python -m pytest -q tests/test_audit_booking.py --tb=short
```

The baseline passed 27 tests. The audit added 15 cases. Ten passed and five failed before fixes. The section numbers refer to SPEC.md. Scope is backend execution plus selective frontend inspection.

## Observed before fixes

| Priority | Section 27 scenario | Evidence |
| --- | --- | --- |
| High | Actual attendance, workload and correct settlement | Both cases in `test_cannot_record_future_attendance` permit attendance and no-show three days before the trial. The shared status service also settles a practical no-show immediately. |
| High | Failed replacements and exhausted credits | `test_alternatives_reuse_trial_allowance` compares the generic availability search with the booking-aware alternative search. The former returns 409 at one trial used. SchedulingPage.findSlots uses the generic endpoint during moves even though a booking-aware endpoint exists. Its PATCH also omits edited pickup, drop-off, kind and category. |
| High | Route compatibility, pickup and drop-off | `test_route_must_fit_lesson` books a route estimated at 90 minutes in a 60-minute slot. The route service checks the category and stops only. |
| Medium | Waitlist cancellation and valid offers | `test_declining_offer_advances_queue` leaves the next eligible learner waiting after the first declines. The free slot has no remaining offer. |
| Medium | Waitlist after moves | `test_move_reopens_original_slot_for_waitlist` moves a lesson to the next hour. The original interval becomes free without an offer. |

## Positive and partial coverage

- Overlap, adjacency and rush hour are covered by the existing PostgreSQL tests, including 15 trial requests for eight vehicles. This does not measure prolonged peak load or automatic offer distribution.
- The new cancellation cases checked 10,799, 10,800 and 10,801 seconds before start, plus a school cancellation one second before start. Each operation was repeated, with one ledger settlement and correct available, reserved and used totals.
- Failed replacement preserved the original committed start, vehicle and confirmed status. Duplicate waitlist submissions returned one entry, an inactive vehicle blocked acceptance, reactivation allowed confirmation and repeated acceptance failed safely.
- A mandatory missing vehicle document blocked both search and booking. Existing fleet tests cover renewal, incidents, manual reassignment, corrections and traffic-fine investigation. Special-session tests cover payment, credit restoration and concurrent capacity. Full RTO reassignment after breakdown remains unverified.
- Sections 8–11 and 18 also call for instructor acceptance or alternatives, holidays, woman instructor preference, travel buffers, disputed attendance and simulator-outage handling. I found no complete implementation in the scheduling/instructor modules. Standard duration comes from global settings per lesson kind, without a purchased-course duration parameter. A 30-minute scooter course and a 45-minute car course therefore cannot both define practical booking durations through this path.
- Journey updates validate paired coordinates and state order. Physical GPS permission, loss of connectivity and location retention still need acceptance checks. No measured live ETA was verified.

- Batch reassignment successfully swapped two occupied vehicles. The journey test blocked an unrelated instructor, the learner, and updates after cancellation.

## Backend retest

All five original failures passed in the final 51-test run covering the audit, scheduling, simulator and theory sessions, fleet and PostgreSQL operations. The booking service now checks route duration during search, waitlist entry, offer generation and reservation. Moving a booking or declining an offer passes the freed interval to the next eligible learner. Batch moves use the same procedure after replacement resources have been flushed. Offers remain invitations, so acceptance rechecks actual availability.

Attendance and no-show start at the scheduled time. A pickup can start on the scheduled school-local day before the session ends. Coordinates remain in the booking journey record and are omitted from the general scheduling outbox. Future special sessions cannot be completed, and students cannot cancel started special sessions. The focused regressions also cover suspended learners and invalid instructor preferences.

The scope excludes automated invitation expiry, a production load benchmark and externally verified GPS behavior. The broader specification gaps recorded above need separate feature work or independent verification.

Final command on the isolated PostgreSQL database (51 passed, one Starlette test-client deprecation warning)

```sh
python -m pytest -q tests/test_audit_booking.py tests/test_scheduling*.py tests/test_special_scheduling.py tests/test_operations_postgres.py tests/test_fleet.py --tb=short
```
