# Notification worker delivery checks

An exhausted expired lease is marked failed and the worker continues to the next due job in the same pass. Automation jobs delegate to the automation service, including its consent checks, configured call provider and pending-only call selection.

SQLite verification: `PYTHONPATH=. ../.venv/bin/pytest -q tests/test_notification_jobs.py tests/test_automation.py` from `backend` passed (24 tests). The worker tests cover an exhausted lease followed by a due job, a consented call placed only once, and a call declined by consent. A fake provider was used; no outbound call was made. PostgreSQL worker concurrency and live provider delivery were not tested by this run.
