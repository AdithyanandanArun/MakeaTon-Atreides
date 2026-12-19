### Confirmed Workflow Gaps

#### 1. Enquiry-to-Registration Profile Reuse
1. **Admissions UI cannot link an enquiry to an existing learner** (`frontend/src/app/Family.jsx:391-415`, `backend/app/modules/students/admission.py:42-44`)
   Clicking a learner clears `enquiry_id` and clicking an enquiry clears `student_id`. Staff cannot reuse an existing profile when converting a trial or returning-learner enquiry, triggering 409 on `POST /students/admissions` or forcing a duplicate profile via `allow_duplicate_phone`.
   *Test:* Frontend/API test selecting an existing learner and an open/trial enquiry together, asserting `POST /students/admissions` sends both `student_id` and `enquiry_id` without creating a second `Student`.

2. **Enquiries page conversion fails on shared phones and drops email** (`frontend/src/features/enquiries/EnquiriesPage.jsx:132-146`, `backend/app/modules/enquiries/service.py:157`, `backend/app/modules/students/service.py:194-199`)
   `convertLead()` posts only `{ kind }` with no disambiguation UI for `student_id`/`create_new` when shared-phone profiles return 409. New profiles created via `convert()` also omit `enquiry.email`.
   *Test:* Backend test converting an enquiry with email and verifying `OperationsAccount.email` is copied; UI test handling 409 shared-phone conversion by letting staff pick `student_id` or `create_new`.

#### 2. Document Checklist & Replacement
3. **Replaced versions vanish and checklist hides non-core rejections** (`backend/app/modules/documents/service.py:20-32`, `backend/app/modules/documents/router.py:21-31`, `frontend/src/features/documents/StudentDocumentsPage.jsx:75-77`)
   `current_documents()` returns only `position == 1` per kind, hiding prior versions/rejection reasons after replacement. `missing` only checks `identity`/`address`, so the UI shows `"All required documents verified"` even when `photo` or licence proofs are rejected or expired.
   *Test:* Upload, reject, and re-upload a `photo` or `learner_licence`; assert checklist flags non-verified/expired statuses and exposes prior version history.

4. **Revoking/shortening a licence document strands the issued application** (`backend/app/modules/documents/service.py:78-103`, `backend/app/modules/licensing/service.py:283-308`)
   Re-reviewing a verified licence document as `rejected` or with an earlier `expires_on` invalidates `valid_licence()`, but `current_application()` only expires rows when `IssuedLicence.valid_until < today`, blocking a replacement application until `valid_until` passes.
   *Test:* Issue a learner licence, reject its document, then verify eligibility fails and a replacement application can be prepared/recorded.

#### 3. Mobile Signing & Existing Licence Verification
5. **Double `/api/v1` prefix breaks existing-licence recording and cancellation** (`frontend/src/features/licensing/RtoApplicationsPage.jsx:12,57,82`, `frontend/src/app/Desk.jsx:4,143`)
   `RtoApplicationsPage` passes `path = '/api/v1/students/:id/licensing'` into `<Action>`, which prepends `/api/v1` again, sending `POST /api/v1/api/v1/.../existing` and `PUT /api/v1/api/v1/.../cancel` (404).
   *Test:* Frontend integration test asserting both forms hit `/api/v1/students/:id/licensing/existing` and `/api/v1/students/:id/licensing/:appId/cancel` (200).

6. **`record_existing` accepts superseded documents** (`backend/app/modules/licensing/service.py:331-334`)
   Unlike `issue()` (`service.py:251-254`), `record_existing()` fetches `Document` by ID without checking `verified_documents()`, permitting an older replaced upload.
   *Test:* Upload and verify licence doc v1, replace with pending v2, and assert `POST /licensing/existing` with v1 returns 409.

7. **Signing accepts superseded form versions and skips audit logging** (`backend/app/modules/students/signatures.py:102-115`)
   `sign()` checks `form_version not in FORMS` instead of `!= CURRENT_VERSION`, and never calls `record_change()`.
   *Test:* Add a second version to `FORMS`, assert signing the old version returns 422, and assert a valid signature writes an audit event.

#### 4. 30-Day & 6-Month Rules
8. **30-day eligibility date hidden in UI; driving paperwork preview ignores 6-month licence validity** (`backend/app/modules/licensing/service.py:410-411`, `backend/app/modules/licensing/router.py:75-89`, `frontend/src/features/licensing/LicenceApplicationsPage.jsx:31-49`, `frontend/src/features/licensing/RtoApplicationsPage.jsx:63-67`)
   `test_eligible_from` is never rendered in either licensing page. `GET /paperwork?kind=driving` ignores `category` and `IssuedLicence` validity, reporting no missing proofs even without an active 6-month learner licence for that category.
   *Test:* Assert `test_eligible_from` renders on learner licence cards, and `GET /paperwork?kind=driving&category=...` flags missing/expired category learner licences.
