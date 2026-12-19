import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import FleetPlus from "./FleetPlus";
import {
  Action,
  Field,
  Heading,
  Panel,
  money,
  title,
  useData,
  when,
} from "./Desk";

const amount = (
  <Field name="amount" label="Amount (₹)" type="number" min=".01" step=".01" />
);
const details = <Field name="details" label="Description" />;
function Investigation({ fine, load }) {
  const path = "/fleet/fines/" + fine.id;
  const [list, , status] = useData(fine.paid_at ? null : path + "/candidates");
  const [guess] = useData(fine.paid_at ? null : path + "/attribution");
  return (
    <div className="desk-item">
      <b>
        {fine.reference} · {money(fine.amount)}
      </b>{" "}
      · {when(fine.violation_at)}
      <p>{fine.details}</p>
      {fine.paid_at ? (
        <p>Paid · {fine.driver}</p>
      ) : (
        <>
          {status}
          <p className="desk-note">
            Possible drivers from usage and bookings. Verify before assigning
            responsibility.
          </p>
          {guess && (
            <p className="desk-note" role="note">
              Attribution: {guess.status.replace("_", " ")}. {guess.note}
            </p>
          )}
          {list?.map((c, i) => (
            <p key={i}>
              {c.driver ||
                "Student #" +
                  c.student_id +
                  " · Instructor #" +
                  c.instructor_id}{" "}
              · {c.status}
            </p>
          ))}
          <Action
            path={path + "/resolve"}
            label="Record decision"
            onDone={load}
            prepare={(v) => ({ ...v, paid: !!v.paid })}
          >
            <Field name="driver" value={fine.driver || ""} />
            {details}
            <label>
              Paid
              <input name="paid" type="checkbox" />
            </label>
          </Action>
        </>
      )}
    </div>
  );
}
export default function Garage() {
  const { user } = useAuth(),
    manager = ["admin", "manager"].includes(user.role),
    instructor = user.role === "instructor";
  const [vehicles, reload, status] = useData("/fleet/vehicles?page_size=100");
  const [params] = useSearchParams();
  const [selected, select] = useState(params.get("vehicle") || "");
  const vehicle = vehicles?.items.find(v => v.id === Number(selected)) || vehicles?.items[0];
  const id = vehicle?.id;
  const [data, load, info] = useData(
    id && !instructor ? "/fleet/operations?vehicle_id=" + id : null,
  );
  const [alerts, check] = useData(instructor ? null : "/fleet/alerts");
  const [cost, setCost] = useState("fuel");
  const refresh = () => {
    reload();
    load();
    check();
  };
  const withVehicle = {
    prepare: (v) => ({ ...v, vehicle_id: id }),
    onDone: refresh,
    reset: true,
  };
  const options =
    vehicles?.items.map((v) => [
      v.id,
      v.plate + (v.active ? "" : " · Offline"),
    ]) || [];
  return (
    <section>
      <Heading label="Fleet desk">
        <Link className="desk-link" to="/operations?page=fleet">
          Vehicle register
        </Link>
      </Heading>
      {status}
      {alerts?.length > 0 && (
        <Panel label={"Due within 30 days · " + alerts.length}>
          {alerts.map((a) => (
            <button
              className="desk-link"
              key={a.source + a.id}
              onClick={() => select(a.vehicle_id)}
            >
              {a.plate} · {a.kind} · {a.expires}
            </button>
          ))}
        </Panel>
      )}
      {vehicles && !id && <p>Add a vehicle to the register to start.</p>}
      {id > 0 && (
        <>
          <div className="desk-form">
            <Field
              name="vehicle"
              label="Select vehicle"
              choices={options}
              value={id}
              key={id}
              onChange={(e) => select(e.target.value)}
            />
          </div>
          <div key={id}>
            <Panel label="Report breakdown or incident" open={instructor}>
              <Action
                path="/fleet/incidents"
                {...withVehicle}
                label="Block vehicle"
                confirmText="Mark this vehicle unavailable and notify affected people?"
              >
                <Field
                  name="severity"
                  choices={["major", "minor", "critical"]}
                />
                {details}
              </Action>
            </Panel>
            {info}
            <FleetPlus vehicle={vehicle} id={id} manager={manager} instructor={instructor} />
            {data && (
              <>
                {data.incidents
                  .filter((i) => !i.resolved_at)
                  .map((i) => (
                    <article key={i.id} className="desk-card">
                      <h2>
                        Incident #{i.id} · {i.details}
                      </h2>
                      <p>Out of service since {when(i.created_at)}</p>
                      {data.affected.map((b) => (
                        <Action
                          key={b.id}
                          path={"/fleet/incidents/" + i.id + "/reassign"}
                          label="Reassign"
                          prepare={(v) => ({ ...v, booking_id: b.id })}
                          onDone={refresh}
                        >
                          <Field
                            name="vehicle_id"
                            label={
                              "Booking #" + b.id + " · " + when(b.start_at)
                            }
                            choices={vehicles.items
                              .filter(
                                (v) =>
                                  v.active &&
                                  v.id !== id &&
                                  v.category === b.category,
                              )
                              .map((v) => [v.id, v.plate])}
                          />
                        </Action>
                      ))}
                      {manager && (
                        <Action
                          path={"/fleet/incidents/" + i.id + "/resolve"}
                          label="Return to service"
                          onDone={refresh}
                          confirmText="Has this vehicle been cleared for service?"
                        >
                          <Field
                            name="details"
                            label="Repair and safety checks"
                          />
                        </Action>
                      )}
                    </article>
                  ))}
                <div className="desk-grid">
                  {[
                    ["Expenses", data.total],
                    ["Per completed lesson", data.cost_per_lesson],
                    ["Per recorded km", data.cost_per_recorded_km],
                  ].map(([k, v]) => (
                    <article key={k}>
                      <small>{k}</small>
                      <strong>{v == null ? "—" : money(v)}</strong>
                    </article>
                  ))}
                </div>
                <Panel label="Fuel & maintenance">
                  <Action
                    path="/fleet/expenses"
                    {...withVehicle}
                    reset={false}
                    label="Record expense"
                  >
                    <Field
                      name="category"
                      choices={[
                        "fuel",
                        "maintenance",
                        "repair",
                        "insurance",
                        "other",
                      ]}
                      value={cost}
                      onChange={(e) => setCost(e.target.value)}
                    />
                    {cost === "fuel" ? (
                      <>
                        <Field name="litres" type="number" step=".001" />
                        <Field
                          name="unit_price"
                          label="Price per litre"
                          type="number"
                          step=".01"
                        />
                        <Field name="odometer" type="number" />
                      </>
                    ) : (
                      <>
                        <Field name="parts" type="number" step=".01" optional />
                        <Field
                          name="labour"
                          type="number"
                          step=".01"
                          optional
                        />
                        <Field name="next_due" type="date" optional />
                      </>
                    )}
                    {amount}
                    {details}
                    <Field name="reference" optional />
                    <Field name="incident_id" type="number" optional />
                  </Action>
                  {data.expenses.map((e) => (
                    <div className="desk-item" key={e.id}>
                      <b>
                        {title(e.category)} · {money(e.amount)}
                      </b>{" "}
                      · {e.details} · {when(e.incurred_at)}
                      {manager && (
                        <Panel label="Correct expense">
                          <Action
                            path={"/fleet/expenses/" + e.id + "/correct"}
                            label="Save correction"
                            onDone={refresh}
                          >
                            {amount}
                            {details}
                            <Field name="reason" />
                            {e.category === "fuel" && (
                              <>
                                <Field
                                  name="litres"
                                  type="number"
                                  step=".001"
                                />
                                <Field
                                  name="unit_price"
                                  type="number"
                                  step=".01"
                                />
                              </>
                            )}
                          </Action>
                        </Panel>
                      )}
                    </div>
                  ))}
                </Panel>
                <Panel label="Papers & renewals">
                  <Action
                    path="/fleet/documents"
                    {...withVehicle}
                    label="Register paper"
                  >
                    <Field name="kind" label="Document type" />
                    <Field name="reference" />
                    <Field name="expires" type="date" />
                  </Action>
                  {data.documents.map((d) => (
                    <p key={d.id}>
                      {d.kind} · {d.reference} · {d.expires}{" "}
                      {!d.current && "· Replaced"}
                    </p>
                  ))}
                  {manager && (
                    <Action
                      path="/fleet/requirements"
                      label="Update category policy"
                      prepare={(v) => ({
                        ...v,
                        category: data.vehicle.category,
                        required: !!v.required,
                      })}
                      onDone={refresh}
                    >
                      <Field
                        name="kind"
                        label={
                          "Paper for all " +
                          title(data.vehicle.category) +
                          " vehicles"
                        }
                      />
                      <label>
                        Required
                        <input name="required" type="checkbox" />
                      </label>
                    </Action>
                  )}
                </Panel>
                <Panel label="Driver log">
                  <Action
                    path="/fleet/usage"
                    {...withVehicle}
                    label="Record usage"
                  >
                    <Field name="driver" />
                    <Field name="start_at" type="datetime-local" />
                    <Field name="end_at" type="datetime-local" />
                    <Field name="start_km" type="number" optional />
                    <Field name="end_km" type="number" optional />
                    <Field name="booking_id" type="number" optional />
                  </Action>
                  {data.usage.map((u) => (
                    <p key={u.id}>
                      {u.driver} · {when(u.start_at)} – {when(u.end_at)}
                    </p>
                  ))}
                </Panel>
                <Panel label="Traffic fines">
                  <Action
                    path="/fleet/fines"
                    {...withVehicle}
                    label="Open investigation"
                  >
                    <Field name="violation_at" type="datetime-local" />
                    <Field name="reference" />
                    {amount}
                    {details}
                  </Action>
                  {data.fines.map((f) => (
                    <Investigation key={f.id} fine={f} load={refresh} />
                  ))}
                </Panel>
              </>
            )}
          </div>
        </>
      )}
    </section>
  );
}
