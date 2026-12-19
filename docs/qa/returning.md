# Returning learners and extra practice

The first run of `tests/test_audit_returning.py` passed case 4. Case 18 reproduced a test error twice. The API correctly returned HTTP 409 when the learner had no credits, but the assertion read `detail` and raised `KeyError`. The integrated API puts the message in `error.message`. No production defect was confirmed.

After correcting the assertion, both cases passed in 7.54 seconds on isolated PostgreSQL at revision `v2_assurance`. The run emitted one Starlette TestClient deprecation warning. From `backend`, set `DATABASE_URL` to a migrated disposable database and run the following command.

```sh
FIRSTGEAR_TEST_POSTGRES=1 python -m pytest -q tests/test_audit_returning.py
```

- **[Case 4](../../SPEC.md#L508)**. The first purchase was blocked until the learner met the licence prerequisite. The learner then purchased two different courses under the same approved registration. Identity, address and learner licence document IDs and verified statuses stayed unchanged. Both enrolments retained their original terms. The second invoice added two credits only after payment.
- **[Case 18](../../SPEC.md#L525)**. The learner booked the last credit. The instructor recorded attendance, completion and scores of 1/5 across the rubric. At 20% mastery, booking failed both before buying extra practice and while its invoice was unpaid. Paying 400 for two additional lessons at 200 each allowed a new booking. One credit remained available, one was reserved and one was used. Readiness and mastery stayed unchanged.

These are authenticated HTTP integration tests. Only the scheduling clock was advanced for attendance and completion. Staff recorded cash payments. No shared browser or external service was used.
