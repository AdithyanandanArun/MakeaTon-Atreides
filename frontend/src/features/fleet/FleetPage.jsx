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
  const canManage = user?.role === 'manager' || user?.role === 'staff';
  const [vehicles, setVehicles] = useState([]);
  const [bookings, setBookings] = useState([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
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

  const refresh = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [vehiclePage, bookingPage] = await Promise.all([
        request('/fleet/vehicles?page_size=100'),
        canManage ? request('/fleet/bookings?page_size=100') : Promise.resolve({ items: [] }),
      ]);
      setVehicles(vehiclePage?.items || []);
      setBookings(bookingPage?.items || []);
    } catch (requestError) {
      setError(requestError.message || 'Could not load fleet information.');
    } finally {
      setLoading(false);
    }
  }, [canManage, request]);

  useEffect(() => {
    refresh();
  }, [refresh]);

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
    setError('');
    setNotice('');
    try {
      await request('/fleet/vehicles', {
        method: 'POST',
        body: { plate, category: newCategory },
      });
      setPlate('');
      setNotice('Vehicle added to the active fleet.');
      await refresh();
    } catch (requestError) {
      setError(requestError.message || 'Could not add this vehicle.');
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
    <main className="mx-auto max-w-7xl space-y-8 px-4 py-8 sm:px-6 lg:px-8">
      <header className="relative overflow-hidden rounded-3xl bg-slate-950 px-6 py-8 text-white shadow-xl sm:px-9 sm:py-10">
        <div className="absolute -right-10 -top-24 h-72 w-72 rounded-full bg-blue-500/20 blur-3xl" aria-hidden="true" />
        <div className="relative flex flex-col gap-6 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <p className="text-xs font-bold uppercase tracking-[0.22em] text-blue-300">Operations · Fleet</p>
            <h1 className="mt-3 text-3xl font-bold tracking-tight sm:text-4xl">Vehicles, ready when you are.</h1>
            <p className="mt-3 max-w-2xl text-sm leading-6 text-slate-300 sm:text-base">
              Keep training vehicles organized and reserve the right vehicle for every test or service window.
            </p>
          </div>
          <button className="relative rounded-xl border border-white/20 bg-white/10 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-white/20" onClick={refresh} type="button">
            Refresh fleet
          </button>
        </div>
      </header>

      {(error || notice) && (
        <div className={`rounded-2xl border px-4 py-3 text-sm ${error ? 'border-rose-200 bg-rose-50 text-rose-800' : 'border-emerald-200 bg-emerald-50 text-emerald-800'}`} role={error ? 'alert' : 'status'}>
          {error || notice}
        </div>
      )}

      <section aria-label="Fleet overview" className="grid gap-4 sm:grid-cols-3">
        {[
          { label: 'Vehicles in fleet', value: vehicles.length, note: 'Registered vehicles' },
          { label: 'Available for use', value: activeVehicles.length, note: 'Active vehicles' },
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

      <section className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(320px,0.78fr)]">
        <article className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
          <div className="flex flex-col gap-2 border-b border-slate-100 px-5 py-5 sm:flex-row sm:items-center sm:justify-between sm:px-6">
            <div>
              <h2 className="text-lg font-bold text-slate-950">Vehicle register</h2>
              <p className="mt-1 text-sm text-slate-500">Active fleet and operational status</p>
            </div>
            <span className="w-fit rounded-full bg-blue-50 px-3 py-1 text-xs font-semibold text-blue-700">{activeVehicles.length} active</span>
          </div>
          {loading ? (
            <p className="px-6 py-10 text-sm text-slate-500">Loading fleet…</p>
          ) : vehicles.length === 0 ? (
            <div className="px-6 py-12 text-center">
              <p className="font-semibold text-slate-800">Your vehicle register is empty.</p>
              <p className="mt-1 text-sm text-slate-500">Add a vehicle to make it available for lessons and tests.</p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[520px] text-left text-sm">
                <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
                  <tr>
                    <th className="px-6 py-3 font-semibold">Registration</th>
                    <th className="px-6 py-3 font-semibold">Category</th>
                    <th className="px-6 py-3 font-semibold">Status</th>
                    {canManage && <th className="px-6 py-3 text-right font-semibold">Action</th>}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {vehicles.map((vehicle) => (
                    <tr className="hover:bg-slate-50/70" key={vehicle.id}>
                      <td className="px-6 py-4 font-semibold tracking-wide text-slate-900">{vehicle.plate}</td>
                      <td className="px-6 py-4 text-slate-600">{categoryLabels[vehicle.category] || vehicle.category}</td>
                      <td className="px-6 py-4">
                        <span className={`rounded-full px-2.5 py-1 text-xs font-semibold ${vehicle.active ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-500'}`}>
                          {vehicle.active ? 'Active' : 'Inactive'}
                        </span>
                      </td>
                      {canManage && (
                        <td className="px-6 py-4 text-right">
                          <button className={secondaryButtonClass} onClick={() => toggleVehicle(vehicle)} type="button">
                            {vehicle.active ? 'Set inactive' : 'Reactivate'}
                          </button>
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </article>

        {canManage && (
          <article className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
            <div className="mb-5">
              <h2 className="text-lg font-bold text-slate-950">Add a vehicle</h2>
              <p className="mt-1 text-sm text-slate-500">Register a vehicle and its training category.</p>
            </div>
            <form className="space-y-4" onSubmit={addVehicle}>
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
              <button className={`${primaryButtonClass} w-full`} disabled={saving} type="submit">
                {saving ? 'Saving…' : 'Add to fleet'}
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
                  <option value="test">Driving test</option>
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
    </main>
  );
}
