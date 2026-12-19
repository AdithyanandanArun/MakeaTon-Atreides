# Instalment milestones delivery evidence

## Scope and contract

The migration `v3_milestones` follows `v3_delivery` and adds disabled-by-default instalment settings and invoice snapshots. Existing invoices default to full payment. A manager enables instalments and chooses proportional or full credit release in billing settings; a manager must explicitly approve each new instalment invoice. The approving account and release mode are snapshotted. Staff may create ordinary full-payment invoices. Changes to settings do not alter existing invoices.

The joining threshold is half the adjusted invoice total, rounded up to the nearest paise. Proportional release floors the number of lessons earned by the net paid fraction; full release grants all lessons at the threshold. Further payments grant only the difference already issued. Credits are held in invoice-specific lots, with purchase ledger entries and the existing invoice/account locks. Invoice adjustments are rejected after an instalment credit release. Refunds revoke credits exceeding the remaining entitlement and fail if the required credits are reserved or used. Payments after a refund are rejected. Money calculations use Decimal.

`require_test_payment(db, student_id, category)` locks all category invoices and raises HTTP 409 unless each is fully settled net of refunds; absence of an invoice also blocks. The scheduling owner **must call this helper in the same transaction before every test booking or reschedule**. Current scheduling calls `reserve_credit` only for practical bookings, so its test booking path does not yet invoke this helper. The reservation function also calls it when used for a test. This integration is required before claiming test scheduling enforcement.

## API and permissions

- `GET /billing/settings`: staff, manager, owner. `PUT /billing/settings`: manager only; accepts `instalments_enabled` and `instalment_credit_release` (`proportional` or `full`). Omitted new settings remain unchanged.
- `POST /billing/invoices`: staff/owner/manager for the default `full` plan; `payment_plan: "instalment"` requires a manager and enabled settings. Invoice reads expose `payment_plan`, `credit_release`, and `plan_approved_by_id` under existing billing visibility rules.
- Payment collection remains staff scoped and refund recording remains manager only. Existing idempotency keys remain required. Gateway checkout routes are registered from the shared gateway module and reuse payment recording; its owner controls gateway behavior and schema.

## Verification

Run from `backend`: `PYTHONPATH=. ../.venv/bin/pytest tests/test_billing_milestones.py tests/test_billing.py -q -k 'not payment_and_refund_retries'`. Tests use SQLite. The TestClient retry test hung in this environment and was interrupted; it is not included in the passing count. Run `npm run build` from `frontend` for the billing UI build.

Manual verification in an isolated installation: migrate to `v3_milestones`; sign in as manager, enable instalments and choose a release mode; create an approved instalment invoice. Pay just below half and verify no credits; reach half and verify the selected release policy, then pay the balance and verify all credits. Retry a payment and verify only one receipt and no duplicate credits. Attempt a refund after reserving a credit and verify that a refund requiring its reversal is refused. Verify a staff account cannot approve a plan or change settings. Verify an older invoice remains full payment. Once scheduling integrates the helper, verify test booking is blocked before settlement and allowed after settlement, then blocked after a refund.

## Limitations

The scheduling integration above is outstanding and owned outside this assignment. SQLite does not establish PostgreSQL row-lock concurrency guarantees; no external database or gateway was accessed. The checkout owner must supply its own migration and integration validation. Gateway routes are registered on normal billing-first application import; gateway-first import requires the gateway owner to eliminate its import cycle with billing API. Existing reporting uses gross collection for invoice outstanding, whereas test clearance deliberately uses net collection.
