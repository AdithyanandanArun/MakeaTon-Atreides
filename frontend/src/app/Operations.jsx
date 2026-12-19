import Reports from "../features/reports/ReportsPage";
import Scheduling from "../features/scheduling/SchedulingPage";
import Logbook from "../features/fleet/Logbook";
import { useState, useCallback } from "react";
import { apiRequest } from "../api/client";
import Dashboard from "./Dashboard";
import { useAuth } from "../context/AuthContext";
import "./operations.css";
import Catalog, { label } from "./Catalog";
import Enquiries from "../features/enquiries/EnquiriesPage";
import Fleet from "../features/fleet/FleetPage";
import Billing from "../features/billing/BillingPage";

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
  instructor: ["scheduling", "routes", "courses"],
};
export function Operations() {
  const { user: account } = useAuth();
  const role = { admin: "manager", technical_staff: "staff" }[account.role] || account.role;
  const user = { role, id: Number(account.userId), name: account.fullName };
  const [page, open] = useState(roles[role][0]);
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
    <div className="workspace">
      <aside>
        <div className="brand">FirstGear</div>
        <nav>
          {roles[user.role].map((k) => (
            <button
              key={k}
              aria-current={page === k ? "page" : undefined}
              onClick={() => open(k)}
            >
              {label(k)}
            </button>
          ))}
        </nav>

      </aside>
      <section className="operation-body">
        <header className="top">
          <h1>{label(page)}</h1>
          <span>
            {user.name} · {label(user.role)}
          </span>
        </header>
        <Page key={page} {...{ page, user, request }} />
        {page === "fleet" && <Logbook request={request} />}
      </section>
    </div>
  );
}
