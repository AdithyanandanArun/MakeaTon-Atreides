import { Link } from "react-router-dom";
import { Action, Field, Heading, Panel, money, useData, when } from "./Desk";
const payroll = "/reports/payroll/";
const instructor = <Field name="instructor_id" type="number" min="1" />;
const adjust = (
  <>
    <Field name="amount_delta" label="Change (± ₹)" type="number" step=".01" />
    <Field name="reason" minLength={3} />
  </>
);
export default function Finance() {
  const [attendance, refreshAttendance, attendanceState] = useData(payroll + "staff/entries");
  const [settings, reload, info] = useData("/billing/settings");
  const [rates, refresh, progress] = useData(payroll + "rates");
  const [runs, load, state] = useData(payroll + "runs");
  return (
    <section>
      <Heading label="Payroll & tax">
        <Link className="desk-link" to="/operations?page=reports">
          Business reports
        </Link>
      </Heading>
      <Panel label="Staff attendance">
        {attendanceState}
        <Action path={payroll + "staff/punch-in"} label="Punch in" onDone={refreshAttendance} />
        <Action path={payroll + "staff/punch-out"} label="Punch out" onDone={refreshAttendance} />
        {attendance?.map((entry) => <details className="desk-item" key={entry.id}>
          <summary>#{entry.id} · Staff #{entry.staff_id} · {when(entry.punch_in_at)} – {entry.punch_out_at ? when(entry.punch_out_at) : "open"} · {entry.status} · {entry.minutes ?? "—"} worked minutes</summary>
          <p>{entry.flags.join(", ") || "No flags"}</p>
          {entry.breaks.map((b) => <div key={b.id}>Break: {when(b.start_at)} – {when(b.end_at)}
            {!entry.payout_id && <Action path={payroll + `staff/entries/${entry.id}/breaks/${b.id}`} method="DELETE" label="Remove break" onDone={refreshAttendance} />}
          </div>)}
          {!entry.payout_id && <><Action path={payroll + `staff/entries/${entry.id}/breaks`} label="Add unpaid break" onDone={refreshAttendance} reset>
            <Field name="start_at" type="datetime-local" /><Field name="end_at" type="datetime-local" />
          </Action>
          <Action path={payroll + `staff/entries/${entry.id}/correction`} label="Correct punch" onDone={refreshAttendance}>
            <Field name="punch_in_at" type="datetime-local" /><Field name="punch_out_at" type="datetime-local" /><Field name="reason" minLength={3} />
          </Action>
          <Action path={payroll + `staff/entries/${entry.id}/schedule`} method="PUT" label="Set expected shift" onDone={refreshAttendance}>
            <Field name="start_at" type="datetime-local" /><Field name="end_at" type="datetime-local" />
          </Action></>}
          {entry.status === "pending" && <><Action path={payroll + `staff/entries/${entry.id}/approve`} label="Approve" onDone={refreshAttendance} />
            <Action path={payroll + `staff/entries/${entry.id}/reject`} label="Reject" onDone={refreshAttendance}><Field name="note" /></Action></>}
        </details>)}
      </Panel>
      <Panel label="Invoice settings">
        {info}
        {settings && (
          <Action
            path="/billing/settings"
            method="PUT"
            label="Update supplier"
            onDone={reload}
          >
            {["supplier_name", "supplier_gstin", "address", "state_code"].map(
              (k) => (
                <Field
                  key={k}
                  name={k}
                  value={settings[k] || ""}
                  optional={k !== "supplier_name"}
                />
              ),
            )}
          </Action>
        )}
      </Panel>
      <Panel label="Correct an invoice">
        <Action
          path={(v) => "/billing/invoices/" + v.invoice_id + "/adjustments"}
          unique
          prepare={({ invoice_id, ...v }) => v}
          label="Record adjustment"
          reset
        >
          <Field name="invoice_id" type="number" />
          {adjust}
        </Action>
      </Panel>
      <Panel label="Instructor rates">
        {progress}
        <Action
          path={payroll + "rates"}
          label="Set hourly rate"
          onDone={refresh}
          reset
        >
          {instructor}
          <Field name="hourly_rate" type="number" min=".01" step=".01" />
          <Field name="effective_from" type="datetime-local" />
        </Action>
        {rates?.map((r) => (
          <p key={r.id}>
            Instructor #{r.instructor_id} · {money(r.hourly_rate)} / hour from{" "}
            {when(r.effective_from)}
          </p>
        ))}
      </Panel>
      <Panel label="Record actual teaching time">
        <Action path={payroll + "teaching"} label="Record time" unique reset>
          <Field name="booking_id" type="number" />
          <Field name="actual_minutes" type="number" min="1" max="600" />
        </Action>
      </Panel>
      <article className="desk-card">
        <h2>Calculate payroll</h2>
        <p className="desk-note">
          Choose a period ending just after the last eligible session. The end
          time is excluded.
        </p>
        <Action
          path={payroll + "runs"}
          label="Create pay run"
          unique
          onDone={load}
          reset
        >
          <Field name="start_at" type="datetime-local" />
          <Field name="end_at" type="datetime-local" />
        </Action>
      </article>
      {state}
      {runs?.length === 0 && <p className="empty-state">No pay runs yet.</p>}
      {runs?.map((r) => (
        <Panel
          key={r.id}
          label={
            "Run #" + r.id + " · " + money(r.totals.due) + " due · " + r.status
          }
        >
          <p>
            {when(r.start_at)} – {when(r.end_at)}
          </p>
          {r.instructors.map((i) => (
            <p className="desk-item" key={i.instructor_id}>
              Instructor #{i.instructor_id} · {i.teaching_minutes} min ·{" "}
              {money(i.paid)} paid · {money(i.due)} due
            </p>
          ))}
          <Action
            path={payroll + "runs/" + r.id + "/adjustments"}
            unique
            label="Record adjustment"
            onDone={load}
            reset
          >
            {instructor}
            {adjust}
          </Action>
          <Action
            path={payroll + "runs/" + r.id + "/payments"}
            unique
            label="Record payment"
            onDone={load}
            reset
            confirmText="Confirm this payment was made?"
          >
            {instructor}
            <Field name="amount" type="number" step=".01" />
            <Field
              name="method"
              choices={["bank_transfer", "cash", "upi", "card"]}
            />
            <Field name="reference" optional />
          </Action>
        </Panel>
      ))}
    </section>
  );
}
