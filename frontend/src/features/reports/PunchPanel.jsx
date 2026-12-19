import { useCallback, useEffect, useState } from "react";
import { apiRequest } from "../../api/client";

const BASE = "/reports/payroll/staff";
const fallback = (path, options) => apiRequest("/api/v1" + path, options);
const fmt = (value) => (value ? new Date(value).toLocaleString() : "—");
const FLAGS = { missed_punch_out: "Missed punch-out", overlap: "Overlaps another entry" };

/** Standalone staff punch clock. Mount anywhere; pass `request` to reuse the app's API wrapper. */
export default function PunchPanel({ staffId, request = fallback }) {
  const [entries, setEntries] = useState([]);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [breakId, setBreakId] = useState(null);
  const [fix, setFix] = useState(null);

  const load = useCallback(async () => {
    try {
      setEntries(await request(`${BASE}/entries?limit=20&staff_id=${staffId}`));
    } catch (cause) {
      setMessage(cause.message || "Time entries could not be loaded.");
    }
  }, [request, staffId]);
  useEffect(() => { load(); }, [load]);

  const open = entries.find((entry) => !entry.punch_out_at);
  async function act(path, options, done) {
    setBusy(true);
    setMessage("");
    try {
      await request(`${BASE}${path}`, { method: "POST", ...options });
      setFix(null);
      setBreakId(null);
      setMessage(done);
    } catch (cause) {
      setMessage(cause.message || "That could not be completed.");
    } finally {
      setBusy(false);
      await load();
    }
  }
  const local = (value) => value ? new Date(new Date(value) - new Date(value).getTimezoneOffset() * 60000).toISOString().slice(0, 16) : "";

  return (
    <section aria-labelledby="punch-title" className="space-y-3 rounded-xl border border-slate-200 bg-white p-4">
      <h2 id="punch-title" className="text-xl font-semibold">Time clock</h2>
      <p role="status" className="text-sm text-slate-600">
        {message || (open ? `Punched in since ${fmt(open.punch_in_at)}.` : "You are punched out.")}
      </p>
      <button type="button" disabled={busy} className="rounded-lg bg-slate-900 px-4 py-2 text-white disabled:opacity-50"
        onClick={() => open
          ? act("/punch-out", {}, "Punched out. Awaiting manager approval.")
          : act("/punch-in", {}, "Punched in.")}>
        {open ? "Punch out" : "Punch in"}
      </button>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="bg-slate-50"><tr>
            <th className="p-2">In</th><th className="p-2">Out</th><th className="p-2">Minutes</th>
            <th className="p-2">Status</th><th className="p-2">Flags</th><th className="p-2"><span className="sr-only">Actions</span></th>
          </tr></thead>
          <tbody>
            {entries.length ? entries.map((entry) => (
              <tr key={entry.id} className="border-t border-slate-100">
                <td className="p-2">{fmt(entry.punch_in_at)}</td>
                <td className="p-2">{fmt(entry.punch_out_at)}</td>
                <td className="p-2">{entry.minutes ?? "—"}</td>
                <td className="p-2 capitalize">{entry.status}{entry.payout_id ? " · paid" : ""}</td>
                <td className="p-2 text-amber-800">{entry.flags.map((flag) => FLAGS[flag] || flag).join(", ")}</td>
                <td className="p-2">
                  {!entry.payout_id && <button type="button" className="block underline py-2" onClick={() => { setFix(null); setBreakId(entry.id); }}>Record break</button>}
                  {!entry.payout_id && (
                    <button type="button" className="underline" onClick={() => { setBreakId(null); setFix({
                      id: entry.id, punch_in_at: local(entry.punch_in_at),
                      punch_out_at: local(entry.punch_out_at || new Date()), reason: "" }); }}>
                      Request correction
                    </button>
                  )}
                </td>
              </tr>
            )) : <tr><td colSpan="6" className="p-3 text-slate-600">No time entries yet.</td></tr>}
          </tbody>
        </table>
      </div>
      {breakId && <form className="grid gap-2 sm:grid-cols-3" onSubmit={(event) => {
        event.preventDefault();
        const fields = new FormData(event.currentTarget);
        act(`/entries/${breakId}/breaks`, { body: {
          start_at: new Date(fields.get("start")).toISOString(),
          end_at: new Date(fields.get("end")).toISOString(),
        } }, "Break recorded.");
      }}>
        <label>Break start<input required type="datetime-local" name="start" /></label>
        <label>Break end<input required type="datetime-local" name="end" /></label>
        <div><button disabled={busy} className="p-2 underline">Save break</button>
          <button type="button" onClick={() => setBreakId(null)}>Cancel</button></div>
      </form>}
      {fix && (
        <form className="grid gap-2 sm:grid-cols-4" onSubmit={(event) => {
          event.preventDefault();
          act(`/entries/${fix.id}/correction`, { body: {
            punch_in_at: new Date(fix.punch_in_at).toISOString(),
            punch_out_at: new Date(fix.punch_out_at).toISOString(), reason: fix.reason } },
          "Correction submitted for approval.");
        }}>
          <label className="text-sm">In<input type="datetime-local" required className="block w-full rounded border p-1"
            value={fix.punch_in_at} onChange={(e) => setFix({ ...fix, punch_in_at: e.target.value })} /></label>
          <label className="text-sm">Out<input type="datetime-local" required className="block w-full rounded border p-1"
            value={fix.punch_out_at} onChange={(e) => setFix({ ...fix, punch_out_at: e.target.value })} /></label>
          <label className="text-sm">Reason<input required minLength={3} className="block w-full rounded border p-1"
            value={fix.reason} onChange={(e) => setFix({ ...fix, reason: e.target.value })} /></label>
          <div className="flex items-end gap-2">
            <button disabled={busy} className="rounded-lg bg-slate-900 px-3 py-1 text-white">Submit</button>
            <button type="button" onClick={() => setFix(null)}>Cancel</button>
          </div>
        </form>
      )}
    </section>
  );
}
