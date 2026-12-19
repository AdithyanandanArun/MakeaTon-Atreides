import { useEffect, useState } from "react";
export default function Logbook({ request }) {
  const [rows, show] = useState([]),
    [msg, set] = useState("");
  const load = () =>
    request("/fleet/logs")
      .then(show)
      .catch((e) => set(e.message));
  useEffect(() => {
    load();
  }, [request]);
  return (
    <section>
      <h2>Vehicle logbook</h2>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          const form = e.target;
          try {
            await request("/fleet/logs", {
              method: "POST",
              body: Object.fromEntries(
                [...new FormData(form)].filter(([, v]) => v !== ""),
              ),
            });
            form.reset();
            set("Entry saved");
            load();
          } catch (err) {
            set(err.message);
          }
        }}
      >
        <label>
          Vehicle ID
          <input type="number" name="vehicle_id" required />
        </label>
        <label>
          Record
          <select name="kind">
            {[
              "transmission",
              "insurance",
              "document",
              "assignment",
              "breakdown",
              "maintenance",
              "fuel",
              "odometer",
            ].map((k) => (
              <option key={k}>{k}</option>
            ))}
          </select>
        </label>
        <label>
          Details or document reference
          <input name="details" required />
        </label>
        <label>
          Expiry
          <input type="date" name="expires" />
        </label>
        <label>
          Odometer (km)
          <input type="number" name="odometer" />
        </label>
        <label>
          Fuel (L)
          <input type="number" step="0.01" name="litres" />
        </label>
        <button>Record entry</button>
      </form>
      <p role="status">{msg}</p>
      {rows.map((r) => (
        <article key={r.id}>
          #{r.vehicle_id} · {new Date(r.created_at).toLocaleDateString()} ·{" "}
          {r.kind} · {r.details} {r.expires && " · Expires " + r.expires}{" "}
          {r.odometer != null && r.odometer + " km"}{" "}
          {r.litres && r.litres + " L"}
        </article>
      ))}
    </section>
  );
}
