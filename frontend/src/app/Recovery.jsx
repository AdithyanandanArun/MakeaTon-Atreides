import { useCallback, useEffect, useState } from "react";

export default function Recovery({ user, request }) {
  const [queue, setQueue] = useState([]);
  const [form, setForm] = useState({ kind: "breakdown", resource: "", start: "", end: "", details: "" });
  const [selected, setSelected] = useState(null);
  const [options, setOptions] = useState([]);
  const [message, setMessage] = useState("");
  const staff = ["manager", "staff"].includes(user.role);
  const refresh = useCallback(async () => { if (staff) setQueue(await request("/recovery/queue")); }, [request, staff]);
  useEffect(() => { refresh().catch(e => setMessage(e.message)); }, [refresh]);
  const run = async fn => { try { setMessage(""); await fn(); await refresh(); } catch (e) { setMessage(e.message); } };
  const report = e => { e.preventDefault(); run(async () => {
    const body = { kind: form.kind, details: form.details, start_at: new Date(form.start).toISOString(), ...(form.kind === "breakdown" ? { vehicle_id: Number(form.resource) } : { instructor_id: Number(form.resource), end_at: new Date(form.end).toISOString() }) };
    const result = await request("/recovery/reports", { method: "POST", body });
    setMessage(`Reported case #${result.id}; ${result.affected_booking_ids.length} bookings affected.`);
  }); };
  const select = row => run(async () => { setSelected(row); setOptions(await request(`/recovery/cases/${row.case_id}/bookings/${row.booking_id}/options`)); });
  const action = (suffix, body) => run(async () => { await request(`/recovery/cases/${selected.case_id}/bookings/${selected.booking_id}/${suffix}`, { method: "POST", ...(body ? { body } : {}) }); setSelected(null); setOptions([]); setMessage("Session updated."); });
  return <div className="workspace"><h2>Disruption recovery</h2>{message && <p role="status">{message}</p>}
    <form onSubmit={report}><label>Report type <select value={form.kind} onChange={e => setForm({ ...form, kind: e.target.value })}><option value="breakdown">Vehicle breakdown</option><option value="sickness">Instructor sickness</option><option value="emergency">Instructor emergency</option></select></label>{" "}
      <label>{form.kind === "breakdown" ? "Vehicle ID" : "Instructor ID"} <input required type="number" min="1" value={form.resource} onChange={e => setForm({ ...form, resource: e.target.value })} /></label>{" "}
      <label>From <input required type="datetime-local" value={form.start} onChange={e => setForm({ ...form, start: e.target.value })} /></label>{" "}
      {form.kind !== "breakdown" && <label>Until <input required type="datetime-local" value={form.end} onChange={e => setForm({ ...form, end: e.target.value })} /></label>}{" "}
      <label>Details <input required maxLength="240" value={form.details} onChange={e => setForm({ ...form, details: e.target.value })} /></label>{" "}<button>Report</button></form>
    {staff && <><h3>Unresolved bookings</h3>{queue.length === 0 ? <p>No unresolved bookings.</p> : <ul>{queue.map(row => <li key={`${row.case_id}-${row.booking_id}`}>Case {row.case_id}, session {row.session_id}, booking {row.booking_id}, {new Date(row.start_at).toLocaleString()} <button onClick={() => select(row)}>Review</button></li>)}</ul>}
      {selected && <section><h3>Options for session {selected.session_id}</h3><p>Approving updates every affected seat in this session.</p>{options.length === 0 ? <p>No compatible options found in the next 24 hours.</p> : <ol>{options.map((option, i) => <li key={i}>{new Date(option.start_at).toLocaleString()} — vehicle {option.vehicle_id}, instructor {option.instructor_id ?? "none"}{option.reserve ? " (emergency reserve)" : ""} <button onClick={() => {
        if (window.confirm("Have all affected learners agreed to any change of time, instructor, transmission or pickup?")) {
          action("approve", { vehicle_id: option.vehicle_id, instructor_id: option.instructor_id, start_at: option.start_at, learner_confirmation: true });
        }
      }}>Approve</button></li>)}</ol>}<button onClick={() => action("cancel")}>Cancel session for school</button></section>}</>}
  </div>;
}
