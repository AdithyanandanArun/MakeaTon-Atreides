# Report-period boundary QA

## Scope

Verify owner summary, CSV, PDF, and PDF-data exports against school-local
date ranges at midnight and month boundaries. The period is start-inclusive
and end-exclusive; labels and monthly buckets use the school's
`Asia/Kolkata` calendar.

## Baseline

`backend/tests/test_report_periods.py` runs against its isolated SQLite
fixture. The initial focused run failed all four parameterized periods:

- PDF period labels rendered UTC dates, so a school-local midnight appeared
  as the prior UTC calendar date.
- A range beginning at school-local March 1 included a spurious February
  month because the report bucketed raw UTC timestamps.
- The daily and weekly fixture financial totals reconciled; the failures were
  in date presentation/bucketing, not transaction selection.

## Verification

The report service now normalizes month-range generation and SQL month buckets
to `Asia/Kolkata`; PDF labels show the same school-local start and exclusive
end dates. Transaction filtering remains based on the original aware
start-inclusive/end-exclusive instants.

Verified with the isolated SQLite fixture:

```text
../.venv/bin/python -m pytest -q tests/test_report_periods.py tests/test_reports.py
7 passed
```

The period cases reconcile the daily, weekly, monthly, and custom-period
financials across JSON summary, CSV, PDF, and PDF-data exports. PDF text
contains the expected school-local dates, month buckets omit out-of-range
months, and the March 1 school-midnight enrolment is assigned to March. No
external database was used.
