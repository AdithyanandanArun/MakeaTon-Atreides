# Vehicle expenses reconciliation audit

Case 34 baseline evidence, captured before any vehicle-cost fix. This regression uses the fleet API with an isolated SQLite fixture; it does not use PostgreSQL, a shared database, or production code changes.

From `backend`, run:

```sh
../.venv/bin/python -m pytest -q tests/test_audit_vehicle_costs.py
```

The baseline run passed **1 test**.

## Case 34 evidence

The test records ₹450 of fuel and ₹1,200 of maintenance for one vehicle inside March, ₹250 of maintenance exactly at the exclusive period end, and ₹200 of maintenance for a second vehicle inside March.

- The target vehicle's March operations report contains only its two in-period expenses: ₹1,650 total, split into ₹450 fuel and ₹1,200 maintenance. Its transaction rows add to the same amount.
- The period report lists per-vehicle category totals for both vehicles. Those totals sum to ₹1,850, matching both the report's overall expense total and the three source transactions returned by the expenses endpoint.
- The maintenance transaction at the exclusive end boundary is omitted from the vehicle report, period summary, and transaction list.

No reconciliation discrepancy was reproduced in this baseline. The new test records the scenario as a passing regression; it does not claim a production fix.
