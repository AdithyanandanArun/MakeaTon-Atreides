import Reports from "../features/reports/ReportsPage";
import Scheduling from "../features/scheduling/SchedulingPage";
import Logbook from "../features/fleet/Logbook";
import { useCallback } from "react";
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
  scheduling: Scheduling,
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
    "scheduling",
    "enquiries",
    "courses",
    "instructors",
    "routes",
    "fleet",
    "billing",
    "reports",
  ],
  student: ["scheduling", "courses", "routes", "instructors", "billing"],
  instructor: ["scheduling", "routes", "fleet", "courses"],
};
export default function Operations() {
  const { user: account } = useAuth();
  const role = { admin: "manager", technical_staff: "staff" }[account.role] || account.role;
  const user = { role, id: Number(account.userId), name: account.fullName };
  const [params] = useSearchParams();
  const requested = params.get("page");
  const page = roles[role].includes(requested) ? requested : roles[role][0];
  const request = useCallback(async (path, options = {}) => {
    try {
      return await apiRequest("/api/v1" + path, options);
    } catch (error) {
      if (error.status === 401) window.location.assign("/sign-in");
      if (error.details?.length) {
        error.message = error.details.map(detail => detail.field + " " + detail.message).join(", ");
      }
      throw error;
    }
  }, []);
  const Page = pages[page];
  return (
    <section>
      <h1>{page === "dashboard" ? "School overview" : label(page)}</h1>
      <nav className="operation-tabs" aria-label="Operations">
        {roles[user.role].map(k => (
          <Link key={k} aria-current={page === k ? "page" : undefined} to={"?page=" + k}>
            {label(k)}
          </Link>
        ))}
      </nav>
      <div className={["courses", "instructors", "routes"].includes(page) ? "workspace" : undefined}>
        <Page key={page} {...{ page, user, request }} />
        {page === "fleet" && <div className="workspace"><Logbook request={request} /></div>}
      </div>
    </section>
  );
}
