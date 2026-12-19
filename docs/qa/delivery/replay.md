# Booking request replay evidence

The optional `Idempotency-Key` on booking creation and session joining is scoped to the authenticated actor. Matching requests replay the committed response; reusing a key with a different action, session, or payload returns 409. The replay claim and booking are committed together.

On the isolated PostgreSQL database `fg_replay_tera_test`, migrated to Alembic head, `tests/test_booking_replay.py` passed: **3 passed**. The PostgreSQL test holds the first booking transaction open, confirms a concurrent same-actor request with the same key waits, then verifies both return the same response and produce one booking and one replay row. While that transaction is open, a different actor using the same key completes an independent booking. The SQLite tests additionally cover changed payloads and actions, session joins, and rollback of an unfinished claim.

The concurrency test calls the endpoint function and uses a minimal booking creator in place of scheduling resource validation. It exercises the actual PostgreSQL replay claim, booking insert, and commit, but does not test the full scheduling or HTTP stack under concurrency.
