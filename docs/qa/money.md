# Finance and courses audit

Phase 1 at `ac50a0c`. The following results precede any repairs. The tests use isolated SQLite fixtures and FastAPI route calls. They do not measure PostgreSQL contention, browser behavior or production payment gateways.

From backend, run the following with a disposable local test database configured.

```sh
FIRSTGEAR_TEST_POSTGRES=0 ../.venv/bin/python -m pytest -q tests/test_audit_money.py tests/test_billing.py tests/test_billing_course_bridge.py tests/test_finance_v2.py tests/test_courses.py tests/test_reports.py
```

32 cases ran. All 15 previous cases passed. Of 17 new cases, 8 passed and 9 failed.

## Reproduced findings mapped to section 27

| ID | Requirement | Test in test_audit_money.py | Observed result |
|---|---|---|---|
| M1 | Purchased terms and two categories, §§7 and 20 | test_combined_package_invoice_total_respects_one_purchased_price | The two category invoices each bill the entire ₹100 package. Total billed is ₹200. Category prices have no separate definition in the purchase snapshot. |
| M2 | Partial payments, adjustments and credit accuracy, §20 | test_adjusted_invoice_status_and_entitlements, five cases | ₹50 paid then a ₹50 reduction on a ₹100 invoice leaves partially paid status. Raising a paid ₹100 invoice by ₹50 leaves paid status. Adjusting ₹100 down to ₹50 and settling grants zero credits. Paying ₹100 of an adjusted ₹150 grants both credits. Paying ₹25, reducing by ₹25 and paying ₹50 grants zero credits. The adjustment route does not refresh status, and issue_invoice_credits uses the original total. |
| M3 | GST itemization and precise monetary arithmetic, §20 | test_discount_rounding_does_not_make_negative_line | ₹100 plus two ₹0.01 items and ₹100.01 discount produces a negative ₹0.01 final item. The database constraint raises an unhandled IntegrityError. |
| M4 | Historical payroll and owner reconciliation, §§21 and 24 | test_owner_payroll_agrees_with_frozen_run, two cases | A ₹300 run with ₹50 adjustment reports only ₹300. A backdated rate change makes reports show ₹450 for a frozen ₹300 run. payroll_accrual_summary dynamically reprices all lessons and omits adjustments. |

## Checks passed and limitations

- The new tests reject zero, negative, sub-paisa and excessive payments. A final paisa settles exactly once. Retrying a key with another amount returns conflict. Cancelled, absent and unconfirmed lessons cannot create teaching records.
- Existing tests cover version snapshots, incorrect enrolment category and ownership, partial settlement, refunds, GST and government fee lines, payout retries and export permissions.
- Code review found different calendar boundaries in ReportsPage.jsx and BillingPage.jsx. Reports request UTC midnights while billing requests India midnights. A transaction between midnight and 05:30 IST can be attributed to different days. Verify both in the browser.
- The courses router exposes purchase, version and lookup operations. No dedicated completion or cancellation action was found there. Extra lesson prices in billing are computed by dividing course price by lesson count. A separately configured extra lesson rate, instalment schedule, post-course offer, rush-hour reporting, and full multi-role export reconciliation remain unverified.
