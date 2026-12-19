import { useEffect, useState } from "react";

const fields = [
  ["car_minutes", "Car lesson (minutes)"], ["scooter_minutes", "Scooter lesson (minutes)"],
  ["refresher_minutes", "Refresher lesson (minutes)"], ["car_capacity", "Car capacity"],
  ["scooter_capacity", "Scooter capacity"], ["turnaround_minutes", "Turnaround (minutes)"],
  ["cancellation_minutes", "Cancellation notice (minutes)"],
  ["travel_before_minutes", "Travel before lesson (minutes)"],
  ["travel_after_minutes", "Travel after lesson (minutes)"],
];
const reserves = [["emergency_vehicle_ids", "Emergency vehicle IDs"], ["emergency_instructor_ids", "Emergency instructor IDs"]];

export default function SchoolPolicy({ user, request }) {
  const [form, setForm] = useState(null);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [saving, setSaving] = useState(false);
  const manager = user.role === "manager";
  useEffect(() => {
    let active = true;
    request("/scheduling/policy").then(data => {
      if (active) setForm({ ...data, emergency_vehicle_ids: data.emergency_vehicle_ids.join(", "), emergency_instructor_ids: data.emergency_instructor_ids.join(", ") });
    }).catch(e => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [request]);
  const change = (name, value) => setForm(current => ({ ...current, [name]: value }));
  const save = async e => {
    e.preventDefault();
    setError(""); setMessage("");
    const body = { ...form };
    for (const [name] of fields) body[name] = Number(body[name]);
    for (const [name] of reserves) {
      const value = body[name].trim();
      if (value && !/^\d+(\s*,\s*\d+)*$/.test(value)) { setError("Reserve IDs must be comma-separated positive numbers."); return; }
      body[name] = value ? value.split(",").map(Number) : [];
    }
    setSaving(true);
    try {
      const data = await request("/scheduling/policy", { method: "PUT", headers: { "Content-Type": "application/json" }, body });
      setForm({ ...data, emergency_vehicle_ids: data.emergency_vehicle_ids.join(", "), emergency_instructor_ids: data.emergency_instructor_ids.join(", ") });
      setMessage("Policy saved.");
    } catch (err) { setError(err.message); } finally { setSaving(false); }
  };
  if (!form) return <p role={error ? "alert" : "status"}>{error || "Loading school policy…"}</p>;
  return <section aria-label="School policy">
    {error && <p role="alert">{error}</p>}{message && <p role="status">{message}</p>}
    <form onSubmit={save}>
      <fieldset disabled={!manager || saving}>
        <legend>Operations settings</legend>
        {fields.map(([name, label]) => <p key={name}><label>{label} <input required type="number" min={name.includes("capacity") || ["car_minutes", "scooter_minutes", "refresher_minutes"].includes(name) ? 1 : 0} step="1" value={form[name]} onChange={e => change(name, e.target.value)} /></label></p>)}
        {[ ["opens", "Opens"], ["closes", "Closes"] ].map(([name, label]) => <p key={name}><label>{label} <input required type="time" value={form[name].slice(0, 5)} onChange={e => change(name, e.target.value)} /></label></p>)}
        {reserves.map(([name, label]) => <p key={name}><label>{label} <input value={form[name]} onChange={e => change(name, e.target.value)} placeholder="e.g. 1, 2" /></label></p>)}
        {manager && <button type="submit">{saving ? "Saving…" : "Save policy"}</button>}
      </fieldset>
    </form>
    {!manager && <p>Only managers can change these settings.</p>}
  </section>;
}
