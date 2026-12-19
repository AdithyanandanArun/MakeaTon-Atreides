import { operationId } from "../../api/operationId";
import { reportQuery } from "../../app/businessDates";
import { useCallback, useEffect, useState } from "react";

const BASE = "/reports/payroll/staff";
const money = (amount) => new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" }).format(Number(amount || 0));
const fmt = (value) => (value ? new Date(value).toLocaleString() : "—");
const key = () => `payout-${operationId()}`;

/** Manager payroll: approve hours, set rate periods, pay staff once. Instructor hours need approval too. */
export default function PayrollPanel({ request, range }) {
  const [entries, setEntries] = useState([]);
  const [teaching, setTeaching] = useState([]);
  const [rates, setRates] = useState([]);
  const [payouts, setPayouts] = useState([]);
  const [rate, setRate] = useState({ staff_id: "", hourly_rate: "", effective_from: "" });
  const [payout, setPayout] = useState({ staff_id: "", method: "bank_transfer", reference: "" });
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const [e, t, r, p] = await Promise.all([
        request(`${BASE}/entries?limit=200`), request("/reports/payroll/teaching?approved=false"),
        request(`${BASE}/rates`), request(`${BASE}/payouts?limit=20`)]);
      setEntries(e); setTeaching(t); setRates(r); setPayouts(p);
    } catch (cause) {
      setMessage(cause.message || "Payroll could not be loaded.");
    }
  }, [request]);
  useEffect(() => { load(); }, [load]);

  async function act(path, body, done) {
    setBusy(true);
    setMessage("");
    try {
      await request(path, { method: "POST", ...(body ? { body } : {}) });
      setMessage(done);
    } catch (cause) {
      setMessage(cause.message || "That could not be completed.");
    } finally {
      setBusy(false);
      await load();
    }
  }
  const pending = entries.filter((entry) => entry.status === "pending");
  const approvedUnpaid = entries.filter((entry) => entry.status === "approved" && !entry.payout_id);
  const staffIds = [...new Set(approvedUnpaid.map((entry) => entry.staff_id))];

  return (
    <section aria-labelledby="payroll-title" className="space-y-6">
      <h2 id="payroll-title" className="text-xl font-semibold">Payroll approvals and payouts</h2>
      <p role="status" className="text-sm text-slate-600">{message}</p>

      <div className="space-y-2">
        <h3 className="font-semibold">Staff time awaiting approval</h3>
        {pending.length ? pending.map((entry) => (
          <div key={entry.id} className="flex flex-wrap items-center justify-between gap-2 border-b py-2 text-sm">
            <span>Staff #{entry.staff_id} · {fmt(entry.punch_in_at)} → {fmt(entry.punch_out_at)} · {entry.minutes ?? "open"} min
              {entry.correction_reason ? ` · corrected: ${entry.correction_reason}` : ""}
              {entry.flags.length ? ` · ⚠ ${entry.flags.join(", ")}` : ""}</span>
            <span className="flex gap-2">
              <button type="button" disabled={busy || entry.flags.length > 0} className="underline disabled:opacity-40"
                onClick={() => act(`${BASE}/entries/${entry.id}/approve`, null, "Time approved.")}>Approve</button>
              <button type="button" disabled={busy} className="underline"
                onClick={() => { const note = window.prompt("Reason for rejection"); if (note) act(`${BASE}/entries/${entry.id}/reject`, { note }, "Time rejected."); }}>Reject</button>
            </span>
          </div>
        )) : <p className="text-sm text-slate-600">Nothing awaiting approval.</p>}
      </div>

      <div className="space-y-2">
        <h3 className="font-semibold">Instructor hours awaiting approval</h3>
        {teaching.length ? teaching.map((record) => (
          <div key={record.id} className="flex justify-between gap-2 border-b py-2 text-sm">
            <span>Instructor #{record.instructor_id} · booking {record.booking_id} · {record.actual_minutes} min · {fmt(record.taught_at)}
              {record.payable ? "" : " · shared session, not separately paid"}</span>
            <button type="button" disabled={busy} className="underline"
              onClick={() => act(`/reports/payroll/teaching/${record.id}/approve`, null, "Hours approved.")}>Approve</button>
          </div>
        )) : <p className="text-sm text-slate-600">No unapproved instructor hours.</p>}
      </div>

      <form className="grid gap-2 sm:grid-cols-5" onSubmit={(event) => {
        event.preventDefault();
        act(`${BASE}/rates`, { staff_id: Number(rate.staff_id), hourly_rate: rate.hourly_rate,
          effective_from: new Date(rate.effective_from).toISOString() }, "Rate period added.");
      }}>
        <h3 className="font-semibold sm:col-span-5">Staff hourly rate periods</h3>
        <label className="text-sm">Staff ID<input required type="number" min="1" className="block w-full rounded border p-1"
          value={rate.staff_id} onChange={(e) => setRate({ ...rate, staff_id: e.target.value })} /></label>
        <label className="text-sm">Hourly rate<input required type="number" min="0.01" step="0.01" className="block w-full rounded border p-1"
          value={rate.hourly_rate} onChange={(e) => setRate({ ...rate, hourly_rate: e.target.value })} /></label>
        <label className="text-sm">Effective from<input required type="datetime-local" className="block w-full rounded border p-1"
          value={rate.effective_from} onChange={(e) => setRate({ ...rate, effective_from: e.target.value })} /></label>
        <button disabled={busy} className="self-end rounded-lg bg-slate-900 px-3 py-1 text-white">Add rate</button>
        <ul className="text-sm sm:col-span-5">
          {rates.map((r) => <li key={r.id}>Staff #{r.staff_id}: {money(r.hourly_rate)}/h · {fmt(r.effective_from)} → {r.effective_to ? fmt(r.effective_to) : "current"}</li>)}
        </ul>
      </form>

      <form className="grid gap-2 sm:grid-cols-5" onSubmit={(event) => {
        event.preventDefault();
        const period = new URLSearchParams(reportQuery(range));
        act(`${BASE}/payouts`, { staff_id: Number(payout.staff_id), start_at: period.get("start_at"),
          end_at: period.get("end_at"), method: payout.method, reference: payout.reference || null,
          idempotency_key: key() }, "Payout recorded.");
      }}>
        <h3 className="font-semibold sm:col-span-5">Pay approved staff time for the selected report period</h3>
        <label className="text-sm">Staff<select required className="block w-full rounded border p-1"
          value={payout.staff_id} onChange={(e) => setPayout({ ...payout, staff_id: e.target.value })}>
          <option value="">Choose…</option>{staffIds.map((id) => <option key={id} value={id}>Staff #{id}</option>)}</select></label>
        <label className="text-sm">Method<select className="block w-full rounded border p-1"
          value={payout.method} onChange={(e) => setPayout({ ...payout, method: e.target.value })}>
          {["bank_transfer", "upi", "cash", "card"].map((m) => <option key={m}>{m}</option>)}</select></label>
        <label className="text-sm">Reference<input className="block w-full rounded border p-1"
          value={payout.reference} onChange={(e) => setPayout({ ...payout, reference: e.target.value })} /></label>
        <button disabled={busy} className="self-end rounded-lg bg-slate-900 px-3 py-1 text-white">Pay out</button>
        <ul className="text-sm sm:col-span-5">
          {payouts.map((p) => <li key={p.id}>Staff #{p.staff_id}: {money(p.amount)} · {p.minutes} min · {p.method} · {fmt(p.paid_at)}</li>)}
        </ul>
      </form>
    </section>
  );
}
