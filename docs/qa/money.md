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

## Phase 2 recheck

The same command now passes **36 cases**, including all nine originally failing cases. Four further regressions cover reopening and settling a paid package without duplicate credits, reversing all credits on a fully refunded adjusted invoice, rejecting a total outside the database precision, and preserving both a per-session rate and a three-session purchase total. The reports fixture now creates payroll lines, adjustments and runs alongside teaching records.

- M1 resolved for new category invoices. A single combined package price is divided in proportion to the purchased practical lesson counts. A deterministic cumulative split preserves the final paise and does not depend on invoice order. Historical invoices are unchanged. Review legacy combined packages before issuing another category invoice.
- M2 resolved. Payments, adjustments and proportional refund reversals use the adjusted total. When additional debt reopens a paid invoice, the remaining credits are unavailable until it settles again. Existing reservations are preserved. Repricing after a refund is rejected.
- M3 resolved. Each line receives a share of the remaining discount using the remaining value as the denominator. Total precision is checked before insertion.
- M4 resolved. Payroll accrues at frozen amounts for posted lessons. Only unposted lessons use the active historical rate. A run adjustment is assigned once to that instructor’s first teaching date in the run, making adjacent reporting ranges additive. Payouts continue to follow cash dates.

These checks used SQLite. The coordinating audit covers the PostgreSQL run and web client. The phase 1 test count and failures above remain as a record of the original behavior.

## Concurrent settlement checks

Using independent FastAPI requests in private PostgreSQL schemas, a barrier forces both requests to reach the invoice lock before either transaction can commit. The four payment cases passed on the first run. Exact retries returned the same receipt, conflicting reuse and rival full payments returned one 409 and one 201, and ₹33.33 plus ₹66.67 reconciled to ₹100. The tests check stored payments, allocations, invoice status, credit lots and purchase ledger entries.

M5 reproduced before repair. Two identical ₹50 invoice reduction requests after a ₹50 deposit returned 409 and 201. The waiting request validated the balance against the committed adjustment before recognizing the repeated key. The expected result is two matching 201 responses and one settlement.

M5 resolved. The adjustment route reads the key after acquiring the invoice lock and before evaluating the corrected balance. The post-fix run passed all five PostgreSQL races plus both existing finance tests. Reproduce from backend with TEST_DATABASE_URL pointed at an isolated PostgreSQL test database with btree_gist installed, then run `python -m pytest -q tests/test_payment_races.py tests/test_finance_v2.py`. The database contained zero leftover test schemas after the run.
