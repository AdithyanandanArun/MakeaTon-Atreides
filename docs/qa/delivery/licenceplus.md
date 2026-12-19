# Licensing delivery evidence

## Initial inspection

- Finding 4 confirmed: `current_application` only releases an issued application after its recorded expiry, while eligibility also checks document status and expiry.
- Finding 5 confirmed by intake report; checking the shared `Action` path contract and both licensing screens during implementation.
- Finding 6 confirmed: `record_existing` accepts a verified document by ID without checking whether it is the current version.
- Finding 8 confirmed: paperwork preview ignores category and licence validity; the API exposes `test_eligible_from` but the intake report identifies missing presentation.
- Existing worktree contains other teams' changes. Licensing-owned files and this evidence are the scope; no external database or demo access.

## Implementation and local verification

- Issued applications become replaceable when their current proof is rejected, expires, or is superseded; history is retained. Eligibility and driving paperwork use the current document and category-specific issued learner licence, including its maximum six-month term.
- Existing licence recording requires the current verified proof. Staff forms use the `Action` relative-path contract. Both application views share the displayed 30-day eligibility date, and the paperwork category follows the selected application category.
- Added `v3_licenceplus` on `v2_assurance`; it is intentionally schema-free. The existing licensing router provides the changed endpoint.
- SQLite: `../.venv/bin/python -m pytest -q tests/test_v2_licensing.py --tb=short` — 7 passed. Includes 30-day boundary, six-month date calculation, cancellation/rebooking history, rejected/superseded documents, replacement and category/expiry paperwork checks.
- Frontend: `npm run build` — passed. No browser integration test was run; the Action URLs and shared summary were inspected and built.

## Remaining gaps

- Attempts and failure reasons are retained and shown, and failed applications can be scheduled for a retest. The current post-pass notification asks the learner to review training and enquire about additional categories, but there is no dedicated feedback submission, review request, or category offer workflow in licensing; those cannot be claimed as verified usable features.
- No external database, demo environment, or cross-team documents-service changes were used. Migration was not applied to a shared database. Browser-level form submission, shortened-document expiry boundary, and end-to-end upload/review/replace through the documents API remain unverified.
