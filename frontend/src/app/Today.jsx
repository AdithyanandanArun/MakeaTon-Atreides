import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";

const when = (value, zone) => value ? new Date(value).toLocaleString("en-IN", { timeZone: zone, day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "—";
const text = (value) => String(value ?? "—").replaceAll("_", " ");
function Section({ title, link, children, count }) {
  return <section className="overview-card"><h2>{title}{count != null && " (" + count + ")"}</h2>{children}<p><Link to={link}>Open {title.toLowerCase()} →</Link></p></section>;
}
function Rows({ rows, render, empty = "Nothing to show." }) {
  return rows.length ? <ul>{rows.map(render)}</ul> : <p>{empty}</p>;
}
export default function Today({ user, request }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const cursor = useRef(0);
  const allowed = ["manager", "staff", "admin", "technical_staff"].includes(user?.role);
  useEffect(() => {
    if (!allowed) return undefined;
    let alive = true, loading = false;
    async function refresh() {
      if (loading) return;
      loading = true;
      try {
        const next = await request("/operations/today");
        if (alive) { cursor.current = next.event_cursor; setData(next); setError(""); }
      } catch (e) { if (alive) setError(e.message || "Could not refresh operations."); }
      finally { loading = false; }
    }
    async function checkEvents() {
      try {
        const result = await request("/operations/today/events?after=" + cursor.current);
        if (alive && result.changed) await refresh();
      } catch (e) { if (alive) setError(e.message || "Live updates unavailable; retrying."); }
    }
    refresh();
    const events = setInterval(checkEvents, 5000);
    const fallback = setInterval(refresh, 30000);
    return () => { alive = false; clearInterval(events); clearInterval(fallback); };
  }, [request, allowed]);
  if (!allowed) return <p>Today’s operations is available to managers and technical staff.</p>;
  if (!data) return <p role={error ? "alert" : "status"}>{error || "Loading today’s operations…"}</p>;
  const zone = data.timezone;
  const issues = data.lessons.filter(l => l.affected || l.unassigned || l.overdue_pickups);
  return <div className="overview">
    <header><div><h2>Today’s operations</h2><p>{data.date} · {zone} · Updated {when(data.generated_at, zone)}</p></div><button type="button" onClick={() => window.location.reload()}>Refresh</button></header>
    {error && <p role="alert">{error} Showing the last successful update.</p>}
    <Section title="Resources and leave" link="/operations?page=instructors">
      <p>Instructors: {data.instructors.filter(i => i.active && !i.on_leave && !i.blocked && !i.busy).length} active, unblocked and idle of {data.instructors.filter(i => i.active).length} active instructors. Vehicles: {data.vehicles.filter(v => v.active && !v.breakdown && !v.busy).length} active, unblocked and idle of {data.vehicles.filter(v => v.active).length} active vehicles. Availability does not account for shifts or document eligibility.</p>
      <Rows rows={data.instructors} render={i => <li key={i.id}>{i.name || "Instructor " + i.id}: {i.on_leave ? "on leave" : i.blocked ? "blocked" : i.busy ? "in lesson" : i.active ? "free" : "inactive"}</li>} />
      <Rows rows={data.vehicles} render={v => <li key={v.id}>{v.plate}: {v.breakdown ? "breakdown" : v.busy ? "in use" : v.active ? "free" : "inactive"}</li>} />
    </Section>
    <Section title="Attendance" link="/operations?page=reports" count={data.attendance.length}><Rows rows={data.attendance} render={p => <li key={p.staff_id + "-" + p.punch_in_at}>{p.name || "Staff " + p.staff_id}: {when(p.punch_in_at, zone)} – {p.punch_out_at ? when(p.punch_out_at, zone) : "still punched in"} ({text(p.status)})</li>} /></Section>
    <Section title="Lessons" link="/operations?page=scheduling" count={data.lessons.length}><Rows rows={data.lessons} render={l => <li key={l.session_id}>{when(l.start_at, zone)} · {text(l.kind)} · {text(l.category)} · {l.instructor_name || "Unassigned"} · vehicle #{l.vehicle_id} · {l.seats_taken}/{l.seats_total} seats</li>} /></Section>
    <Section title="Affected lessons" link="/operations?page=recovery" count={issues.length}><Rows rows={issues} render={l => <li key={l.session_id}>Session #{l.session_id} · {when(l.start_at, zone)} · {[l.affected && "resource disruption", l.unassigned && "unassigned instructor", l.overdue_pickups > 0 && l.overdue_pickups + " overdue pickup(s)"].filter(Boolean).join(" · ")}</li>} /></Section>
    <Section title="Waiting list" link="/operations?page=scheduling" count={data.waiting_list.length}><Rows rows={data.waiting_list} render={w => <li key={w.id}>Learner #{w.student_id} · {text(w.category)} {text(w.kind)} · {w.date_from} to {w.date_to} · {w.status}</li>} /></Section>
    <Section title="Automatic confirmations and calls" link="/operations?page=automation" count={data.confirmations.length + data.calls.length}><Rows rows={data.confirmations} render={a => <li key={a.id}>Learner #{a.student_id} · booking #{a.booking_id} · {text(a.status)}{a.needs_followup ? " · follow-up needed" : ""} · expires {when(a.expires_at, zone)}</li>} /><Rows rows={data.calls} empty="No outstanding calls." render={c => <li key={c.id}>Call #{c.id} · {text(c.status)} · next attempt {when(c.next_attempt_at, zone)} · {c.attempts} attempts</li>} /></Section>
    <Section title="Breakdowns and blocks" link="/operations?page=recovery" count={data.breakdowns.length + data.blocks.length}><Rows rows={data.breakdowns} render={i => <li key={i.id}>Vehicle #{i.vehicle_id} · {i.details} ({i.severity})</li>} /><Rows rows={data.blocks} empty="No instructor blocks today." render={b => <li key={b.id}>{b.name || "Instructor " + b.instructor_id} · {when(b.start_at, zone)} – {when(b.end_at, zone)} · {b.reason || "Blocked"}</li>} /></Section>
    <Section title="Expiring vehicle documents" link="/operations?page=fleet" count={data.expiring_documents.length}><Rows rows={data.expiring_documents} render={d => <li key={d.id}>Vehicle #{d.vehicle_id} · {text(d.kind)} · {d.expires}{d.required ? " · required" : ""}</li>} /></Section>
    <p><Link to="/operations?page=school_policy">School policy</Link></p>
  </div>;
}
