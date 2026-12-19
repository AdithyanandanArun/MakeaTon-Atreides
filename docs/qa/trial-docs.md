# Trial conversion and verified documents

## Baseline logged before test changes

The QA register marked Case 3 Partial: `test_audit_family.py` checked reuse of
the learner profile and enquiry conversion, but did not check whether existing
verified identity/address documents remained attached to that learner after
trial conversion. No document-retention result had been verified at this point.

## Evidence

Verified with `backend/tests/test_audit_trial_docs.py` on the isolated SQLite
fixture (`cd backend && ../.venv/bin/python -m pytest tests/test_audit_trial_docs.py -q`;
1 passed). The test starts with verified identity and address documents and a
completed trial booking, converts the trial registration, then confirms the
registration points to that booking while the same two verified document IDs
and file bytes remain attached to the learner. The document row count stays at
two, so conversion does not require re-upload or create duplicate entries.

Profile reuse, duplicate walk-in prevention and independent enquiry conversion
are covered by `test_audit_family.py`; this focused test adds the missing
document-retention assertion from the baseline.

The first combined run collected a work-in-progress fixture that tried to create the bookings table twice. The saved regression now inserts a real Booking through the existing metadata.
