import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { apiRequest } from '../../api/client.js';

import { StudentDetails } from './StudentDetails.jsx';

const preferencePath = '/api/v1/students/me/setup';
const weekdays = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

export function BookingPreferencesForm({ firstLogin = false, onSave }) {
  const [preferences, setPreferences] = useState(null);
  const [routes, setRoutes] = useState([]);
  const [windows, setWindows] = useState([]);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [pending, setPending] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    const options = { signal: controller.signal };
    Promise.all([apiRequest(preferencePath, options), apiRequest('/api/v1/routes', options)])
      .then(([data, rows]) => {
      setRoutes(rows);
      if (!rows.some(r => r.id === data.route_id)) data.route_id = null;
      setPreferences(data);
      setWindows(data.windows);
    }).catch(failure => {
      if (!controller.signal.aborted) setError(failure.message);
    });
    return () => controller.abort();
  }, []);

  function updateWindow(index, change) {
    setWindows(current => current.map((window, row) => row === index ? { ...window, ...change } : window));
  }

  async function save(event) {
    event.preventDefault();
    setError('');
    setNotice('');
    const selected = windows;
    const { phone, address, age, category, both, route_id, pickup, dropoff, instructor, transmission, has_learner_licence } = preferences;
    if (![address, pickup, dropoff].every(place => place?.trim())) {
      setError('Enter an address, pickup point and drop-off point.');
      return;
    }
    if (selected.some(window => !window.weekdays.length || window.start >= window.end)) {
      setError('Select days and enter an end time after the start time for each window.');
      return;
    }
    setPending(true);
    try {
      const data = await apiRequest(preferencePath, { method: 'PUT', body: {
        phone, age: Number(age), address, category, both: Boolean(both), route_id, pickup, dropoff,
        instructor, transmission: transmission || null, has_learner_licence, windows: selected,
      } });
      setWindows(data.windows);
      setPreferences(data);
      setNotice('Profile and booking preferences saved.');
      onSave?.(data);
    } catch (failure) {
      setError(failure.message);
    } finally {
      setPending(false);
    }
  }

  return <form className="auth-form preference-form panel" onSubmit={save}>
    {preferences && <StudentDetails value={preferences} routes={routes}
      change={patch => { setPreferences(old => ({ ...old, ...patch })); setNotice(''); }} />}
    <h2 className="text-xl font-semibold">4 · Preferred lesson times</h2>
    {!windows.length && <p>Any time works. Add a window to choose specific days and hours.</p>}
    <p className="text-sm text-slate-600">
      Matching slots are shown first. Automatic waitlist offers use these times. You can still book other open slots yourself.
      {preferences && ' Times use ' + preferences.timezone + '.'}
    </p>
    {error && <p role="alert">{error}</p>}
    {!preferences && !error && <p role="status">Loading preferences…</p>}
    {preferences && <>
      {windows.map((window, index) => <fieldset className="preference-window" key={index} disabled={pending}>
        <legend>Time window {index + 1}</legend>
        <div className="preference-days">
          {weekdays.map((day, number) => <label key={day}>
            <input type="checkbox" checked={window.weekdays.includes(number)} onChange={event => updateWindow(index, {
              weekdays: event.target.checked ? [...window.weekdays, number] : window.weekdays.filter(value => value !== number),
            })} />
            {day}
          </label>)}
        </div>
        <div className="grid grid-cols-2 gap-3">
          <label>From<input type="time" required value={window.start} onChange={event => updateWindow(index, { start: event.target.value })} /></label>
          <label>Until<input type="time" required value={window.end} onChange={event => updateWindow(index, { end: event.target.value })} /></label>
        </div>
        <button className="secondary" type="button" onClick={() => setWindows(current => current.filter((_, row) => row !== index))}>Remove window</button>
      </fieldset>)}
      <div className="flex flex-wrap gap-2">
        <button type="button" className="secondary" disabled={pending || windows.length >= 100}
          onClick={() => setWindows(current => [...current, { weekdays: [], start: '08:00', end: '12:00' }])}>Add time window</button>
        <button type="submit" disabled={pending}>{pending ? 'Saving…' : firstLogin ? 'Finish setup' : 'Save preferences'}</button>
      </div>
      {notice && <p role="status" className="text-sm text-emerald-700">{notice}</p>}
    </>}
  </form>;
}

export function BookingSetupPage() {
  const navigate = useNavigate();

  return <section className="max-w-2xl">
    <h1>Set up your student profile</h1>
    <p className="subtitle">Tell us how you want to learn. You can update these choices in Settings.</p>
    <BookingPreferencesForm firstLogin onSave={data => navigate(data.has_learner_licence ? '/documents?kind=learner_licence' : '/enrolment', { replace: true })} />
  </section>;
}

export function SettingsPage({ user }) {
  return <section className="max-w-2xl">
    <h1>Settings</h1>
    <p className="subtitle">Manage your account and booking preferences.</p>
    <div className="panel mb-5">
      <Link className="action-row" to="/account"><strong>Profile and security</strong><span>→</span></Link>
      <Link className="action-row" to="/settings/notifications"><strong>Notifications</strong><span>→</span></Link>
    </div>
    {user.role === 'student' && <BookingPreferencesForm />}
  </section>;
}
