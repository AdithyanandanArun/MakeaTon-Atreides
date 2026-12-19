import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { apiRequest } from '../../api/client.js';

const preferencePath = '/api/v1/auth/me/booking-preferences';
const weekdays = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

export function BookingPreferencesForm({ firstLogin = false, onSave }) {
  const [preferences, setPreferences] = useState(null);
  const [windows, setWindows] = useState([]);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [pending, setPending] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    apiRequest(preferencePath, { signal: controller.signal }).then(data => {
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
    const selected = event.nativeEvent.submitter?.value === 'any' ? [] : windows;
    if (selected.some(window => !window.weekdays.length || window.start >= window.end)) {
      setError('Select days and enter an end time after the start time for each window.');
      return;
    }
    setPending(true);
    try {
      const data = await apiRequest(preferencePath, { method: 'PUT', body: { windows: selected } });
      setWindows(data.windows);
      setNotice('Booking preferences saved.');
      onSave?.();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setPending(false);
    }
  }

  return <form className="auth-form preference-form panel" onSubmit={save}>
    <h2 className="text-xl font-semibold">Preferred lesson times</h2>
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
        <button type="button" className="secondary" disabled={pending || windows.length >= 14}
          onClick={() => setWindows(current => [...current, { weekdays: [], start: '08:00', end: '12:00' }])}>Add time window</button>
        <button type="submit" disabled={pending || (firstLogin && !windows.length)}>Save preferences</button>
        <button type="submit" value="any" formNoValidate className="secondary" disabled={pending}>Any time works</button>
      </div>
      {notice && <p role="status" className="text-sm text-emerald-700">{notice}</p>}
    </>}
  </form>;
}

export function BookingSetupPage() {
  const navigate = useNavigate();

  return <section className="max-w-2xl">
    <h1>Set up your schedule</h1>
    <p className="subtitle">Choose times that usually work for you.</p>
    <BookingPreferencesForm firstLogin onSave={() => navigate('/dashboard/student', { replace: true })} />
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
