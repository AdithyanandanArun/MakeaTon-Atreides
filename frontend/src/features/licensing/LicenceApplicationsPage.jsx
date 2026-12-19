import { useEffect, useState } from 'react';
import { apiRequest } from '../../api/client.js';

export function LicenceApplicationsPage() {
  const [applications, setApplications] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    const options = { signal: controller.signal };
    apiRequest('/api/v1/students/me', options)
      .then(student => apiRequest(`/api/v1/students/${student.id}/licensing`, options))
      .then(setApplications)
      .catch(failure => { if (!controller.signal.aborted) setError(failure.message); });
    return () => controller.abort();
  }, []);

  return <section className="max-w-2xl">
    <h1>Licence applications</h1>
    <p className="subtitle">Check application status, test appointments and results.</p>
    {error && <p role="alert">{error}</p>}
    {!applications && !error && <p role="status">Loading applications…</p>}
    {applications?.length === 0 && <p>No licence applications yet.</p>}
    <div className="grid gap-4">
      {applications?.map(application => <article key={application.id} className="rounded border border-slate-200 bg-white p-4">
        <ApplicationSummary application={application} />
      </article>)}
    </div>
  </section>;
}

export function ApplicationSummary({ application }) {
  return <>
    <h2 className="font-semibold capitalize">
      {application.kind} licence · {application.category.replaceAll('_', ' ')}
      <span className="state" data-state={application.status}>{application.status}</span>
    </h2>
    {application.test_eligible_from && <p>Driving test eligible from {application.test_eligible_from}</p>}
    {application.external_reference && <p>External reference {application.external_reference}</p>}
    {application.pending_requirements.map(item => <p key={item}>{item}</p>)}
    <ul className="my-2 grid gap-1">
      {application.attempts.map(attempt => <li key={attempt.number}>
        Attempt {attempt.number} · {new Date(attempt.starts_at).toLocaleString()} · {attempt.location}
        {attempt.outcome && ` · ${attempt.outcome}`}
        {attempt.failure_reason && ` · ${attempt.failure_reason}`}
        {attempt.vehicle_id && ` · Vehicle #${attempt.vehicle_id}`}
        {attempt.instructor_id && ` · Instructor #${attempt.instructor_id}`}
      </li>)}
    </ul>
    {application.licence && <p>Licence {application.licence.number} · Valid through {application.licence.valid_until}</p>}
  </>;
}
