import {Action,Field,Panel} from '../../app/Desk';
import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';

import { apiRequest } from '../../api/client.js';
import { ApplicationSummary } from './LicenceApplicationsPage.jsx';

const apiOrigin = (import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000').replace(/\/$/, '');

export function RtoApplicationsPage() {
  const { studentId } = useParams();
  const path = `/api/v1/students/${studentId}/licensing`;
  const [applications, setApplications] = useState([]);
  const [documents, setDocuments] = useState(null);
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  const [kind, setKind] = useState('learner');
  const [category, setCategory] = useState('two_wheeler');
  const [paperwork, setPaperwork] = useState(null);

  useEffect(() => {
    const controller = new AbortController();
    setPaperwork(null);
    apiRequest(`${path}/paperwork?kind=${kind}&category=${category}`, { signal: controller.signal })
      .then(setPaperwork)
      .catch(failure => { if (!controller.signal.aborted) setError(failure.message); });
    return () => controller.abort();
  }, [path, kind, category]);

  useEffect(() => {
    const controller = new AbortController();
    const options = { signal: controller.signal };
    Promise.all([apiRequest(path, options), apiRequest(`/api/v1/students/${studentId}/documents`, options)])
      .then(([records, checklist]) => { setApplications(records); setDocuments(checklist); })
      .catch(failure => { if (!controller.signal.aborted) setError(failure.message); });
    return () => controller.abort();
  }, [path, studentId]);

  async function submit(event, endpoint, method, payload) {
    event.preventDefault();
    const form = event.currentTarget;
    setError('');
    setPending(true);
    try {
      const record = await apiRequest(endpoint, { method, body: payload(new FormData(form)) });
      setApplications(current => current.some(item => item.id === record.id)
        ? current.map(item => item.id === record.id ? record : item) : [...current, record]);
      form.reset();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setPending(false);
    }
  }

  return <section className="max-w-2xl">
    <h1 className="mb-6 text-3xl font-bold">Licence applications for student #{studentId}</h1>
    <Link className="underline" to={`/students/${studentId}/documents`}>Review supporting documents</Link>
    <a className="desk-link" href="https://sarathi.parivahan.gov.in/" target="_blank" rel="noreferrer">Open Sarathi portal</a>
    <Panel label="Record an existing licence">
      <Action path={`/students/${studentId}/licensing/existing`} label="Record verified licence" onDone={a=>setApplications(list=>[...list,a])}>
        <Field name="kind" choices={['learner','driving']}/><Field name="category" choices={['two_wheeler','four_wheeler']}/>
        <Field name="document_id" label="Verified proof" choices={[[ '', 'Choose proof'],...(documents?.documents||[]).filter(d=>d.status==='verified' && d.kind.endsWith('_licence')).map(d=>[d.id,d.kind.replaceAll('_',' ')+' · '+d.id.slice(0,6)])]}/>
        <Field name="number" label="Licence number"/><Field name="valid_from" type="date"/><Field name="valid_until" type="date"/>
      </Action>
    </Panel>
    {paperwork && <dl className="my-4 grid gap-2 rounded border border-slate-200 bg-white p-4">
      <div><dt className="font-semibold">Student</dt><dd>{paperwork.display_name}</dd></div>
      <div><dt className="font-semibold">Contact</dt><dd>{paperwork.email} · {paperwork.phone}</dd></div>
      <div><dt className="font-semibold">Pending verification</dt><dd>{paperwork.missing_documents.join(', ') || 'None'}</dd></div>
    </dl>}
    {error && <p className="my-3" role="alert">{error}</p>}
    <form className="auth-form my-6 max-w-md" onSubmit={event => submit(
      event, path, 'POST', values => ({ category: values.get('category'), kind: values.get('kind') }),
    )}>
      <label>Category<select name="category" value={category} onChange={event => setCategory(event.target.value)}><option value="two_wheeler">Two-wheeler</option><option value="four_wheeler">Four-wheeler</option></select></label>
      <label>Licence type<select name="kind" value={kind} onChange={event => setKind(event.target.value)}><option value="learner">Learner licence</option><option value="driving">Driving licence</option></select></label>
      <button disabled={pending}>Prepare application</button>
    </form>
    <div className="grid gap-4">
      {applications.map(application => <article key={application.id} className="rounded border border-slate-200 bg-white p-4">
        <ApplicationSummary application={application} />
        <a className="my-2 inline-block underline" href={`${apiOrigin}${path}/${application.id}/paperwork`}>Download preparation worksheet</a>
        {application.status==='scheduled' && <Panel label="Cancel appointment">
          <Action path={`/students/${studentId}/licensing/${application.id}/cancel`} method="PUT" label="Cancel appointment" confirmText="Cancel this appointment?" prepare={v=>({...v,attempt_number:application.attempts.at(-1).number})} onDone={a=>setApplications(rows=>rows.map(r=>r.id===a.id?a:r))}><Field name="reason"/></Action>
        </Panel>}
        <ApplicationAction application={application} path={`${path}/${application.id}`} documents={documents}
          pending={pending} submit={submit} />
      </article>)}
    </div>
  </section>;
}

function ApplicationAction({ application, path, documents, pending, submit }) {
  const { status } = application;
  if (status === 'prepared') {
    return <form className="auth-form mt-4" onSubmit={event => submit(event, `${path}/submission`, 'PUT',
      values => ({ external_reference: values.get('reference') }))}>
      <label>External application reference<input name="reference" maxLength={100} required /></label>
      <button disabled={pending}>Record submission</button>
    </form>;
  }
  if (['submitted', 'failed'].includes(status)) {
    return <form className="auth-form mt-4" onSubmit={event => submit(event, `${path}/appointments`, 'POST',
      values => ({ starts_at: new Date(values.get('starts_at')).toISOString(), location: values.get('location'), booking_id: Number(values.get('booking_id')) || null }))}>
      <label>Appointment date and time<input type="datetime-local" name="starts_at" required /></label>
      <label>Test location<input name="location" maxLength={180} required /></label>
      {application.kind === 'driving' && <label>Fleet test reservation ID<input name="booking_id" type="number" min="1" required /></label>}
      <button disabled={pending}>Record appointment</button>
    </form>;
  }
  if (status === 'scheduled') {
    return <form className="auth-form mt-4" onSubmit={event => submit(event, `${path}/result`, 'PUT',
      values => ({ attempt_number: application.attempts.at(-1).number, outcome: values.get('outcome'), failure_reason: values.get('reason').trim() || null }))}>
      <label>Outcome<select name="outcome"><option value="passed">Passed</option><option value="failed">Failed</option></select></label>
      <label>Failure reason<input name="reason" maxLength={500} /></label>
      <button disabled={pending}>Record result</button>
    </form>;
  }
  if (status === 'passed') {
    const licence = documents?.documents.find(doc => doc.kind === `${application.kind}_licence` && doc.status === 'verified');
    return <form className="auth-form mt-4" onSubmit={event => submit(event, `${path}/licence`, 'PUT',
      values => ({ ...Object.fromEntries(values), document_id: licence.id }))}>
      {licence ? <p>Verified copy · {licence.filename}</p> : <p>Upload and verify the licence copy first.</p>}
      <label>Licence number<input name="number" maxLength={100} required /></label>
      <label>Valid from<input type="date" name="valid_from" required /></label>
      <label>Valid through<input type="date" name="valid_until" required /></label>
      <button disabled={pending || !licence}>Record issued licence</button>
    </form>;
  }
  return null;
}
