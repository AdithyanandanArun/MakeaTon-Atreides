import Checkout from "./Checkout";
import SchoolPolicy from "./SchoolPolicy";
import Recovery from "./Recovery";
import Today from "./Today";
import Automation from "./Automation";
import Matching from "./Matching";
import Reports from "../features/reports/ReportsPage";
import Scheduling from "../features/scheduling/SchedulingPage";
import Logbook from "../features/fleet/Logbook";
import { useCallback, useRef } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { apiRequest } from "../api/client";
import Dashboard from "./Dashboard";
import { useAuth } from "../context/AuthContext";
import "./operations.css";
import Catalog, { label } from "./Catalog";
import Enquiries from "../features/enquiries/EnquiriesPage";
import Fleet from "../features/fleet/FleetPage";
import Billing from "../features/billing/BillingPage";
import { TechnicalStaffPage } from "../features/auth/TechnicalStaffPage.jsx";

const pages = {
  dashboard: Dashboard,
  checkout: Checkout,
  school_policy: SchoolPolicy,
  recovery: Recovery,
  today: Today,
  scheduling: Scheduling,
  matching: Matching,
  automation: Automation,
  enquiries: Enquiries,
  courses: Catalog,
  instructors: Catalog,
  routes: Catalog,
  fleet: Fleet,
  billing: Billing,
  reports: Reports,
  technical_staff: TechnicalStaffPage,
};
const roles = {
  manager: Object.keys(pages),
  staff: [
    "dashboard",
    "today",
    "recovery",
    "scheduling",
    "matching",
    "automation",
    "enquiries",
    "courses",
    "instructors",
    "routes",
    "fleet",
    "billing",
    "reports",
  ],
  student: ["scheduling", "checkout", "matching", "automation", "courses", "routes", "instructors", "billing"],
  instructor: ["scheduling", "recovery", "routes", "fleet", "courses"],
};
export default function Operations() {
  const { user: account } = useAuth();
  const role = { admin: "manager", technical_staff: "staff" }[account.role] || account.role;
  const user = { role, id: Number(account.userId), name: account.fullName };
  const [params, setParams] = useSearchParams();
  const requested = params.get("page");
  const page = roles[role].includes(requested) ? requested : roles[role][0];
  const pendingBookings = useRef(new Map());
  const request = useCallback(async (path, options = {}) => {
    // Retain a key across an ambiguous disconnect without persisting pickup information.
    const booking = options.method === "POST" &&
      /^\/scheduling\/(bookings|sessions\/\d+\/join)$/.test(path);
    const fingerprint = booking && JSON.stringify([account.userId, path, options.body]);
    if (booking) {
      const key = pendingBookings.current.get(fingerprint) || crypto.randomUUID?.() || crypto.getRandomValues(new Uint32Array(4)).join("-");
      pendingBookings.current.set(fingerprint, key);
      options = { ...options, headers: { ...options.headers, "Idempotency-Key": key } };
    }
    try {
      const result = await apiRequest("/api/v1" + path, options);
      if (booking) pendingBookings.current.delete(fingerprint);
      return result;
    } catch (error) {
      if (booking && error.status >= 400 && error.status < 500) pendingBookings.current.delete(fingerprint);
      if (error.status === 401) window.location.assign("/sign-in");
      if (error.details?.length) {
        error.message = error.details.map(detail => detail.field + " " + detail.message).join(", ");
      }
      throw error;
    }
  }, [account.userId]);
  const Page = pages[page];
  return (
    <section>
      <h1>{page === "dashboard" ? "School overview" : label(page)}</h1>
      <select className="operation-picker" aria-label="Switch operations page" value={page}
        onChange={event => setParams({ page: event.target.value })}>
        {roles[user.role].map(k => <option key={k} value={k}>{label(k)}</option>)}
      </select>
      <nav className="operation-tabs" aria-label="Operations">
        {roles[user.role].map(k => (
          <Link key={k} aria-current={page === k ? "page" : undefined} to={"?page=" + k}>
            {label(k)}
          </Link>
        ))}
      </nav>
      <div className={["courses", "instructors", "routes", "matching", "automation", "today", "recovery", "school_policy", "checkout"].includes(page) ? "workspace" : undefined}>
        <Page key={page} {...{ page, user, request }} />
        {page === "fleet" && <div className="workspace"><Logbook request={request} /></div>}
      </div>
    </section>
  );
}
