# Study and RTO audit, Phase 1

SPEC.md §§12–15, 22 and 27. Application code unchanged. All 15 existing SQLite cases passed. Seven new probes in `backend/tests/test_audit_study.py` yielded three passes and four failures. The existing PostgreSQL registration-to-licence test also passed against a fresh local database migrated to head. These are pre-fix results.

## Reproduced gaps

| Priority | Test | Evidence and impact |
| --- | --- | --- |
| High | `test_learner_issue_cannot_backdate_the_wait_period` | A learner passed one hour ago. The office could issue a learner licence valid from 30 days ago and the driving-test date check accepted today. `licensing/service.py` checks current validity and maximum duration without comparing the start date to the pass. This bypasses the waiting period check. Other booking requirements still apply. The existing PostgreSQL workflow also uses a licence start 30 days before a same-day pass. |
| High | `test_interrupted_mock_review_matches_saved_history` | Three correct answers out of four passed at exactly 75%. The submit response had an empty topic breakdown and a different question review from the saved attempt. Reloading showed 50% for priority rules and 100% for signs. In `learning/exam_service.py`, submission loads the existing answer collection before inserting grades, then reads the same attempt again in the same session. |
| Medium | `test_course_assignment_notifies_enrolled_learner` | An active course enrollee saw the assigned traffic rule, but no resource assignment notification existed. `learning/service.py:create_assignment` sends only when a direct student ID is present. |
| Medium | `test_expiry_reaches_responsible_staff` | At 14 days before expiry, the reminder recipient set contained only student 1. Responsible office account 2 was omitted. `licensing/service.py:stage_expiry_reminders` targets only the learner. |

## Verified coverage

- A completed numeric two-wheeler booking allowed the original instructor to assess. A replacement assigned to the learner could read feedback but could neither assess that same booking nor edit the original feedback. An unassigned instructor received 403.
- A topic filter on a full mock and duplicate answers returned 422. A different student received 403. The interrupted paper remained unchanged. Regrading returned 409. Existing tests cover shuffled snapshots after edits, timeouts, retries, PDF access, assignment deduplication, quiz completion and separate mastery and readiness.
- A failed learner test retained its reason after a later pass. Same-time retesting was rejected. Passing left issuance pending and practical eligibility blocked. Running the reminder worker 12 hours before an appointment reached both the student and office.
- Existing tests exercise category restrictions, driving licences for refreshers, day 29 versus day 30, leap-day validity, cancellation and rebooking. PostgreSQL verified document handling, a failed driving test, rebooking, passing, issuance and retained vehicle and attempt history.

## Partial coverage and limits

- Mingle browser checks used local Vite and FastAPI with a temporary SQLite student identity override. Learning and exams showed empty lists and zero progress. Skills showed six unrated car skills and separate readiness. The licence page showed a missing profile because the fixture had no account linkage. Populated mobile workflows, parent access and office interaction counts remain unverified.
- Code inspection found a submission reference but no separate acknowledgement field in the licensing submission schema. The student application summary omits the returned responsible staff ID. Driving-test result notifications suggest practice or further categories. The passing integration test rebooks without an intervening lesson, so it does not verify arranged practice, a tailored course offer or a completed review workflow.
- Preferred training vehicle selection and breakdown recovery during an RTO reservation, fee reconciliation, offline use and real external portal handoff were not exercised. SQLite warned that PostgreSQL DISTINCT ON is ignored in document lookup. The backdating probe used only one proof.

## Reproduction

From `backend` with the project virtual environment active, run the SQLite tests below. Four failures are intentional audit findings.

```sh
DATABASE_URL=sqlite:// python -m pytest -q --tb=short tests/test_{learning_centre,learning_exams,practical_assessments,v2_licensing,audit_study}.py
```

For the integration check, set `DATABASE_URL` to the disposable local `fg_study_test` database on 127.0.0.1 port 55438, then run the following commands.

```sh
python -m alembic upgrade head
FIRSTGEAR_TEST_POSTGRES=1 python -m pytest -q tests/test_student_workflow.py::test_registration_to_driving_licence
```
