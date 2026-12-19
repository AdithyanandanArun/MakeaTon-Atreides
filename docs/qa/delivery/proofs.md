# Proofs: findings 3 and 7

## Evidence before fixes

- Finding 3 confirmed: `documents.service.current_documents` ranks uploads by kind and returns only position 1; the checklist endpoint exposes only those uploads and tests `missing` against identity and address. The document workspace renders only that list, so replaced files and their review reasons cannot be reached there, and photo or licence rejection/expiry does not affect the summary.
- Finding 7 confirmed: `students.signatures.sign` accepts any key present in `FORMS`, including a superseded version, and flushes the signature without calling `record_change`.
- Existing controls: file and review endpoints call `get_student` and scope the document lookup to the requested student; the signature stores the chosen version and text hash in each record. These controls must remain intact.

## Fix and validation

- The checklist retains identity and address as application requirements while reporting any uploaded proof that is pending, rejected, or expired. The mobile workspace lists identity, address, photo, learner licence, and driving licence, and labels current and previous uploads. Each version retains its authorized preview, download, and review-history access; only the current upload can be reviewed.
- `GET /students/{student_id}/documents/history` uses the existing student authorization and returns version metadata without file contents. The `v3_proofs` migration adds a history index off `v2_assurance`.
- Signing now accepts only `CURRENT_VERSION` and records an audit event in the signature transaction. Stored version and digest are unchanged.
- SQLite: `pytest tests/test_proofs.py -q` passed (2 tests), covering replacement, rejection reason, expiry, previous-file access and authorization, superseded form rejection, and signature audit metadata. Frontend: `npm run build` passed.
- No external database or demo access was used. A browser-level mobile interaction test and PostgreSQL migration execution were not run; the shared branch has multiple parallel migration heads and needs its normal integration/merge process.
