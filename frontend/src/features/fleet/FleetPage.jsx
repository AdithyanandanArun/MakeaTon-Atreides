import useFleetRefresh from './useFleetRefresh';
import { VehicleProfile, profilePayload } from './VehicleProfile';
import { Link } from 'react-router-dom';
import VehicleCard from './VehicleCard';
import { useCallback, useEffect, useMemo, useState } from 'react';

const categoryLabels = {
  two_wheeler: 'Two-wheeler',
  four_wheeler: 'Four-wheeler',
};

const fieldClass = 'mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm text-slate-900 shadow-sm outline-none transition focus:border-blue-500 focus:ring-4 focus:ring-blue-100';
const labelClass = 'block text-sm font-medium text-slate-700';
const primaryButtonClass = 'inline-flex items-center justify-center rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50';
const secondaryButtonClass = 'inline-flex items-center justify-center rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm font-semibold text-slate-700 transition hover:border-blue-300 hover:text-blue-700';

function toIso(value) {
  return value ? new Date(value).toISOString() : '';
}

function displayDate(value) {
  if (!value) return '—';
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(new Date(value));
}

export default function FleetPage({ user, request }) {
  const canReserveTest = ['manager', 'staff'].includes(user?.role);
  const canManage = canReserveTest || user?.role === 'instructor';
  const [filter, setFilter] = useState('');
  const [limit, setLimit] = useState(6);
  const [scores, setScores] = useState({});
  const [model, setModel] = useState('');
  const [vehicles, setVehicles] = useState([]);
  const [bookings, setBookings] = useState([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [editingVehicle, setEditingVehicle] = useState(null);
  const [editorRevision, resetEditor] = useState(0);
  const [editorError, setEditorError] = useState('');
  const editing = vehicles.find(v => v.id === editingVehicle);
  const [plate, setPlate] = useState('');
  const [newCategory, setNewCategory] = useState('two_wheeler');
  const [reserveCategory, setReserveCategory] = useState('two_wheeler');
  const [kind, setKind] = useState('maintenance');
  const [startLocal, setStartLocal] = useState('');
  const [endLocal, setEndLocal] = useState('');
  const [availableVehicles, setAvailableVehicles] = useState([]);
  const [checkedWindow, setCheckedWindow] = useState(null);
  const [selectedVehicle, setSelectedVehicle] = useState('');
  const [studentId, setStudentId] = useState('');
  const [instructorId, setInstructorId] = useState('');
  const [routeId, setRouteId] = useState('');
  const [pickup, setPickup] = useState('');
  const [dropoff, setDropoff] = useState('');

  useFleetRefresh(async () => {
    if (!canReserveTest || loading) return;
    const rows = await request('/fleet/scores').catch(() => null);
    setScores(rows && Object.fromEntries(rows.map(row => [row.vehicle_id, row])));
  });

  const refresh = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [vehiclePage, bookingPage, ratings] = await Promise.all([
        request('/fleet/vehicles?page_size=100'),
        canManage ? request('/fleet/bookings?page_size=100') : Promise.resolve({ items: [] }),
        canReserveTest ? request('/fleet/scores').catch(() => null) : [],
      ]);
      setScores(ratings && Object.fromEntries(ratings.map(row => [row.vehicle_id, row])));
      setVehicles(vehiclePage?.items || []);
      setBookings(bookingPage?.items || []);
    } catch (requestError) {
      setError(requestError.message || 'Could not load fleet information.');
    } finally {
      setLoading(false);
    }
  }, [canManage, canReserveTest, request]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const filtered = vehicles.filter(v => !filter || v.category === filter);
  const now = Date.now();
  const maintenance = new Set(bookings.filter(b => b.kind === 'maintenance' &&
    ['confirmed', 'attended'].includes(b.status) && Date.parse(b.start_at) <= now && now < Date.parse(b.end_at))
    .map(b => b.vehicle_id));
  const activeVehicles = useMemo(
    () => vehicles.filter((vehicle) => vehicle.active),
    [vehicles],
  );
  const upcomingBookings = useMemo(
    () => [...bookings]
      .filter((booking) => booking.status !== 'cancelled' && booking.status !== 'no_show')
      .sort((a, b) => new Date(a.start_at) - new Date(b.start_at)),
    [bookings],
  );

  function clearAvailability() {
    setAvailableVehicles([]);
    setCheckedWindow(null);
    setSelectedVehicle('');
  }

  async function addVehicle(event) {
    event.preventDefault();
    setSaving(true);
    setEditorError('');
    setError('');
    setNotice('');
    try {
      const profile = user.role === 'manager' ? await profilePayload(new FormData(event.currentTarget), editing) : {};
      const path = editingVehicle ? '/fleet/vehicles/' + editingVehicle : '/fleet/vehicles';
      await request(path, {
        method: editingVehicle ? 'PATCH' : 'POST',
        body: { plate, ...(editing?.category === newCategory ? {} : { category: newCategory }), model: model.trim(), ...profile },
      });
      resetEditor(n => n + 1);
      setModel('');
      setPlate('');
      setNotice(editingVehicle ? 'Vehicle updated.' : 'Vehicle added to the active fleet.');
      setEditingVehicle(null);
      await refresh();
    } catch (requestError) {
      setEditorError(requestError.status === 422 ? 'Check the vehicle fields and choose a valid still photo up to 8 MB and 25 MP.'
        : requestError.status === 409 ? 'Check for a duplicate plate or conflicting reservations.' : requestError.message);
    } finally {
      setSaving(false);
    }
  }

  async function toggleVehicle(vehicle) {
    setError('');
    setNotice('');
    try {
      await request(`/fleet/vehicles/${vehicle.id}`, {
        method: 'PATCH',
        body: { active: !vehicle.active },
      });
      setNotice(`${vehicle.plate} is now ${vehicle.active ? 'inactive' : 'active'}.`);
      await refresh();
    } catch (requestError) {
      setError(requestError.message || 'Could not update vehicle status.');
    }
  }

  async function checkAvailability(event) {
    event.preventDefault();
    setError('');
    setNotice('');
    if (!startLocal || !endLocal || new Date(endLocal) <= new Date(startLocal)) {
      setError('Choose a valid start and end time.');
      return;
    }
    const window = { start_at: toIso(startLocal), end_at: toIso(endLocal) };
    const query = new URLSearchParams({ ...window, category: reserveCategory });
    try {
      const result = await request(`/fleet/availability?${query.toString()}`);
      setAvailableVehicles(result || []);
      setCheckedWindow(window);
      setSelectedVehicle(result?.[0] ? String(result[0].id) : '');
      if (!result?.length) setNotice('No active vehicles are free for that window.');
    } catch (requestError) {
      setError(requestError.message || 'Could not check vehicle availability.');
    }
  }

  async function reserveVehicle(event) {
    event.preventDefault();
    if (!checkedWindow || !selectedVehicle) return;
    setSaving(true);
    setError('');
    setNotice('');
    const optionalId = (value) => value.trim() ? Number(value) : null;
    try {
      await request('/fleet/bookings', {
        method: 'POST',
        body: {
          vehicle_id: Number(selectedVehicle),
          kind,
          ...checkedWindow,
          student_id: optionalId(studentId),
          instructor_id: optionalId(instructorId),
          route_id: optionalId(routeId),
          pickup: pickup.trim() || null,
          dropoff: dropoff.trim() || null,
        },
      });
      setNotice(`${kind === 'test' ? 'Test' : 'Maintenance'} reservation confirmed.`);
      clearAvailability();
      await refresh();
    } catch (requestError) {
      setError(requestError.message || 'Could not reserve this vehicle.');
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="fleet-page space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <h2 className="text-xl font-semibold">Fleet management</h2>
        <button className="rounded-lg bg-blue-600 px-4 py-2 text-sm text-white hover:bg-blue-700" onClick={refresh} type="button">
          Refresh fleet
        </button>
      </header>

      {(error || notice) && (
        <div className={`rounded-2xl border px-4 py-3 text-sm ${error ? 'border-rose-200 bg-rose-50 text-rose-800' : 'border-emerald-200 bg-emerald-50 text-emerald-800'}`} role={error ? 'alert' : 'status'}>
          {error || notice}
        </div>
      )}

      <section aria-label="Fleet overview" className="fleet-overview grid gap-4 sm:grid-cols-3">
        {[
          { label: 'Vehicles in fleet', value: vehicles.length, note: 'Registered vehicles' },
          { label: 'Active vehicles', value: activeVehicles.length, note: 'Enabled in the register' },
          { label: 'Upcoming reservations', value: upcomingBookings.length, note: 'Tests and maintenance' },
        ].map((metric) => (
          <article className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm" key={metric.label}>
            <p className="text-sm font-medium text-slate-500">{metric.label}</p>
            <div className="mt-3 flex items-end justify-between gap-2">
              <p className="text-3xl font-bold tracking-tight text-slate-950">{metric.value}</p>
              <p className="text-xs text-slate-500">{metric.note}</p>
            </div>
          </article>
        ))}
      </section>

      <section className="grid gap-6">
        <article className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
          <div className="flex items-center justify-between gap-2 border-b border-slate-100 p-3 sm:px-6 sm:py-5">
            <div>
              <h2 className="text-lg font-bold text-slate-950">Vehicle register</h2>
              <details className="text-sm text-slate-500">
                <summary className="cursor-pointer py-3">Last 90 days · How costs work</summary>
                Vehicle expenses excluding fines are divided by completed sessions. Shared sessions count once. Dashes indicate missing data.
              </details>
            </div>
            <span className="hidden whitespace-nowrap rounded-full bg-blue-50 px-3 py-1 text-xs font-semibold text-blue-700 sm:block">{activeVehicles.length} active</span>
          </div>
          {loading ? (
            <p className="px-6 py-10 text-sm text-slate-500">Loading fleet…</p>
          ) : vehicles.length === 0 ? (
            <div className="px-6 py-12 text-center">
              <p className="font-semibold text-slate-800">Your vehicle register is empty.</p>
              <p className="mt-1 text-sm text-slate-500">Add a vehicle to make it available for lessons and tests.</p>
            </div>
          ) : (
            <div className="p-3 sm:p-5">
              <div className="fleet-filters mb-4 flex flex-wrap gap-2">
                {[['', 'All'], ['four_wheeler', 'Cars'], ['two_wheeler', 'Scooters']].map(([value, label]) =>
                  <button key={value} type="button" aria-pressed={filter === value}
                    className={filter === value ? primaryButtonClass : secondaryButtonClass}
                    onClick={() => { setFilter(value); setLimit(6); }}>
                    {label} ({vehicles.filter(v => !value || v.category === value).length})
                  </button>)}
              </div>
              {!scores && <p role="status">Performance data unavailable. Refresh the fleet to retry.</p>}
              {!filtered.length && <p className="empty-state">No vehicles in this category.</p>}
              <div className="vehicle-grid">
                {filtered.slice(0, limit).map(vehicle =>
                  <VehicleCard key={vehicle.id} vehicle={vehicle} maintenance={maintenance.has(vehicle.id)}
                    score={canReserveTest && scores ? scores[vehicle.id] ?? null : undefined}>
                    <Link to={`/garage?vehicle=${vehicle.id}`}>Fleet desk →</Link>
                    {canReserveTest && <>
                      <a href="#vehicle-editor" onClick={() => {
                        setEditorError('');
                        setEditingVehicle(vehicle.id);
                        setModel(vehicle.model || '');
                        setPlate(vehicle.plate);
                        setNewCategory(vehicle.category);
                      }}>Edit</a>
                      <button onClick={() => toggleVehicle(vehicle)} type="button">
                        {vehicle.active ? 'Set inactive' : 'Reactivate'}
                      </button>
                    </>}
                  </VehicleCard>)}
              </div>
              {filtered.length > limit && <button className={secondaryButtonClass + ' mt-4'}
                onClick={() => setLimit(limit + 6)}>Show more vehicles</button>}
            </div>
          )}
        </article>

        {canReserveTest && (
          <article id="vehicle-editor" className="min-w-0 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
            <div className="mb-5">
              <h2 className="text-lg font-bold text-slate-950">{editingVehicle ? 'Edit vehicle' : 'Add a vehicle'}</h2>
              <p className="mt-1 text-sm text-slate-500">{editingVehicle ? plate : 'Register a vehicle and its training category.'}</p>
            </div>
            <form key={editingVehicle || 'new-' + editorRevision} className="grid grid-cols-1 items-end gap-4 md:grid-cols-3" onSubmit={addVehicle}>
              <label className={labelClass}>Model
                <input className={fieldClass} maxLength={100} value={model} onChange={e => setModel(e.target.value)} />
              </label>
              <label className={labelClass}>
                Registration plate
                <input autoComplete="off" className={fieldClass} maxLength={32} minLength={2} onChange={(event) => setPlate(event.target.value)} placeholder="e.g. KL 01 AB 1234" required value={plate} />
              </label>
              <label className={labelClass}>
                Vehicle category
                <select className={fieldClass} onChange={(event) => setNewCategory(event.target.value)} value={newCategory}>
                  <option value="two_wheeler">Two-wheeler</option>
                  <option value="four_wheeler">Four-wheeler</option>
                </select>
              </label>
              {user.role === 'manager' && <VehicleProfile vehicle={editing} fieldClass={fieldClass} labelClass={labelClass} />}
              {editorError && <p role="alert" className="col-span-full">{editorError}</p>}
              {editingVehicle && <button type="button" className={secondaryButtonClass} disabled={saving} onClick={() => {
                setEditingVehicle(null); setModel(''); setPlate(''); setEditorError('');
              }}>Cancel edit</button>}
              <button className={`${primaryButtonClass} w-full`} disabled={saving} type="submit">
                {saving ? 'Saving…' : editingVehicle ? 'Save vehicle' : 'Add to fleet'}
              </button>
            </form>
          </article>
        )}
      </section>

      {canManage && (
        <section className="grid gap-6 lg:grid-cols-[0.85fr_1.15fr]">
          <article className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
            <div className="mb-5">
              <p className="text-xs font-bold uppercase tracking-[0.18em] text-blue-700">Calendar</p>
              <h2 className="mt-2 text-xl font-bold text-slate-950">Reserve a vehicle</h2>
              <p className="mt-1 text-sm leading-5 text-slate-500">Check live availability before creating a test or maintenance block.</p>
            </div>
            <form className="space-y-4" onSubmit={checkAvailability}>
              <label className={labelClass}>
                Reservation type
                <select className={fieldClass} onChange={(event) => setKind(event.target.value)} value={kind}>
                  <option value="maintenance">Maintenance</option>
                  {canReserveTest && <option value="test">Driving test</option>}
                </select>
              </label>
              <label className={labelClass}>
                Vehicle category
                <select className={fieldClass} onChange={(event) => { setReserveCategory(event.target.value); clearAvailability(); }} value={reserveCategory}>
                  <option value="two_wheeler">Two-wheeler</option>
                  <option value="four_wheeler">Four-wheeler</option>
                </select>
              </label>
              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-1 xl:grid-cols-2">
                <label className={labelClass}>
                  Starts
                  <input className={fieldClass} onChange={(event) => { setStartLocal(event.target.value); clearAvailability(); }} required type="datetime-local" value={startLocal} />
                </label>
                <label className={labelClass}>
                  Ends
                  <input className={fieldClass} onChange={(event) => { setEndLocal(event.target.value); clearAvailability(); }} required type="datetime-local" value={endLocal} />
                </label>
              </div>
              <button className={`${secondaryButtonClass} w-full`} type="submit">Check availability</button>
            </form>

            {checkedWindow && (
              <form className="mt-5 space-y-4 border-t border-slate-100 pt-5" onSubmit={reserveVehicle}>
                {availableVehicles.length > 0 ? (
                  <>
                    <label className={labelClass}>
                      Available vehicle
                      <select className={fieldClass} onChange={(event) => setSelectedVehicle(event.target.value)} required value={selectedVehicle}>
                        {availableVehicles.map((vehicle) => (
                          <option key={vehicle.id} value={vehicle.id}>{vehicle.plate} · {categoryLabels[vehicle.category]}</option>
                        ))}
                      </select>
                    </label>
                    {kind === 'test' && (
                      <div className="grid gap-3 sm:grid-cols-3">
                        <label className={labelClass}>Student ID<input className={fieldClass} min="1" onChange={(event) => setStudentId(event.target.value)} placeholder="Optional" type="number" value={studentId} /></label>
                        <label className={labelClass}>Instructor ID<input className={fieldClass} min="1" onChange={(event) => setInstructorId(event.target.value)} placeholder="Optional" type="number" value={instructorId} /></label>
                        <label className={labelClass}>Route ID<input className={fieldClass} min="1" onChange={(event) => setRouteId(event.target.value)} placeholder="Optional" type="number" value={routeId} /></label>
                      </div>
                    )}
                    <div className="grid gap-3 sm:grid-cols-2">
                      <label className={labelClass}>Pickup point<input className={fieldClass} maxLength={250} onChange={(event) => setPickup(event.target.value)} placeholder="Optional" value={pickup} /></label>
                      <label className={labelClass}>Drop-off point<input className={fieldClass} maxLength={250} onChange={(event) => setDropoff(event.target.value)} placeholder="Optional" value={dropoff} /></label>
                    </div>
                    <button className={`${primaryButtonClass} w-full`} disabled={saving} type="submit">
                      {saving ? 'Saving reservation…' : `Confirm ${kind === 'test' ? 'test' : 'maintenance'} reservation`}
                    </button>
                  </>
                ) : (
                  <p className="rounded-xl bg-amber-50 px-4 py-3 text-sm text-amber-900">No active vehicles are available for the selected window.</p>
                )}
              </form>
            )}
          </article>

          <article className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
            <div className="border-b border-slate-100 px-5 py-5 sm:px-6">
              <h2 className="text-lg font-bold text-slate-950">Reservation calendar</h2>
              <p className="mt-1 text-sm text-slate-500">Confirmed test bookings and maintenance history</p>
            </div>
            {upcomingBookings.length === 0 ? (
              <p className="px-6 py-10 text-center text-sm text-slate-500">No reservations have been recorded yet.</p>
            ) : (
              <ol className="divide-y divide-slate-100">
                {upcomingBookings.map((booking) => {
                  const vehicle = vehicles.find((item) => item.id === booking.vehicle_id);
                  return (
                    <li className="flex flex-col gap-3 px-5 py-4 sm:flex-row sm:items-center sm:justify-between sm:px-6" key={booking.id}>
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <p className="font-semibold capitalize text-slate-900">{booking.kind}</p>
                          <span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs font-medium capitalize text-slate-600">{booking.status.replace('_', ' ')}</span>
                        </div>
                        <p className="mt-1 text-sm text-slate-500">{vehicle?.plate || `Vehicle #${booking.vehicle_id}`} · {displayDate(booking.start_at)}</p>
                      </div>
                      <p className="shrink-0 text-sm font-medium text-slate-600">Until {displayDate(booking.end_at)}</p>
                    </li>
                  );
                })}
              </ol>
            )}
          </article>
        </section>
      )}
    </section>
  );
}
