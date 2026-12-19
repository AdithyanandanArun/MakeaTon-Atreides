# Study and RTO fixes

The SQLite baseline reproduced four failures and three passes in `test_audit_study.py`. The follow-up run passed all 23 selected tests, including the separate staff expiry probe from the alerts audit.

- Mock submission now attaches graded answers to the attempt before committing. The initial review and topic breakdown match the saved history.
- Course assignments notify active learning and course enrollees and approved registrants. The test covers overlapping membership and a dropped enrollee.
- New licence issuance requires a passed attempt and rejects validity starting before its test date in Asia/Kolkata. Same-day issuance remains valid. Existing verified licences retain their historical dates. The PostgreSQL workflow fixture now places the learner test before issuance and allows the full waiting period.
- Expiry reminders retain the student deduplication key and use a separate key for the active responsible staff account. The return count includes both new notifications. Repeating the scan adds none.
- The reminder worker already delivers upcoming RTO appointments to active office staff, including the responsible staff member in the fixture. Two worker runs produced one upcoming reminder per recipient. Licensing adds no second staff reminder. The worker still targets the office group.

## Verification

Run from `backend` with Bash.

```sh
DATABASE_URL=sqlite:// ../.venv/bin/python -m pytest -q --tb=short tests/test_{learning_centre,learning_exams,practical_assessments,v2_licensing,audit_study}.py tests/test_audit_alerts.py::test_learner_expiry_reaches_responsible_staff
```

No browser or external database checks ran in this phase. SQLite ignores PostgreSQL DISTINCT ON in document lookup, so the single-proof issuance check does not verify document version selection. The test client also emitted an HTTPX deprecation warning.
