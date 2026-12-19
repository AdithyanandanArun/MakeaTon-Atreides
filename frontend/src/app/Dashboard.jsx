import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { plural } from "../utils/format";

const date = (time, options) =>
  new Date(time).toLocaleString("en-IN", {
    timeZone: "Asia/Kolkata",
    ...options,
  });
const money = (value) => "₹" + Number(value).toLocaleString("en-IN");
export default function Dashboard({ request }) {
  const [data, show] = useState();
  const [error, setError] = useState("");
  useEffect(() => {
    request("/dashboard")
      .then(show)
      .catch((e) => setError(e.message));
  }, [request]);
  if (!data) return <p>{error || "Loading today’s schedule…"}</p>;
  const { stats: s, upcoming, workload, vehicle_hours, students } = data;
  const stats = [
    ["Bookings today", s.today_bookings, "?page=scheduling"],
    ["Students", s.students, "/students"],
    ["Vehicles available", s.available_vehicles, "/garage"],
    ["Instructors available", s.available_instructors, "?page=instructors"],
  ];
  const tasks = [
    ["Callbacks due", s.callbacks_due, "?page=enquiries"],
    ["Pending registrations", s.pending_registrations, "/students"],
    ["Documents to review", s.document_reviews, "/students"],
    ["Licence applications", s.licence_applications, "/rto"],
  ];
  if (s.outstanding != null)
    tasks.push(["Outstanding fees", money(s.outstanding), "?page=billing"]);
  return (
    <div className="overview">
      <header>
        <div>
          <small>
            {date(Date.now(), {
              weekday: "long",
              day: "numeric",
              month: "long",
            })}{" "}
            · IST
          </small>
          <h2>
            {plural(s.trials, "trial")} · {plural(s.tests, "test")} today
          </h2>
          {s.today_revenue != null && (
            <p>{money(s.today_revenue)} collected today</p>
          )}
        </div>
        <Link to="/family">New admission ↗</Link>
      </header>
      <div className="figures">
        {stats.map(([title, value, to]) => (
          <Link key={title} to={to}>
            {title}
            <strong>{value}</strong>
          </Link>
        ))}
      </div>
      <div className="day-grid">
        <article>
          <h2>Upcoming lessons</h2>
          {upcoming?.map((b) => (
            <Link className="day-row" key={b.id} to="?page=scheduling">
              <time>
                {date(b.start_at, { day: "numeric", month: "short" })}
                <small>{date(b.start_at, { timeStyle: "short" })}</small>
              </time>
              <span>
                {b.student_name || "Unassigned"}
                <small>
                  {[b.instructor_name, b.vehicle_plate]
                    .filter(Boolean)
                    .join(" · ")}
                </small>
              </span>
              <b>{b.kind.replaceAll("_", " ")}</b>
            </Link>
          ))}
          {!upcoming?.length && <p>No upcoming confirmed lessons.</p>}
          <Link className="desk-link" to="?page=scheduling">
            Open schedule →
          </Link>
        </article>
        <article>
          <h2>Follow up</h2>
          {tasks.map(([title, n, to]) => (
            <Link className="day-row" key={title} to={to}>
              {title}
              <b>{n}</b>
            </Link>
          ))}
        </article>
      </div>
      <details>
        <summary>Daily usage and recent students</summary>
        {[
          ["Instructor sessions", workload],
          ["Vehicle hours", vehicle_hours],
        ].map(([title, items]) => (
          <section key={title}>
            <h3>{title}</h3>
            {Object.entries(items)
              .filter(([, n]) => n)
              .map(([id, n]) => (
                <p key={id}>
                  {id} · {n}
                </p>
              ))}
          </section>
        ))}
        {students.map((s) => (
          <p key={s.id}>
            #{s.id} {s.name}
          </p>
        ))}
      </details>
    </div>
  );
}
