import { operationId } from "../api/operationId";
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
  student: ["scheduling", "recovery", "checkout", "matching", "automation", "courses", "routes", "instructors", "billing"],
  instructor: ["scheduling", "recovery", "routes", "fleet", "courses"],
};
// Group the views by the job a person is doing, so the bar reads as four short lists, not sixteen tabs.
const GROUPS = [
  ["Day to day", ["dashboard", "today", "scheduling", "matching", "recovery"]],
  ["Learners", ["enquiries", "checkout", "automation"]],
  ["Money", ["billing", "reports"]],
  ["School setup", ["courses", "instructors", "routes", "fleet", "school_policy", "technical_staff"]],
];
const TITLES = {
  dashboard: "Overview",
  today: "Today",
  matching: "Instructor matching",
  recovery: "Lesson recovery",
  automation: "Auto-booking",
  checkout: "Fee checkout",
  technical_staff: "Office staff",
};
const pageTitle = (key) => TITLES[key] || label(key);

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
      const key = pendingBookings.current.get(fingerprint) || operationId();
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
  const available = roles[user.role];
  const groups = GROUPS.map(([name, keys]) => [name, keys.filter(k => available.includes(k))])
    .filter(([, keys]) => keys.length);
  const group = groups.find(([, keys]) => keys.includes(page))?.[0];
  return (
    <section className="operations">
      {groups.length > 1 && group && <p className="eyebrow">{group}</p>}
      <h1>{page === "dashboard" ? "School overview" : pageTitle(page)}</h1>
      <select className="operation-picker" aria-label="Switch operations page" value={page}
        onChange={event => setParams({ page: event.target.value })}>
        {groups.map(([name, keys]) => (
          <optgroup key={name} label={name}>
            {keys.map(k => <option key={k} value={k}>{pageTitle(k)}</option>)}
          </optgroup>
        ))}
      </select>
      <nav className="operation-tabs" aria-label="Operations">
        {groups.map(([name, keys]) => (
          <div key={name} className="operation-group" role="group" aria-label={name}>
            {groups.length > 1 && <span>{name}</span>}
            <div>
              {keys.map(k => (
                <Link key={k} aria-current={page === k ? "page" : undefined} to={"?page=" + k}>
                  {pageTitle(k)}
                </Link>
              ))}
            </div>
          </div>
        ))}
      </nav>
      <div className={["courses", "instructors", "routes", "matching", "automation", "today", "recovery", "school_policy", "checkout"].includes(page) ? "workspace" : undefined}>
        <Page key={page} {...{ page, user, request }} />
        {page === "fleet" && <div className="workspace"><Logbook request={request} /></div>}
      </div>
    </section>
  );
}
