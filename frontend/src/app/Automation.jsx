import { useCallback, useEffect, useState } from "react";

const json = body => ({ method: "PUT", headers: { "Content-Type": "application/json" }, body });
const post = body => ({ method: "POST", headers: { "Content-Type": "application/json" }, body });
const when = value => (value ? new Date(value).toLocaleString() : "—");

function useLoad(request, path, enabled = true) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const reload = useCallback(
    () => (enabled ? request(path).then(setData).catch(e => setError(e.message)) : Promise.resolve()),
    [request, path, enabled],
  );
  useEffect(() => { reload(); }, [reload]);
  return [data, error, reload, setError];
}

function Reservation({ item, request, done, setError, staff = false }) {
  const [scheduled, setScheduled] = useState("");
  const [saved, setSaved] = useState("");
  async function schedule() {
    try {
      setError("");
      const result = await request(`/automation/bookings/${item.id}/call`,
        json({ scheduled_at: new Date(scheduled).toISOString() }));
      setSaved(when(result.scheduled_at));
    } catch (error) { setError(error.message); }
  }
  const act = action =>
    request(`/automation/bookings/${item.id}/action`, post({ action })).then(done).catch(e => setError(e.message));
  return (
    <li>
      Booking #{item.booking_id} · {item.status}
      {item.status === "provisional" && <> · held until {when(item.expires_at)}</>}
      {item.followup_note && <> · {item.followup_note}</>}
      {item.status === "provisional" && (
        <>
          {staff && <div>
            <label>Confirmation call (local time) <input type="datetime-local" value={scheduled}
              onChange={event => { setScheduled(event.target.value); setSaved(""); }} /></label>
            <button type="button" disabled={!scheduled} onClick={schedule}>Schedule call</button>
            {saved && <span role="status">Scheduled for {saved}</span>}
          </div>}
          <button type="button" onClick={() => act("confirm")}>Confirm</button>{" "}
          <button type="button" onClick={() => act("cancel")}>Cancel lesson</button>
        </>
      )}
    </li>
  );
}

function StudentView({ request }) {
  const [setting, error, reload, setError] = useLoad(request, "/automation/me");
  const save = patch =>
    request("/automation/me", json({ opted_in: setting.opted_in, call_consent: setting.call_consent, ...patch }))
      .then(reload).catch(e => setError(e.message));
  if (error) return <p role="alert">{error}</p>;
  if (!setting) return <p role="status">No automatic booking has been set up for you yet. Ask the school office.</p>;
  return (
    <section aria-label="Automatic booking">
      <p>Book by {when(setting.deadline_at)} · status: {setting.state}</p>
      <label>
        <input type="checkbox" checked={setting.opted_in} onChange={e => save({ opted_in: e.target.checked })} />{" "}
        Book a lesson for me automatically
      </label>
      <br />
      <label>
        <input type="checkbox" checked={setting.call_consent} disabled={!setting.opted_in}
          onChange={e => save({ call_consent: e.target.checked })} />{" "}
        Call me to confirm (otherwise confirm here)
      </label>
      {setting.reservation && (
        <ul><Reservation item={setting.reservation} request={request} done={reload} setError={setError} /></ul>
      )}
    </section>
  );
}

function StaffView({ request }) {
  const [rows, error, reload, setError] = useLoad(request, "/automation/students");
  const [followups, , reloadFollowups] = useLoad(request, "/automation/bookings?followup_only=true");
  const [form, setForm] = useState({ student_id: "", category: "four_wheeler", route_id: "", deadline_at: "", pickup: "", dropoff: "" });
  const field = name => ({ value: form[name], onChange: e => setForm({ ...form, [name]: e.target.value }) });
  const submit = e => {
    e.preventDefault();
    const { student_id, route_id, deadline_at, pickup, dropoff, category } = form;
    request(`/automation/students/${Number(student_id)}`, json({
      category, route_id: Number(route_id), deadline_at: new Date(deadline_at + ":00+05:30").toISOString(),
      pickup: pickup || null, dropoff: dropoff || null,
    })).then(() => Promise.all([reload(), reloadFollowups()])).catch(err => setError(err.message));
  };
  return (
    <>
      {error && <p role="alert">{error}</p>}
      <form onSubmit={submit} aria-label="Set automatic booking deadline">
        <label>Student ID <input required inputMode="numeric" {...field("student_id")} /></label>{" "}
        <label>Category{" "}
          <select {...field("category")}><option value="four_wheeler">Four wheeler</option><option value="two_wheeler">Two wheeler</option></select>
        </label>{" "}
        <label>Route ID <input required inputMode="numeric" {...field("route_id")} /></label>{" "}
        <label>Pickup <input {...field("pickup")} /></label>{" "}
        <label>Drop-off <input {...field("dropoff")} /></label>{" "}
        <label>Book by (IST) <input required type="datetime-local" {...field("deadline_at")} /></label>{" "}
        <button type="submit">Save and re-arm</button>
      </form>
      <h2>Needs follow-up</h2>
      <ul>
        {(followups || []).map(item => (
          <li key={item.id}>
            <b>Student {item.student_id}</b>
            <ul><Reservation staff item={item} request={request} setError={setError}
              done={() => Promise.all([reload(), reloadFollowups()])} /></ul>
          </li>
        ))}
        {followups?.length === 0 && <li>Nothing waiting.</li>}
      </ul>
      <h2>Students</h2>
      <table>
        <thead><tr><th>Student</th><th>Deadline</th><th>Opted in</th><th>Calls</th><th>State</th></tr></thead>
        <tbody>
          {(rows || []).map(r => (
            <tr key={r.student_id}>
              <td>{r.student_id}</td><td>{when(r.deadline_at)}</td>
              <td>{r.opted_in ? "Yes" : "No"}</td><td>{r.call_consent ? "Yes" : "No"}</td><td>{r.state}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}

export default function Automation({ user, request }) {
  return user.role === "student" ? <StudentView request={request} /> : <StaffView request={request} />;
}
