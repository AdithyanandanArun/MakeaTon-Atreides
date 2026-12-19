import { useEffect, useState } from "react";
import { label } from "./Catalog";
export default function Dashboard({ request, user }) {
  const [data, show] = useState(),
    [msg, set] = useState("");
  const load = () =>
    request("/dashboard")
      .then(show)
      .catch((e) => set(e.message));
  useEffect(() => {
    load();
  }, [request]);
  if (!data) return <p>{msg || "Loading today’s schedule…"}</p>;
  const { stats, students, bookings, workload, vehicle_hours } = data;
  return (
    <>
      {stats.callbacks_due > 0 && (
        <p role="alert">
          {stats.callbacks_due} callbacks due. Open Enquiries to follow up.
        </p>
      )}
      <div className="metrics">
        {Object.entries(stats).map(([k, v]) => (
          <article key={k}>
            <small>{label(k)}</small>
            <b>
              {["today_revenue", "outstanding"].includes(k) ? "₹" : ""}
              {v}
            </b>
          </article>
        ))}
      </div>
      <h2>Today’s schedule</h2>
      {bookings.length ? (
        <table>
          <thead>
            <tr>
              {[
                "Start (IST)",
                "Student",
                "Instructor",
                "Vehicle",
                "Type",
                "Status",
              ].map((x) => (
                <th key={x}>{x}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {bookings.map((b) => (
              <tr key={b.id}>
                <td>
                  {new Date(b.start_at).toLocaleTimeString("en-IN", {
                    timeZone: "Asia/Kolkata",
                    timeStyle: "short",
                  })}
                </td>
                <td>
                  {students.find((s) => s.id === b.student_id)?.name || "—"}
                </td>
                <td>{b.instructor_id}</td>
                <td>{b.vehicle_id}</td>
                <td>{b.kind}</td>
                <td>{b.status}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p>No bookings today.</p>
      )}
      <div className="cards">
        {[
          ["Instructor sessions", workload],
          ["Vehicle hours", vehicle_hours],
        ].map(([title, items]) => (
          <article key={title}>
            <h3>{title}</h3>
            {Object.entries(items).map(([k, v]) => (
              <p key={k}>
                {k} · {v}
              </p>
            ))}
            {!Object.keys(items).length && "No activity"}
          </article>
        ))}
      </div>
      <h2>Student reviews</h2>
      <p role="status">{msg}</p>
      {students.map((s) => (
        <form
          key={s.id}
          onSubmit={async (e) => {
            e.preventDefault();
            const f = new FormData(e.target);
            try {
              await request("/students/" + s.id + "/review", {
                method: "PUT",
                body: Object.fromEntries(
                  [
                    "practical_eligible",
                    "review_pending",
                    "application_pending",
                  ].map((k) => [k, f.has(k)]),
                ),
              });
              set("Review saved");
              load();
            } catch (err) {
              set(err.message);
            }
          }}
        >
          <strong>
            #{s.id} {s.name}
          </strong>
          {["review_pending", "application_pending", "practical_eligible"].map(
            (k) => (
              <label key={k}>
                <input
                  type="checkbox"
                  name={k}
                  disabled={user.role !== "manager"}
                  defaultChecked={s[k]}
                />
                {label(k)}
              </label>
            ),
          )}
          {user.role === "manager" && <button>Save review</button>}
        </form>
      ))}
    </>
  );
}
