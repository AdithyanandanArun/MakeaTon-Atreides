import { useCallback, useEffect, useRef, useState } from "react";
import { lessonTime } from "../utils/format";

export default function Recovery({ user, request }) {
  const [queue, setQueue] = useState([]);
  const [form, setForm] = useState({ kind: "breakdown", resource: "", start: "", end: "", details: "" });
  const [selected, setSelected] = useState(null);
  const [options, setOptions] = useState([]);
  const [transfers, setTransfers] = useState([]);
  const [proposal, setProposal] = useState(null);
  const [studentProposals, setStudentProposals] = useState([]);
  const [message, setMessage] = useState("");
  const staff = ["manager", "staff"].includes(user.role);
  const student = user.role === "student";
  const refresh = useCallback(async () => { if (staff) setQueue(await request("/recovery/queue")); if (student) setStudentProposals(await request("/recovery/student/proposals")); }, [request, staff, student]);
  useEffect(() => { refresh().catch(e => setMessage(e.message)); }, [refresh]);
  const running = useRef(false);
  const [busy, setBusy] = useState(false);
  const run = async fn => {
    if (running.current) return;
    running.current = true;
    setBusy(true);
    try {
      setMessage("");
      await fn();
      await refresh();
    } catch (e) {
      setMessage(e.message);
    } finally {
      running.current = false;
      setBusy(false);
    }
  };
  const report = e => { e.preventDefault(); run(async () => {
    const body = { kind: form.kind, details: form.details, start_at: new Date(form.start).toISOString(), ...(form.kind === "breakdown" ? { vehicle_id: Number(form.resource) } : { instructor_id: Number(form.resource), end_at: new Date(form.end).toISOString() }) };
    const result = await request("/recovery/reports", { method: "POST", body });
    setMessage(`Reported case #${result.id}; ${result.affected_booking_ids.length} bookings affected.`);
  }); };
  const select = row => run(async () => { setSelected(null); const base = `/recovery/cases/${row.case_id}/bookings/${row.booking_id}`; const [choices, offer, destinations] = await Promise.all([request(`${base}/options`), request(`${base}/proposal`), request(`${base}/transfer-options`)]); setOptions(choices); setProposal(offer); setTransfers(destinations); setSelected(row); });
  const action = (suffix, body) => run(async () => { await request(`/recovery/cases/${selected.case_id}/bookings/${selected.booking_id}/${suffix}`, { method: "POST", ...(body ? { body } : {}) }); setSelected(null); setOptions([]); setMessage("Session updated."); });
  if (student) return <div className="workspace"><h2>Lesson change requests</h2>{message && <p role="status">{message}</p>}
    {studentProposals.length === 0 ? <p className="empty-state">No lesson changes to review.</p> : studentProposals.map(item => <section key={item.proposal_id}>
      <h3>Recovery case {item.case_id}</h3><p>Current: {new Date(item.from.start_at).toLocaleString()}, vehicle {item.from.vehicle_id}, instructor {item.from.instructor_id ?? "none"}</p>
      <p>Proposed: {new Date(item.to.start_at).toLocaleString()}, vehicle {item.to.vehicle_id}, instructor {item.to.instructor_id ?? "none"}</p><p>Response: {item.decision}; proposal: {item.status}</p>
      {item.status === "pending" && item.decision === "pending" && ["accepted", "declined"].map(decision => <button key={decision} onClick={() => run(async () => { await request(`/recovery/student/proposals/${item.proposal_id}/consent`, { method: "POST", body: { decision } }); setMessage(`Response recorded: ${decision}.`); })}>{decision === "accepted" ? "Accept" : "Decline"}</button>)}
    </section>)}
  </div>;
  return <div className="workspace"><h2>Disruption recovery</h2>{message && <p role="status">{message}</p>}
    <form onSubmit={report}><label>Report type <select value={form.kind} onChange={e => setForm({ ...form, kind: e.target.value })}><option value="breakdown">Vehicle breakdown</option><option value="sickness">Instructor sickness</option><option value="emergency">Instructor emergency</option></select></label>{" "}
      <label>{form.kind === "breakdown" ? "Vehicle ID" : "Instructor ID"} <input required type="number" min="1" value={form.resource} onChange={e => setForm({ ...form, resource: e.target.value })} /></label>{" "}
      <label>From <input required type="datetime-local" value={form.start} onChange={e => setForm({ ...form, start: e.target.value })} /></label>{" "}
      {form.kind !== "breakdown" && <label>Until <input required type="datetime-local" value={form.end} onChange={e => setForm({ ...form, end: e.target.value })} /></label>}{" "}
      <label>Details <input required maxLength="240" value={form.details} onChange={e => setForm({ ...form, details: e.target.value })} /></label>{" "}<button disabled={busy}>Report</button></form>
    {staff && <><h3>Unresolved bookings</h3>{queue.length === 0 ? <p className="empty-state">Nothing to recover. All bookings are covered.</p> : <ul>{queue.map(row => <li key={`${row.case_id}-${row.booking_id}`}><strong>{lessonTime(row.start_at)}</strong> · booking #{row.booking_id} <small>(case {row.case_id})</small> <button disabled={busy} onClick={() => select(row)}>Review</button></li>)}</ul>}
      {selected && <section><h3>Options for session {selected.session_id}</h3><button disabled={busy} onClick={() => select(selected)}>Refresh responses</button><p>Session proposals cover every occupied seat. A transfer moves only booking {selected.booking_id}.</p>
        {proposal && <div><p>Proposal #{proposal.id}: {proposal.status}; {proposal.accepted_consents} of {proposal.required_consents} accepted.</p>
          {proposal.status === "pending" && proposal.pending_consents === 0 && <button disabled={busy} onClick={() => action("approve", {})}>Apply accepted proposal</button>}</div>}
        <h4>Transfer this learner to a shared session</h4>{transfers.length === 0 ? <p>No compatible shared sessions available.</p> : <ul>{transfers.map(option => <li key={option.session_id}><strong>{lessonTime(option.start_at)}</strong> · shared session #{option.session_id} · vehicle #{option.vehicle_id}{option.instructor_id ? ` · instructor #${option.instructor_id}` : ""} <button disabled={busy} onClick={() => run(async () => { const offer = await request(`/recovery/cases/${selected.case_id}/bookings/${selected.booking_id}/transfer-proposals`, { method: "POST", body: { target_session_id: option.session_id } }); setProposal(offer); setMessage("Transfer sent for learner consent."); })}>Propose transfer</button></li>)}</ul>}
        {options.length === 0 ? <p>No compatible options found in the next 24 hours.</p> : <ol>{options.map((option, i) => <li key={i}>{new Date(option.start_at).toLocaleString()} — vehicle {option.vehicle_id}, instructor {option.instructor_id ?? "none"}{option.reserve ? " (emergency reserve)" : ""} <button disabled={busy} onClick={() => run(async () => { const offer = await request(`/recovery/cases/${selected.case_id}/bookings/${selected.booking_id}/proposals`, { method: "POST", body: { vehicle_id: option.vehicle_id, instructor_id: option.instructor_id, start_at: option.start_at } }); setProposal(offer); setMessage("Proposal sent for learner consent."); })}>Propose</button></li>)}</ol>}<button disabled={busy} onClick={() => action("cancel")}>Cancel session for school</button></section>}</>}
  </div>;
}
