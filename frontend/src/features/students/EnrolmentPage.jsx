import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { apiRequest } from '../../api/client.js';

const profilePath = '/api/v1/students/me';

export function EnrolmentPage() {
  const [record, setRecord] = useState(null);
  const [setup, setSetup] = useState(null);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    apiRequest('/api/v1/students/me/setup', { signal: controller.signal })
      .then(setSetup).catch(() => { if (!controller.signal.aborted) setSetup({}); });
    apiRequest(profilePath, { signal: controller.signal }).then(setRecord).catch(failure => {
      if (!controller.signal.aborted && failure.status !== 404) setError(failure.message);
    }).finally(() => {
      if (!controller.signal.aborted) setReady(true);
    });
    return () => controller.abort();
  }, []);

  async function save(event, path, method, payload) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    setPending(true);
    setError('');
    try {
      setRecord(await apiRequest(path, { method, body: payload(values) }));
    } catch (failure) {
      setError(failure.message);
    } finally {
      setPending(false);
    }
  }

  return <section className="max-w-xl">
    <h1>Training registration</h1>
    <p className="subtitle">Update your contact details and choose your training categories.</p>
    <Link to="/choose-course" className="mb-4 inline-block font-semibold text-blue-700 underline">Compare course packages</Link>
    {error && <p role="alert" className="mb-4">{error} <Link to="/account" className="underline">Account</Link></p>}
    {!ready && <p role="status">Loading registration…</p>}
    {ready && <form className="auth-form search-students" key={record?.phone} onSubmit={event => save(
      event, profilePath, 'PUT', values => ({ phone: values.get('phone') }),
    )}>
      <label>Phone number<input name="phone" type="tel" defaultValue={record?.phone} required /></label>
      <button disabled={pending}>Save profile</button>
    </form>}
    {record && setup && <>
      <form className="auth-form mb-8" onSubmit={event => save(
        event, `${profilePath}/registrations`, 'POST',
        values => ({ categories: values.getAll('category'), path: values.get('path') }),
      )}>
        <fieldset className="grid gap-2">
          <legend className="font-semibold">Training categories</legend>
          <label className="!flex"><input name="category" type="checkbox" defaultChecked={setup.both || setup.category === "two_wheeler"} value="two_wheeler" /> Two-wheeler</label>
          <label className="!flex"><input name="category" type="checkbox" defaultChecked={setup.both || setup.category === "four_wheeler"} value="four_wheeler" /> Four-wheeler</label>
        </fieldset>
        <label>Application path<select name="path"><option value="direct">Direct enrolment</option><option value="trial">Trial lesson</option></select></label>
        <button disabled={pending}>Submit application</button>
      </form>
      <RegistrationSummary record={record} />
    </>}
  </section>;
}

export function RegistrationSummary({ record }) {
  return <ul className="grid gap-3">
    {record.registrations.map(row => <li key={row.id} className="rounded border border-slate-200 bg-white p-4">
      <p className="font-semibold capitalize">{row.category.replaceAll('_', ' ')} <span className="state" data-state={row.status}>{row.status.replaceAll('_', ' ')}</span></p>
      {row.pending_requirements.map(item => <p key={item}>{item}</p>)}
      {row.course_id && <p>Assigned course #{row.course_id}</p>}
      {row.requested_course_name && <p>Requested {row.requested_course_name}
        {row.requested_extra_lessons > 0 && ` · ${row.requested_extra_lessons} extra sessions`}</p>}
      <ul className="mt-3 text-sm text-slate-600">
        {row.history.map((entry, index) => <li key={index}>
          {new Date(entry.occurred_at).toLocaleString()} · {entry.status.replaceAll('_', ' ')} {entry.reason && `· ${entry.reason}`}
        </li>)}
      </ul>
    </li>)}
  </ul>;
}
