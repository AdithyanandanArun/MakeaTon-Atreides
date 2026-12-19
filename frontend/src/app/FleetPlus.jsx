import useFleetRefresh from '../features/fleet/useFleetRefresh';
import VehicleCard from '../features/fleet/VehicleCard';
import { useState } from "react";
import { Action, Field, Panel, api, money, title, today, useData, when } from "./Desk";
import { baseUrl } from "../api/client";

const PARTS = {
  fuel_efficiency: "Fuel efficiency",
  service_adherence: "Service adherence",
  cost_per_km: "Running cost per km",
  breakdown_frequency: "Breakdown frequency",
  downtime: "Downtime",
};

function Scores({ id, manager, vehicle }) {
  const [rows, reload, status] = useData("/fleet/scores?vehicle_id=" + id);
  const [targets, reloadTargets] = useData(manager ? "/fleet/score-targets" : null);
  useFleetRefresh(reload);
  const row = rows?.[0];
  const cat = row?.category;
  const t = targets?.[cat] || {};
  return (
    <>
    <VehicleCard vehicle={vehicle} score={row} />
    <Panel label="Vehicle score (last 90 days)">
      {status}
      {row && (
        <>
          <p>
            <strong>
              {row.status === "scored" ? Number(row.rating).toFixed(1) + " / 5" : "Insufficient data"}
            </strong>{" "}
            · Downtime: {row.downtime_hours} hours
          </p>
          {Object.entries(row.components).map(([key, c]) => (
            <p key={key}>
              {PARTS[key] || key} ({typeof row.weights?.[key] === "number" ? row.weights[key] : "—"}%):{" "}
              {c.status === "scored"
                ? `${c.value} ${c.unit} (target ${c.target}) → ${(c.score / 20).toFixed(1)} / 5`
                : `Insufficient data. ${c.reason}`}
            </p>
          ))}
        </>
      )}
      {manager && row && (
        <Action
          key={cat + JSON.stringify(t)}
          path="/fleet/score-targets"
          method="PUT"
          label="Save targets"
          prepare={(v) => ({ ...v, category: cat })}
          onDone={() => { reload(); reloadTargets(); }}
        >
          <p>Score weights must total 100%.</p>
          <Field name="fuel_weight" label="Fuel weight (%)" type="number" step=".01" value={t.fuel_weight} />
          <Field name="service_weight" label="Service weight (%)" type="number" step=".01" value={t.service_weight} />
          <Field name="cost_weight" label="Cost weight (%)" type="number" step=".01" value={t.cost_weight} />
          <Field name="breakdown_weight" label="Breakdown weight (%)" type="number" step=".01" value={t.breakdown_weight} />
          <Field name="downtime_weight" label="Downtime weight (%)" type="number" step=".01" value={t.downtime_weight} />
          <Field name="max_downtime_hours" label="Target maximum downtime (hours per period)" type="number" step=".01" value={t.max_downtime_hours} />
          <Field name="fuel_km_per_litre" label="Target km per litre" type="number" step=".01" value={t.fuel_km_per_litre} />
          <Field name="service_adherence_pct" label="Target services on time (%)" type="number" step=".01" value={t.service_adherence_pct} />
          <Field name="max_cost_per_km" label="Max cost per km (₹)" type="number" step=".01" value={t.max_cost_per_km} />
          <Field name="max_breakdowns_per_1000km" label="Max breakdowns per 1000 km" type="number" step=".01" value={t.max_breakdowns_per_1000km} />
        </Action>
      )}
    </Panel>
    </>
  );
}

function Claim({ c, manager, done }) {
  const decide = (name, label, body) => (
    <Action path={`/fleet/reimbursements/${c.id}/${name}`} label={label} onDone={done}>
      {body}
    </Action>
  );
  const reason = <Field name="reason" label="Reason" />;
  return (
    <div className="desk-item">
      <b>{title(c.category)} · {money(c.amount)}</b> · {c.expense_date} · {title(c.status)}
      <p>
        Booking #{c.booking_id} · {c.description}{" "}
        <a href={`${baseUrl}/api/v1/fleet/reimbursements/${c.id}/receipt`}>Receipt</a>
      </p>
      {c.decision_reason && <p role="note">Manager note: {c.decision_reason}</p>}
      {c.status === "needs_correction" && <Resubmit claim={c} done={done} />}
      {manager && c.status === "pending" && (
        <>
          {decide("approve", "Approve")}
          {decide("reject", "Reject", reason)}
          {decide("request-correction", "Ask for correction", reason)}
        </>
      )}
      {manager && c.status === "approved" &&
        decide("reimburse", "Mark reimbursed", <Field name="payment_reference" label="Payment reference" />)}
    </div>
  );
}

// Multipart form: Action only sends JSON, so uploads post FormData directly.
function Upload({ path, label, children, done, reset = true }) {
  const [note, setNote] = useState(null);
  const [busy, setBusy] = useState(false);
  async function submit(e) {
    e.preventDefault();
    if (busy) return;
    const form = e.currentTarget;
    const body = new FormData(form);
    for (const [k, v] of [...body]) if (v === "" || (v instanceof File && !v.size)) body.delete(k);
    setBusy(true);
    setNote(null);
    try {
      await api(path, { method: "POST", body });
      if (reset) form.reset();
      setNote({ message: "Saved" });
      done?.();
    } catch (err) {
      setNote({ error: true, message: err.message });
    } finally {
      setBusy(false);
    }
  }
  return (
    <form className="desk-form" onSubmit={submit}>
      {children}
      <button className="primary" disabled={busy}>{busy ? "Saving…" : label}</button>
      {note && <p role={note.error ? "alert" : "status"}>{note.message}</p>}
    </form>
  );
}

const receipt = (optional) => (
  <label>
    Receipt (PDF, JPEG or PNG){optional && " (optional)"}
    <input name="receipt" type="file" accept=".pdf,.jpg,.jpeg,.png" required={!optional} />
  </label>
);

function Resubmit({ claim, done }) {
  return (
    <Upload path={`/fleet/reimbursements/${claim.id}/resubmit`} label="Resubmit" done={done} reset={false}>
      <Field name="amount" type="number" step=".01" min=".01" value={claim.amount} />
      <Field name="description" value={claim.description} />
      {receipt(true)}
    </Upload>
  );
}

function Reimbursements({ manager }) {
  const [claims, reload, status] = useData("/fleet/reimbursements");
  const [category, setCategory] = useState("fuel");
  return (
    <Panel label="Reimbursements" open>
      <Upload path="/fleet/reimbursements" label="Submit claim" done={reload}>
        <Field name="booking_id" label="Attended session (booking #)" type="number" min="1" />
        <Field name="category" choices={["fuel", "toll", "parking", "other"]} value={category}
          onChange={(e) => setCategory(e.target.value)} />
        <Field name="amount" label="Amount (₹)" type="number" step=".01" min=".01" />
        <Field name="expense_date" type="date" max={today()} />
        {category === "fuel" && (
          <>
            <Field name="litres" type="number" step=".001" min=".001" optional />
            <Field name="odometer" type="number" min="0" optional />
          </>
        )}
        <Field name="description" />
        {receipt(false)}
      </Upload>
      {status}
      {claims?.map((c) => <Claim key={c.id} c={c} manager={manager} done={reload} />)}
    </Panel>
  );
}

function Turns() {
  const [booking, setBooking] = useState("");
  const [turns, reload, status] = useData(booking ? "/fleet/turns?booking_id=" + booking : null);
  return (
    <Panel label="Driving turns">
      <Field name="booking" label="Booking #" type="number" min="1" value={booking}
        onChange={(e) => setBooking(e.target.value)} />
      {booking && (
        <Action path="/fleet/turns" label="Start turn (now)" onDone={reload}
          prepare={(v) => ({ ...v, booking_id: Number(booking) })}>
          <Field name="role" choices={["student", "instructor"]} />
        </Action>
      )}
      {status}
      {turns?.map((t) => (
        <div className="desk-item" key={t.id}>
          {title(t.role)} · {when(t.started_at)} – {t.ended_at ? when(t.ended_at) : "driving now"}
          {!t.ended_at && (
            <Action path={`/fleet/turns/${t.id}/end`} label="End turn" onDone={reload}>
              <></>
            </Action>
          )}
        </div>
      ))}
    </Panel>
  );
}

export default function FleetPlus({ id, manager, instructor, vehicle }) {
  return (
    <>
      {!instructor && <Scores vehicle={vehicle} id={id} manager={manager} />}
      <Reimbursements manager={manager} />
      <Turns />
    </>
  );
}
