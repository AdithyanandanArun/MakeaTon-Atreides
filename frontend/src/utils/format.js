// Shared display formatting so every screen writes dates, money and categories the same way.
const SCHOOL_ZONE = "Asia/Kolkata";

/** "Sun 20 Dec, 9:00 am" (adds the year only when it isn't the current one). */
export function lessonTime(value, timeZone = SCHOOL_ZONE) {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  const sameYear = date.getFullYear() === new Date().getFullYear();
  return date.toLocaleString("en-IN", {
    timeZone: timeZone || SCHOOL_ZONE, weekday: "short", day: "numeric", month: "short",
    year: sameYear ? undefined : "numeric", hour: "numeric", minute: "2-digit",
  });
}

const CATEGORIES = { four_wheeler: "Four-wheeler", two_wheeler: "Two-wheeler", both: "Car and scooter" };
/** "four_wheeler" -> "Four-wheeler"; other snake_case values -> "Sentence case". */
export function humanize(value) {
  if (value == null || value === "") return "";
  const key = String(value);
  if (CATEGORIES[key]) return CATEGORIES[key];
  const text = key.replaceAll("_", " ").trim();
  return text.charAt(0).toUpperCase() + text.slice(1);
}

const inr = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 });
/** 7500 -> "₹7,500"; 7500.5 -> "₹7,500.50". */
export function rupees(amount, currency = "INR") {
  const number = Number(amount || 0);
  if (currency && currency !== "INR") {
    return new Intl.NumberFormat("en-IN", { style: "currency", currency }).format(number);
  }
  return inr.format(number).replace(/\.00$/, "");
}

/** plural(1, "trial") -> "1 trial"; plural(2, "trial") -> "2 trials". */
export const plural = (count, word, many = word + "s") => `${count} ${count === 1 ? word : many}`;
