# Auth plus: manager-issued temporary passwords

Implemented. `POST /api/v1/auth/students/{student_id}/temporary-password` (manager/administrator, router `app/modules/identity/temporary.py`, registered in `app/api/router.py`).

- Binds to an existing `students` profile with no login; creates the student `Account` using the profile's email (or the supplied one when the profile has none). 409 if the profile already has a login or the email is taken.
- Server-generated password, valid 24 h (`accounts.temporary_expires_at`), returned once with `no-store`. Only the hash is stored; the audit event (`account.temporary_password_issued`) records ids only. Tests assert it is absent from logs, audit rows and the hash.
- `accounts.must_change_password` gates `current_user` (`api/dependencies.py`): every normal endpoint returns 403 until changed. Exceptions: `GET /auth/me` and `PUT /auth/password` (`pending_password_user`); logout needs only the cookie.
- Expiry: login fails after expiry, session lifetime is capped at the expiry, and existing sessions get 401 once expired (including password change).
- Changing the password clears the flag, rejects reuse of the temporary password, and revokes all of the account's sessions (existing `revoke_account_sessions`).
- Invitations unchanged; issuing a temporary password retires open activation links for that profile. The activation flow is covered by a regression test.
- Migration `v3_authplus` (down_revision `v2_assurance`) adds both columns. Note: alembic currently reports several other `v3_*` heads from other owners; they need a join migration.
- Frontend: `/change-password` page (`ChangeTemporaryPasswordPage.jsx`), sign-in and `AuthContext` redirect when `must_change_password` is true. No staff UI (Desk.jsx untouched) and no AccountPage change.

## Evidence
`DATABASE_URL=sqlite:// TEST_DATABASE_URL=sqlite:// SCHEDULING_TEST_DATABASE_URL=sqlite:// ../.venv/bin/python -m pytest tests/test_auth_temporary_password.py -q` → 6 passed (private in-memory SQLite; no PostgreSQL on port 55438 was started or needed). `npx vite build` succeeds.

Not verified: the migration against PostgreSQL, the browser flow, and the existing PG-gated `test_identity.py`. An unrelated `tests/test_audit_booking.py` error appeared when running the whole suite on SQLite.
