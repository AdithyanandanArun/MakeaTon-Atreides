// The school reports by India calendar days regardless of the operator's location.
const schoolDate = new Intl.DateTimeFormat("sv-SE", {
  timeZone: "Asia/Kolkata",
});
export function period(days, now = new Date()) {
  const end = schoolDate.format(now);
  if (!days) return { start: end.slice(0, 8) + "01", end };
  const start = new Date(end);
  if (days === "week") days = ((start.getUTCDay() + 6) % 7) + 1;
  start.setUTCDate(start.getUTCDate() - days + 1);
  return { start: start.toISOString().slice(0, 10), end };
}
export function reportQuery({ start, end }) {
  if (!start || !end || start > end)
    throw new Error("Choose a valid date range.");
  const from = new Date(start + "T00:00:00+05:30");
  const until = new Date(end + "T00:00:00+05:30");
  until.setUTCDate(until.getUTCDate() + 1);
  return new URLSearchParams({
    start_at: from.toISOString(),
    end_at: until.toISOString(),
  }).toString();
}
