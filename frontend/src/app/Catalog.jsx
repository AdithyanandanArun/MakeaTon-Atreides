import {Packages} from './Training';
import {RoutePlus, StopEditor} from '../features/routes/RoutePlus';
import { useState, useEffect } from "react";

const categories = ["two_wheeler", "four_wheeler"];
const definitions = {
  courses: {
    name: "Name",
    category: [...categories, "combined"],
    price: "Price (₹)",
    duration_days: "Duration in days",
    lesson_count: "Practical lessons",
    minutes: "Minutes per practical",
    simulator_sessions: "Simulator sessions",
    theory_count: "Theory sessions",
    pricing_unit: ["package", "per_lesson"],
    included_services: "Included services",
    theory_components: "Theory topics",
    curriculum: "Curriculum",
    requirements: "Requirements",
    additional: "Add-on package",
    active: "Active",
  },
  routes: {
    name: "Route name",
    categories: "Vehicle types",
    pickups: "Pickup points",
    dropoffs: "Drop-off points",
    checkpoints: "Checkpoints",
    distance_km: "Distance (km)",
    duration_minutes: "Minutes",
    difficulty: ["beginner", "intermediate", "advanced"],
    active: "Active",
  },
  instructors: {
    id: "Instructor account ID",
    qualifications: "Qualifications",
    categories: "Vehicle types",
    weekdays: "Working days",
    opens: "Start (IST)",
    closes: "End (IST)",
    leave: "Leave dates (YYYY-MM-DD)",
    active: "Available",
  },
};
const multi = ["included_services","theory_components","leave", "checkpoints", "pickups", "dropoffs"];
const numbers = ["minutes","simulator_sessions","theory_count",
  "price",
  "lesson_count",
  "duration_days",
  "distance_km",
  "duration_minutes",
  "id",
];
export const label = (s) =>
  s.replaceAll("_", " ").replace(/^./, (x) => x.toUpperCase());
export default function Catalog({ page, request, user }) {
  const [rows, setRows] = useState([]),
    [edit, setEdit] = useState(null),
    [message, set] = useState(""),
    [stops, setStops] = useState([]);
  const fields = definitions[page],
    admin = ["manager", "staff"].includes(user.role) || (user.role === "instructor" && page === "routes");
  const load = () =>
    request("/" + page)
      .then(setRows)
      .catch((e) => set(e.message));
  useEffect(() => {
    load();
  }, [page, request]);
  async function save(e) {
    e.preventDefault();
    const f = new FormData(e.target),
      body = {};
    for (const k in fields) {
      const v = f.get(k);
      body[k] = ["active", "additional"].includes(k)
        ? f.has(k)
        : k === "categories"
          ? f.getAll(k)
          : k === "weekdays"
            ? f.getAll(k).map(Number)
            : multi.includes(k)
              ? v
                  .split(",")
                  .map((s) => s.trim())
                  .filter(Boolean)
              : numbers.includes(k)
                ? Number(v)
                : v;
    }
    if(page==="courses"){
      const version=edit.current_version;
      body.lesson_types=[{type:"practical",count:body.lesson_count,duration_minutes:body.minutes},
        {type:"theory",count:body.theory_count,duration_minutes:Number(f.get("class_minutes"))},
        {type:"simulator",count:body.simulator_sessions,duration_minutes:Number(f.get("sim_minutes"))}].filter(t=>t.count);
      body.prerequisites=f.getAll("prerequisites");
      body.curriculum_items=version?.curriculum_items || [];
      delete body.minutes; delete body.theory_count;
    }
    if (page === "routes") body.stops = stops.map(s => ({...s, latitude: Number(s.latitude), longitude: Number(s.longitude)}));
    const update = edit?.id && page !== "instructors";
    try {
      await request("/" + page + (update ? "/" + edit.id : ""), {
        method: update ? "PUT" : "POST",
        body,
      });
      setEdit(null);
      set("Saved");
      load();
    } catch (e) {
      set(e.message);
    }
  }
  return (
    <>
      {page === "routes" && <RoutePlus request={request} user={user}/>}
      {page==="courses" && user.role!=="instructor" && <Packages rows={rows} user={user}/>}
      {admin && (
        <button
          onClick={() => {
            setEdit({});
            setStops([]);
            set("");
          }}
        >
          Add {page.slice(0, -1)}
        </button>
      )}
      {message && <p role="status">{message}</p>}
      {edit && (
        <form onSubmit={save} key={edit.id || "new"}>
          {Object.entries(fields).map(([k, title]) => {
            const choices =
              k === "categories"
                ? categories
                : k === "weekdays"
                  ? ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
                  : null;
            if (choices)
              return (
                <fieldset key={k}>
                  <legend>{title}</legend>
                  {choices.map((c, i) => {
                    const val = k === "weekdays" ? i : c;
                    return (
                      <label key={c}>
                        <input
                          type="checkbox"
                          name={k}
                          value={val}
                          defaultChecked={edit[k]?.includes(val)}
                        />
                        {label(c)}
                      </label>
                    );
                  })}
                </fieldset>
              );
            if (Array.isArray(title))
              return (
                <label key={k}>
                  {label(k)}
                  <select name={k} defaultValue={edit[k] ?? edit.current_version?.[k] ?? (k==="minutes" ? edit.current_version?.lesson_types.find(t=>t.type==="practical")?.duration_minutes ?? 45 : k==="theory_count" ? edit.current_version?.lesson_types.find(t=>t.type==="theory")?.count ?? 0 : k==="simulator_sessions"?0:"")}>
                    {title.map((x) => (
                      <option key={x} value={x}>
                        {label(x)}
                      </option>
                    ))}
                  </select>
                </label>
              );
            if (["active", "additional"].includes(k))
              return (
                <label key={k}>
                  <input
                    name={k}
                    type="checkbox"
                    defaultChecked={edit[k] ?? k === "active"}
                  />
                  {title}
                </label>
              );
            return (
              <label key={k}>
                {title}
                <input
                  name={k}
                  defaultValue={edit[k] ?? edit.current_version?.[k] ?? (k==="minutes" ? edit.current_version?.lesson_types.find(t=>t.type==="practical")?.duration_minutes ?? 45 : k==="theory_count" ? edit.current_version?.lesson_types.find(t=>t.type==="theory")?.count ?? 0 : k==="simulator_sessions"?0:"")}
                  readOnly={k === "id" && !!edit.id}
                  placeholder={multi.includes(k) ? "Comma separated" : ""}
                  type={
                    numbers.includes(k)
                      ? "number"
                      : ["opens", "closes"].includes(k)
                        ? "time"
                        : "text"
                  }
                  step={
                    ["price", "distance_km"].includes(k) ? "0.01" : undefined
                  }
                  required={
                    !["leave", "checkpoints", "requirements","included_services","theory_components"].includes(k)
                  }
                />
              </label>
            );
          })}
          {page === "routes" && <StopEditor value={stops} onChange={setStops}/>}
          {page==="courses" && <>
            <label>Minutes per theory class<input name="class_minutes" type="number" min="1" defaultValue={edit.current_version?.lesson_types.find(t=>t.type==="theory")?.duration_minutes ?? 45}/></label>
            <label>Minutes per simulator session<input name="sim_minutes" type="number" min="1" defaultValue={edit.current_version?.lesson_types.find(t=>t.type==="simulator")?.duration_minutes ?? 30}/></label>
            <fieldset><legend>Prerequisites</legend>{['approved_registration','valid_learner_licence','valid_driving_licence'].map(v=><label key={v}><input type="checkbox" name="prerequisites" value={v} defaultChecked={edit.current_version?.prerequisites.includes(v)}/>{label(v)}</label>)}</fieldset>
          </>}
          <button>Save</button>
          <button type="button" className="quiet" onClick={() => setEdit(null)}>
            Cancel
          </button>
        </form>
      )}
      {page === "instructors" && admin && (
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            const f = new FormData(e.target);
            try {
              await request(
                "/instructors/allocation/" +
                  f.get("student") +
                  "?instructor_id=" +
                  f.get("teacher"),
                { method: "PUT" },
              );
              set("Allocation saved");
              load();
            } catch (err) {
              set(err.message);
            }
          }}
        >
          <label>
            Student ID
            <input name="student" required type="number" />
          </label>
          <label>
            Instructor
            <select name="teacher" required>
              {rows.map((i) => (
                <option key={i.id} value={i.id}>
                  {i.name}
                </option>
              ))}
            </select>
          </label>
          <button>Assign student</button>
        </form>
      )}
      <div className="cards">
        {rows.map((r) => (
          <article key={r.id}>
            <h3>
              {r.name} · #{r.id}
            </h3>
            {r.current_version && <p>Version {r.current_version.version} · {r.current_version.included_services.join(' · ')}</p>}
            {Object.entries(r)
              .filter(([k]) => !["id", "name","current_version", "stops"].includes(k))
              .map(([k, v]) => (
                <p key={k}>
                  <strong>{label(k)}</strong>{" "}
                  {Array.isArray(v)
                    ? v.map(item=>typeof item==="object"?item.reason||item.weekday:item).join(", ")
                    : typeof v === "boolean"
                      ? v
                        ? "Yes"
                        : "No"
                      : v}
                </p>
              ))}
            {page === "routes" && r.stops?.length > 0 && <ol>{r.stops.map((s, i) => <li key={i}><a href={`https://www.google.com/maps/search/?api=1&query=${s.latitude},${s.longitude}`} target="_blank" rel="noreferrer">{s.name}</a></li>)}</ol>}
            {admin && (
              <button
                onClick={() => {
                  setEdit(r);
                  setStops(r.stops || []);
                  window.scrollTo(0, 0);
                }}
              >
                Edit
              </button>
            )}
          </article>
        ))}
      </div>
      {!rows.length && !edit && <p>No {page} to show.</p>}
    </>
  );
}
