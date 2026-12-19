# Admissions and family audit

Phase 1 used an isolated, migrated PostgreSQL database and HTTP TestClients. Run from backend with FIRSTGEAR_TEST_POSTGRES=1 and DATABASE_URL pointing to a migrated disposable PostgreSQL database.

```sh
python -m pytest -q tests/test_audit_family.py
```

Initial result was 6 passed and 5 failed in 9.14 seconds. No production changes were made in this phase.

## Reproduced failures

| ID | SPEC | Observation | Regression |
| --- | --- | --- | --- |
| F1 | §5 and §27 trial conversion | A trial lead completed a matching booking and registration conversion, then staff approved the course. The registration became approved while the original enquiry still said trial. The funnel counts converted_kind, so this enrolment was missing. | test_same_category_trial_approval_counts_against_original_lead |
| F2 | §6 signed declaration | A signature containing the eight PNG header bytes alone returned 201. There is no image to display or retain as evidence. Existing signature tests also rely on a fake PNG fixture. | test_signature_rejects_interrupted_png_upload |
| F3 | §6 photos | Uploading a truncated PDF as a photo returned 201. Photo intake needs a readable image and a matching supported format. | test_photo_requirement_rejects_pdf |
| F4 | §5 source tracking | WhatsApp and parent source values each returned 422. The UI and database only offer generic alternatives such as other plus free text. Reporting cannot group either explicitly. | test_enquiry_source_retained_for_reporting |

## Passing variations

- §27 walk-in and duplicate handling. Concurrent manager and technical staff admissions using different formatting for the same phone returned one success and one conflict, with one learner in lookup.
- §27 two categories. A two-wheeler course submitted for the four-wheeler leg rolled back the profile and preserved the open lead.
- §4 suspension. An existing session stayed revoked after reactivation and a new login succeeded.
- §5 lead capture. Phone, website and walk-in retained their source.

## Coverage limits and design gaps

The existing tests in test_family_admissions.py cover invitation expiry and reuse, cross-family denials, link revocation and signature recording. These new variants do not certify full browser usability. In §4 the identity router supports authenticated password change and staff activation, but has no forgotten-password recovery or manager-configurable per-staff permission grants. The authorized parent can sign in the current implementation despite the specification's read-only parent role. Confirm the intended signature exception before removing this ability. In §6 admission approval creates a learning course link and registration. A separate course purchase and invoice are still required for paid V2 credits. A single combined admission and initial payment workflow was not verified.

## Phase 2 corrections

- F1 now links new admissions to the exact enquiry ID on the registration. Staff approval after a completed trial updates only that enquiry and preserves the trial date. The regression covers a second, independent four-wheeler trial lead for the same person. Historical registrations have no reliable lead key, so the migration leaves their attribution unchanged.
- F2 now decodes PNG structure and pixels, rejects blank, truncated and animated images, and limits signature dimensions to two megapixels alongside the existing 256 KiB limit. The previous synthetic byte prefixes in successful tests were replaced with decodable images.
- F3 now checks actual JPEG or PNG pixels before persisting a photo. The photo limit is 24 megapixels and the upload limit remains 8 MiB. The regression verifies originals can be downloaded byte-for-byte.
- F4 now preserves WhatsApp and parent source values in request validation, responses, filters and PostgreSQL. Downgrading maps both values to other with the original channel in source detail, limited to the old 160 characters.
- Verified migration rollback to v2_release, re-upgrade to v2_family_audit and upgrade to the merged head. Alembic reported no schema drift.
- Final targeted run passed all 39 tests across test_audit_family, test_family_rules, test_family_admissions, test_enquiries, test_student_workflow and test_courses. One Starlette TestClient deprecation warning remains.

A cross-database probe found that SQLite silently ignored DISTINCT ON and returned a superseded verified identity proof when the newest upload was pending. PostgreSQL used the intended order. The shared query now ranks each kind by upload time and ID and selects only the newest version on both engines. Document expiry and review dates use the school calendar.
