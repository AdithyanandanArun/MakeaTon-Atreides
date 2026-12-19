# Phase 1 communications audit

Scope covers SPEC.md lines 39, 147, 209–210, 380–415, 491, 553 and 563. No application changes or external deliveries.

## Reproduction

From the repository root with the development environment installed, run

```sh
source .venv/bin/activate
cd backend
export DATABASE_URL=sqlite://
python -m pytest -q tests/test_audit_alerts.py tests/test_notifications.py -rx
python -m pytest -q tests/test_audit_alerts.py --runxfail --tb=short
```

The combined run produced **10 passes and 4 strict expected failures**. The second command exposed the same four failures with five passes in the new file. Both runs emitted a Starlette TestClient deprecation warning. Fixtures use in-memory SQLite, synthetic actors and direct model inserts. They exercise worker logic and HTTP handlers independently of PostgreSQL constraints and authentication.

## Reproduced gaps

| Impact | Variation and result | Code path |
| --- | --- | --- |
| Duplicate callbacks and staff work | Two identical student POSTs to `/api/v1/notifications/calls` with the same Idempotency-Key and timestamp both returned 201. One worker scan yielded recipients 3, 3, 4, 4. Each staff member should receive one alert for a retried request. | `notifications/calls.py::schedule_call` inserts a fresh call each time. `worker.process_calls` deduplicates by call ID. |
| Missing licence expiry escalation | An issued learner licence expiring in 14 days alerted student 1 alone. The responsible active technical staff member, operations ID 4, received nothing. | `licensing/service.py::stage_expiry_reminders` addresses only the student. |
| Missing simulator and theory reminders | Separate reserved simulator and theory sessions 24 hours ahead yielded zero lesson reminders for their learner. Both are booking types in SPEC lines 209–210. | `notifications/worker.py::reminders` reads regular Booking rows. SpecialSession uses a separate table. |

## Passing checks

- A scheduled callback produced no early alert, then exactly one alert per active manager and staff member at the deadline across repeated scans. A cancelled call and inactive staff account were excluded. Naive timestamps returned 422.
- In 91 simulated worker iterations, event processing and delivery ran 91 times, callbacks 16 times and reminders twice. A first-batch exception did not stop other tasks. Sleep requests were 10 seconds. Actual intervals also include processing time.
- At the Asia/Kolkata date boundary, the final half hour of tomorrow qualified and the following midnight did not. Cancelled and already-starting lessons were excluded. Unpaid and partially paid invoices qualified, paid and later invoices did not. A fresh session repeated the scan without duplicates.
- Rolling back event consumption removed both receipts and inbox entries. Replaying en-route and arrived events delivered only the current arrival to the learner and retained both receipts.
- A fake failing SMS adapter attempted at minutes 0, 1, 3, 7 and 15, then stopped. Repeated channel input produced one delivery row. The inbox survived without the vendor exception text.
- Existing notification tests cover recipient isolation, read state, event deduplication, rollback, disabled channels, consent withdrawal, callback privacy, repeated outcomes and lesson opt-out.

## Browser and code review

Mingle opened the local built frontend at `/calls` against a temporary SQLite API with a synthetic student identity. The page disclosed manual dialling and browser speech processing. Request callback showed Saved and a Scheduled card. Typing “course fees” offered Browse courses and prices and opened Courses. The destination reported an unavailable operations profile in this fixture, so price visibility remains unverified.

- SPEC §23 remains partial. In `frontend/src/app/Calls.jsx`, browser speech or typed keywords suggest links. The component handles recognition errors and aborts on unmount. There is no conversational lookup, confirmed voice booking or audio connection to a calling module. The queue supports manual calls, booking references and logged outcomes. No real microphone audio, public calls or external providers were used.
- SPEC §22 manual WhatsApp support is limited to a consent-gated generic callback link. The worker creates in-app messages without external channels. No event-specific prefilled booking, slot or pickup links were found in the communications flows. Automated providers and push are optional.
- Code inspection found a recipient gap when a normal reschedule changes instructor. In `scheduling/service.py::reschedule_booking`, previous values contain times only. The worker alerts the current instructor and student. Only the separate reallocation path includes the former instructor. This was not reproduced end to end.
- Enquiry follow-ups are available via the enquiries reminder query and dashboard. The callback worker scans explicit Call records. A lead follow-up timestamp alone does not schedule a Call in the reviewed paths.

PostgreSQL concurrent claims, process crashes during a provider send, wall-clock daemon operation, and production account provisioning remain untested.
