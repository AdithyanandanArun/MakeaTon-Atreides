import {useEffect, useState} from 'react';

export function StopEditor({value = [], onChange}) {
  const stops = value || [];
  function update(index, key, val) { onChange(stops.map((s, i) => i === index ? {...s, [key]: val} : s)); }
  function move(index, delta) {
    const next = [...stops], target = index + delta;
    if (target < 0 || target >= next.length) return;
    [next[index], next[target]] = [next[target], next[index]]; onChange(next);
  }
  return <fieldset><legend>Ordered map pins</legend>
    {stops.map((stop, i) => <div key={i}>
      <label>Stop name<input required value={stop.name} onChange={e => update(i, 'name', e.target.value)}/></label>
      <label>Latitude<input required type="number" step="any" min="-90" max="90" value={stop.latitude} onChange={e => update(i, 'latitude', e.target.value)}/></label>
      <label>Longitude<input required type="number" step="any" min="-180" max="180" value={stop.longitude} onChange={e => update(i, 'longitude', e.target.value)}/></label>
      <button type="button" disabled={!i} onClick={() => move(i, -1)}>Move up</button>
      <button type="button" disabled={i === stops.length - 1} onClick={() => move(i, 1)}>Move down</button>
      <button type="button" onClick={() => onChange(stops.filter((_, n) => n !== i))}>Remove</button>
    </div>)}
    <button type="button" onClick={() => onChange([...stops, {name: '', latitude: '', longitude: ''}])}>Add pin</button>
  </fieldset>;
}

export function RoutePlus({request, user}) {
  const [suggestions, setSuggestions] = useState([]), [homes, setHomes] = useState([]), [message, setMessage] = useState('');
  const load = () => request('/routes/home-requests').then(setHomes).catch(e => setMessage(e.message));
  useEffect(() => { load(); }, [request]);
  async function find(e) {
    e.preventDefault(); const f = new FormData(e.target), q = new URLSearchParams();
    for (const k of ['address', 'latitude', 'longitude', 'category']) if (f.get(k)) q.set(k, f.get(k));
    try { setSuggestions(await request('/routes/discovery/nearby?' + q)); } catch (err) { setMessage(err.message); }
  }
  async function submit(e) {
    e.preventDefault(); const f = new FormData(e.target);
    const body = {booking_id: Number(f.get('booking_id')), kind: f.get('kind'), address: f.get('address')};
    if (f.get('latitude') || f.get('longitude')) { body.latitude = f.get('latitude') ? Number(f.get('latitude')) : null; body.longitude = f.get('longitude') ? Number(f.get('longitude')) : null; }
    try { await request('/routes/home-requests', {method:'POST', body}); e.target.reset(); setMessage('Request sent for staff review.'); load(); } catch (err) { setMessage(err.message); }
  }
  async function review(home, status) { try { await request(`/routes/home-requests/${home.id}/review`, {method:'PUT', body:{status, reviewed_context: home.review_context}}); load(); } catch (err) { setMessage(err.message); load(); } }
  async function itinerary(id) { try { const data = await request(`/routes/home-requests/${id}/itinerary`); if (data.directions_url) window.open(data.directions_url, '_blank', 'noopener,noreferrer'); else setMessage('Add both booking stops to open directions.'); } catch (err) { setMessage(err.message); } }
  async function revoke(id) { try { await request(`/routes/home-requests/${id}/revoke`, {method:'PUT'}); setMessage('Home approvals for this lesson were revoked.'); load(); } catch (err) { setMessage(err.message); } }
  return <section><h2>Find a route stop</h2>
    <form onSubmit={find}><label>Address or stop name<input name="address"/></label><label>Latitude<input name="latitude" type="number" step="any" min="-90" max="90"/></label><label>Longitude<input name="longitude" type="number" step="any" min="-180" max="180"/></label><label>Vehicle type<select name="category"><option value="">Any</option><option value="two_wheeler">Two wheeler</option><option value="four_wheeler">Four wheeler</option></select></label><button>Find stops</button></form>
    <p>Choose a route and its pickup and drop-off manually if no suggestion fits.</p>
    <ul>{suggestions.map(s => <li key={`${s.route_id}-${s.position}`}>{s.route_name}: {s.stop.name}{s.distance_km != null && ` · ${s.distance_km} km`} <a href={`https://www.google.com/maps/search/?api=1&query=${s.stop.latitude},${s.stop.longitude}`} target="_blank" rel="noreferrer">View pin</a></li>)}</ul>
    {user.role === 'student' && <><h2>Request home pickup or drop-off</h2><form onSubmit={submit}><label>Lesson ID<input name="booking_id" type="number" min="1" required/></label><label>Service<select name="kind"><option value="pickup">Pickup</option><option value="dropoff">Drop-off</option></select></label><label>Home address<input name="address" required maxLength="240"/></label><label>Latitude (optional)<input name="latitude" type="number" step="any" min="-90" max="90"/></label><label>Longitude (optional)<input name="longitude" type="number" step="any" min="-180" max="180"/></label><button>Request review</button></form></>}
    <h2>Home-service timetable</h2>{message && <p role="status">{message}</p>}
    {homes.map(h => <article key={h.id}><p>Lesson #{h.booking_id} · {h.start_at} – {h.end_at} · {h.kind} · {h.status}</p><p>Instructor #{h.instructor_id ?? 'unassigned'} · Vehicle #{h.vehicle_id} · Route #{h.route_id ?? 'unassigned'} · Lesson {h.booking_status}</p><p>{h.address}</p>{h.review_note && <p>{h.review_note}</p>}{h.status === 'approved' && <>{h.approval_current ? <button onClick={() => itinerary(h.id)}>Open booked directions</button> : <p>Approval requires review after a lesson change.</p>}{['manager','staff'].includes(user.role) && <button onClick={() => revoke(h.id)}>Revoke lesson home approvals</button>}</>}{['manager','staff'].includes(user.role) && h.status === 'pending' && <><p>Verify the lesson time, instructor, vehicle and route before approving.</p><button onClick={() => review(h, 'approved')}>Confirm timetable and approve</button><button onClick={() => review(h, 'rejected')}>Reject</button></>}</article>)}
  </section>;
}
