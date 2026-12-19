import assert from "node:assert/strict";
import { period, reportQuery } from "../src/app/businessDates.js";
const instant = new Date("2028-02-29T18:30:00Z");
assert.deepEqual(period(1, instant), {
  start: "2028-03-01",
  end: "2028-03-01",
});
assert.deepEqual(period(7, instant), {
  start: "2028-02-24",
  end: "2028-03-01",
});
assert.deepEqual(period(0, new Date(instant - 1)), {
  start: "2028-02-01",
  end: "2028-02-29",
});
assert.deepEqual(
  Object.fromEntries(new URLSearchParams(reportQuery(period(1, instant)))),
  {
    start_at: "2028-02-29T18:30:00.000Z",
    end_at: "2028-03-01T18:30:00.000Z",
  },
);
assert.throws(() => reportQuery({ start: "2028-03-01", end: "2028-02-29" }));
assert.deepEqual(period("week", new Date("2027-01-03T18:29Z")), {
  start: "2026-12-28", end: "2027-01-03",
});
assert.deepEqual(period("week", new Date("2027-01-03T18:30Z")), {
  start: "2027-01-04", end: "2027-01-04",
});
