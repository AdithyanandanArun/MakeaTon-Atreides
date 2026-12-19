import { useEffect, useState } from "react";

const days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const blank = { transmission: "", woman_instructor: false, windows: [] };
const message = error => error?.message || "Something went wrong. Please try again.";

export default function Matching({ user, request }) {
  const office = ["manager", "staff"].includes(user.role);
  const [learner, setLearner] = useState(office ? "" : String(user.id));
  const [query, setQuery] = useState("");
  const [learners, setLearners] = useState([]);
  const [searchState, setSearchState] = useState("");
  const [searching, setSearching] = useState(false);
  const [preference, setPreference] = useState(null);
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [vehicles, setVehicles] = useState([]);
  const [instructors, setInstructors] = useState([]);
  const [directoryError, setDirectoryError] = useState("");
  const [vehicle, setVehicle] = useState("");
  const [transmission, setTransmission] = useState("");
  const [instructor, setInstructor] = useState("");
  const [woman, setWoman] = useState("");
  const [metadataStatus, setMetadataStatus] = useState("");
  const [metadataError, setMetadataError] = useState("");
  const [metadataSaving, setMetadataSaving] = useState(false);

  useEffect(() => {
    let active = true;
    setPreference(null); setError(""); setStatus("");
    if (learner) request(`/instructors/matching/preferences/${learner}`).then(data => {
      if (active) setPreference({ transmission: data.transmission || "", woman_instructor: data.woman_instructor, male_instructor: data.male_instructor, windows: data.windows });
    }).catch(err => { if (active) setError(message(err)); });
    return () => { active = false; };
  }, [learner, request]);

  useEffect(() => {
    if (!office) return;
    let active = true;
    async function load() {
      try {
        const [first, people] = await Promise.all([request("/fleet/vehicles?page_size=100&page=1"), request("/instructors")]);
        let all = first.items;
        for (let page = 2; all.length < first.total; page++) {
          const next = await request(`/fleet/vehicles?page_size=100&page=${page}`);
          if (!next.items.length) throw new Error("Could not load the full vehicle list.");
          all = all.concat(next.items);
        }
        if (active) { setVehicles(all); setInstructors(people); }
      } catch (err) { if (active) setDirectoryError(message(err)); }
    }
    load();
    return () => { active = false; };
  }, [office, request]);

  async function search(event) {
    event.preventDefault();
    setLearner(""); setLearners([]); setSearchState("Searching…"); setSearching(true);
    try {
      const data = await request(`/students?search=${encodeURIComponent(query.trim())}&page_size=100`);
      setLearners(data.items.map(({ id, display_name }) => ({ id, name: display_name })));
      setSearchState(data.total > data.items.length ? "Showing the first 100 results. Refine your search to see others." : data.items.length ? "Select a learner to edit their preferences." : "No learners found.");
    } catch (err) { setSearchState(message(err)); } finally { setSearching(false); }
  }

  function updateWindow(index, key, value) {
    setPreference(current => ({ ...current, windows: current.windows.map((window, i) => i === index ? { ...window, [key]: value } : window) }));
    setStatus("");
  }
  async function save(event) {
    event.preventDefault(); setError(""); setStatus("");
    if (preference.windows.some(w => !w.opens || !w.closes || w.opens >= w.closes)) { setError("Each preferred window needs an end time after its start time."); return; }
    setSaving(true);
    try {
      const data = await request(`/instructors/matching/preferences/${learner}`, { method: "PUT", body: { ...preference, transmission: preference.transmission || null } });
      setPreference({ transmission: data.transmission || "", woman_instructor: data.woman_instructor, male_instructor: data.male_instructor, windows: data.windows });
      setStatus("Preferences saved.");
    } catch (err) { setError(message(err)); } finally { setSaving(false); }
  }
  async function saveMetadata(event, kind) {
    event.preventDefault(); setMetadataError(""); setMetadataStatus(""); setMetadataSaving(true);
    try {
      if (kind === "vehicle") {
        await request(`/instructors/matching/vehicles/${vehicle}`, { method: "PUT", body: { transmission } });
        setMetadataStatus("Vehicle transmission saved."); setTransmission("");
      } else {
        await request(`/instructors/matching/instructors/${instructor}`, { method: "PUT", body: { woman: woman === "yes" } });
        setMetadataStatus("Instructor matching profile saved."); setWoman("");
      }
    } catch (err) { setMetadataError(message(err)); } finally { setMetadataSaving(false); }
  }

  return <section className="workspace" aria-labelledby="matching-title">
    <h2 id="matching-title">Matching preferences</h2>
    <p>Tell us what works for lessons. Suggestions and automatic shared-turn allocations check your time, instructor, and transmission preferences; if no compatible match is available, choose another time or ask staff for help.</p>
    {office && <>
      <form onSubmit={search}>
        <label>Find a learner by name<input value={query} onChange={e => setQuery(e.target.value)} required maxLength={120} /></label>
        <button type="submit" disabled={!query.trim() || searching || saving}>Search learners</button>
      </form>
      <p role="status">{searchState}</p>
      {learners.length > 0 && <label>Select learner<select disabled={saving} value={learner} onChange={e => setLearner(e.target.value)}><option value="">Choose a learner</option>{learners.map((item, index) => <option key={item.id} value={item.id}>{item.name}{learners.filter(other => other.name === item.name).length > 1 ? ` (${index + 1})` : ""}</option>)}</select></label>}
    </>}
    {learner && !preference && !error && <p role="status">Loading preferences…</p>}
    {error && <p role="alert">{error}</p>}
    {learner && preference && <form onSubmit={save} style={{ display: "block" }}>
      <fieldset disabled={saving}>
      <h3>{office ? "Learner preferences" : "Your preferences"}</h3>
      <label>Transmission preference<select value={preference.transmission} onChange={e => { setPreference({ ...preference, transmission: e.target.value }); setStatus(""); }}><option value="">No preference</option><option value="manual">Manual</option><option value="automatic">Automatic</option></select></label>
      <label>Instructor preference<select value={preference.woman_instructor ? 'female' : preference.male_instructor ? 'male' : 'any'}
        onChange={e => { setPreference({ ...preference, woman_instructor: e.target.value === 'female', male_instructor: e.target.value === 'male' }); setStatus(""); }}>
        <option value="any">No preference</option><option value="female">Female</option><option value="male">Male</option>
      </select></label>
      <fieldset><legend>Preferred weekly windows</legend><p>Times are in school local time. Leave empty if any time works.</p>
        {preference.windows.map((window, index) => <div key={index} style={{ display: "flex", flexWrap: "wrap", gap: 12, alignItems: "end", marginBottom: 12 }}>
          <label>Day<select value={window.weekday} onChange={e => updateWindow(index, "weekday", Number(e.target.value))}>{days.map((day, i) => <option value={i} key={day}>{day}</option>)}</select></label>
          <label>Start time<input type="time" required value={window.opens} onChange={e => updateWindow(index, "opens", e.target.value)} /></label>
          <label>End time<input type="time" required value={window.closes} onChange={e => updateWindow(index, "closes", e.target.value)} /></label>
          <button type="button" className="quiet" aria-label={`Remove window ${index + 1}`} onClick={() => { setPreference({ ...preference, windows: preference.windows.filter((_, i) => i !== index) }); setStatus(""); }}>Remove</button>
        </div>)}
        <button type="button" className="quiet" disabled={preference.windows.length >= 100} onClick={() => { setPreference({ ...preference, windows: [...preference.windows, { weekday: 0, opens: "09:00", closes: "10:00" }] }); setStatus(""); }}>Add window</button>
      </fieldset>
      <p><button disabled={saving} type="submit">{saving ? "Saving…" : "Save preferences"}</button></p><p role="status">{status}</p>
      </fieldset>
    </form>}
    {office && <section aria-labelledby="metadata-title"><h3 id="metadata-title">Matching profiles</h3>
      <p>Set vehicle transmissions and instructor matching information. Current saved values are not available here; choose a value explicitly to update it.</p>
      {directoryError && <p role="alert">{directoryError}</p>}
      {metadataError && <p role="alert">{metadataError}</p>}<p role="status">{metadataStatus}</p>
      <div className="cards">
        <form onSubmit={e => saveMetadata(e, "vehicle")}><label>Vehicle<select disabled={metadataSaving} required value={vehicle} onChange={e => { setVehicle(e.target.value); setTransmission(""); }}><option value="">Choose a vehicle</option>{vehicles.map(v => <option key={v.id} value={v.id}>{v.plate}{v.active ? "" : " (inactive)"}</option>)}</select></label><label>Transmission<select disabled={metadataSaving} required value={transmission} onChange={e => setTransmission(e.target.value)}><option value="">Choose transmission</option><option value="manual">Manual</option><option value="automatic">Automatic</option></select></label><button disabled={metadataSaving}>Save vehicle</button></form>
        <form onSubmit={e => saveMetadata(e, "instructor")}><label>Instructor<select disabled={metadataSaving} required value={instructor} onChange={e => { setInstructor(e.target.value); setWoman(""); }}><option value="">Choose an instructor</option>{instructors.map(i => <option key={i.id} value={i.id}>{i.name}{i.active ? "" : " (inactive)"}</option>)}</select></label><label>Woman instructor<select disabled={metadataSaving} required value={woman} onChange={e => setWoman(e.target.value)}><option value="">Choose an option</option><option value="yes">Yes</option><option value="no">No</option></select></label><button disabled={metadataSaving}>Save instructor</button></form>
      </div>
    </section>}
  </section>;
}
