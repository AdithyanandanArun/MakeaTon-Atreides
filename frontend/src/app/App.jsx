import Reports from "../features/reports/ReportsPage";
import Scheduling from "../features/scheduling/SchedulingPage";
import Logbook from "../features/fleet/Logbook";
import { useState, useCallback } from "react";
import { apiRequest } from "../api/client";
import Dashboard from "./Dashboard";
import Accounts from "./Accounts";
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
  accounts: Accounts,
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
export function App() {
  const [session, signIn] = useState(null),
    [page, open] = useState(""),
    [error, set] = useState("");
  const request = useCallback(
    async (path, options = {}) => {
      try {
        return await apiRequest("/api/v1" + path, {
          ...options,
          token: session.token,
        });
      } catch (e) {
        if (e.status === 401) {
          signIn(null);
          set("Session expired. Sign in again.");
        }
        if (e.details?.length)
          e.message = e.details
            .map((d) => d.field + " " + d.message)
            .join(", ");
        throw e;
      }
    },
    [session],
  );
  if (!session)
    return (
      <main className="login">
        <section>
          <div className="brand">FirstGear</div>
          <h1>School operations</h1>
          <p>Sign in to manage your day.</p>
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              try {
                const data = await apiRequest("/api/v1/login", {
                  method: "POST",
                  body: Object.fromEntries(new FormData(e.target)),
                });
                set("");
                open(roles[data.user.role][0]);
                signIn(data);
              } catch (err) {
                set(err.message);
              }
            }}
          >
            <label>
              Email
              <input
                type="email"
                autoComplete="username"
                required
                name="email"
              />
            </label>
            <label>
              Password
              <input
                type="password"
                name="password"
                required
                autoComplete="current-password"
              />
            </label>
            <button>Sign in</button>
            {error && <p role="alert">{error}</p>}
          </form>
        </section>
      </main>
    );
  const { user } = session,
    Page = pages[page];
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
        <button onClick={() => signIn(null)}>Sign out</button>
      </aside>
      <main>
        <header className="top">
          <h1>{label(page)}</h1>
          <span>
            {user.name} · {label(user.role)}
          </span>
        </header>
        <Page key={page} {...{ page, user, request }} />
        {page === "fleet" && <Logbook request={request} />}
      </main>
    </div>
  );
}
