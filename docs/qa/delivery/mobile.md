# Mobile reliability and offline support

## Files and contract

- `frontend/src/api/client.js`: credentialed, no-store requests; 15-second default timeout; one retry for GET network failures, timeouts, and 502/503/504 responses, excluding authentication endpoints. Mutations are never retried. Caller cancellation is preserved. Errors exposed to the UI omit server details.
- `frontend/src/app/App.jsx`, `Connection.jsx`: app and route-level render boundaries, connection and update notices. Reconnect and back/forward restoration do not automatically reload or submit edits.
- `frontend/public/sw.js`: caches only the listed public offline page, manifest, icons, mark, and same-origin static build assets under `/assets/`; navigations remain network-first with the public offline page as fallback. API and health requests are not intercepted. The hosting integration must reserve `/assets/` for public immutable build output, never user content or API responses. Old FirstGear offline/static caches are removed on activation.
- `frontend/src/features/assessments/LessonAssessmentPage.jsx`: checklist, feedback, and handoff drafts use sessionStorage keys scoped to account, student, booking, and type. Entries expire after 24 hours and are pruned on assessment page access; successful saves and discard remove the relevant draft. Closing the tab normally clears session storage. Storage failure is reported. Reconnect does not send drafts automatically. A network/timeout failure blocks a repeated assessment or handoff submission until the user confirms they checked the latest record. Concurrent submissions are blocked in the form.
- `frontend/tests/session.mjs`: cache assertions permit only the public asset allowlist and build assets.

Existing assessment endpoints and server authorization remain authoritative: rubric and history GETs, `POST /api/v1/assessments/lessons`, `PATCH /api/v1/assessments/lessons/{id}/feedback`, and `POST /api/v1/assessments/lessons/{id}/handoffs`. No new endpoint, permission, schema, migration, or background synchronization is required. The server must continue enforcing instructor assignment and access to private handoffs.

## Verification

- `npm run build --prefix frontend` passed (Vite reported existing React Router `use client` bundling warnings).
- `node --check frontend/tests/session.mjs` passed.
- Isolated mocked client checks passed: GET retry after network failure, auth GET and POST do not retry, mutation timeout reports `timeout`. No database or external service was used.
- The Playwright session test was not run: it requires a separately provisioned disposable application stack and seeded accounts. No external database or demo environment was accessed.

## Manual checks on a disposable local stack

1. Sign in as an assigned instructor, open assessments, select a student and completed booking, and enter checklist ratings and feedback. Go offline, edit, reconnect, and verify no submission occurs until Save is pressed. Refresh the page while online and reselect the booking to restore the draft.
2. Edit feedback and a private handoff, disconnect, and confirm the draft remains after reconnect. Submit once online and verify the record and draft cleanup. Repeat with a simulated lost response: inspect server records before acknowledging the warning and retrying.
3. Switch accounts and bookings in the same tab and confirm drafts are not displayed across scopes. Test discard and disabled browser storage. Verify the server rejects unauthorized access independently.
4. Inspect Cache Storage after loading pages: only the public allowlist and build assets should be present. With the worker active, go offline and navigate to a protected deep link: the generic offline page should appear. Reconnect and use its retry control.

## Limitations

Session storage is readable by scripts running on the same origin and by someone with access to the tab; it is not encrypted and is not guaranteed to survive tab closure or browser storage eviction. Expiry cleanup happens when the assessment page is visited. Previously loaded bookings and rubrics are needed to edit a checklist while offline; an offline navigation shows the fallback page rather than the authenticated application. The confirmation after an uncertain response is a user-assisted duplicate safeguard, not server-side idempotency: concurrent tabs/devices and lost storage require server-side uniqueness/idempotency for an absolute guarantee. No automatic background submission occurs.
