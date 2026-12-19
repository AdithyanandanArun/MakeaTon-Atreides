import { useEffect, useState } from 'react';
import { apiRequest } from '../../api/client.js';

const apiOrigin = (import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000').replace(/\/$/, '');
const documentTypes = ['identity', 'address', 'photo', 'learner_licence', 'driving_licence'];

export function StudentDocumentsPage() {
  const [studentId, setStudentId] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    apiRequest('/api/v1/students/me', { signal: controller.signal })
      .then(student => setStudentId(student.id))
      .catch(failure => { if (!controller.signal.aborted) setError(failure.message); });
    return () => controller.abort();
  }, []);

  return <section className="max-w-2xl">
    <h1>Your documents</h1>
    <p className="subtitle">Upload your documents and follow their verification status.</p>
    {error && <p role="alert">{error}</p>}
    {studentId && <DocumentWorkspace studentId={studentId} />}
  </section>;
}

export function DocumentWorkspace({ studentId, staff = false }) {
  const path = `/api/v1/students/${studentId}/documents`;
  const [kind, setKind] = useState(!staff && new URLSearchParams(location.search).get('kind') === 'learner_licence' ? 'learner_licence' : 'identity');
  const [checklist, setChecklist] = useState(null);
  const [history, setHistory] = useState({});
  const [versions, setVersions] = useState([]);
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    Promise.all([apiRequest(path, { signal: controller.signal }), apiRequest(`${path}/history`, { signal: controller.signal })])
      .then(([checklist, versions]) => { setChecklist(checklist); setVersions(versions); })
      .catch(failure => { if (!controller.signal.aborted) setError(failure.message); });
    return () => controller.abort();
  }, [path]);

  async function update(event, documentId) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form, event.nativeEvent.submitter);
    const body = documentId ? {
      status: data.get('status'), reason: data.get('reason').trim() || null,
      expires_on: data.get('status') === 'verified' ? data.get('expires_on') || null : null,
    } : data;
    setError('');
    setPending(true);
    try {
      await apiRequest(documentId ? `${path}/${documentId}/review` : path,
        { method: documentId ? 'PUT' : 'POST', body });
      const [nextChecklist, nextVersions] = await Promise.all([apiRequest(path), apiRequest(`${path}/history`)]);
      setChecklist(nextChecklist);
      setVersions(nextVersions);
      setHistory({});
      form.reset();
      if (!documentId) setKind("identity");
    } catch (failure) {
      setError(failure.message);
    } finally {
      setPending(false);
    }
  }

  async function loadHistory(id) {
    try {
      const entries = await apiRequest(`${path}/${id}/reviews`);
      setHistory(current => ({ ...current, [id]: entries }));
    } catch (failure) {
      setError(failure.message);
    }
  }

  return <>
    {error && <p role="alert" className="mb-4">{error}</p>}
    {checklist && <div className="mb-4">
      <p className="text-sm text-slate-600">{checklist.missing.length
        ? 'Needs attention · ' + checklist.missing.join(', ').replaceAll('_', ' ')
        : 'Required documents verified; uploaded proofs are up to date'}</p>
      <ul aria-label="Document checklist" className="mt-2 grid gap-2 sm:grid-cols-2">
        {documentTypes.map(type => {
          const doc = checklist.documents.find(item => item.kind === type);
          return <li key={type} className="rounded border p-2 capitalize">{type.replaceAll('_', ' ')}: {doc ? doc.status : checklist.required.includes(type) ? 'missing' : 'not uploaded'}</li>;
        })}
      </ul>
    </div>}
    <form className="auth-form form-columns" onSubmit={update}>
      <label>Document type<select name="kind" value={kind} onChange={e=>setKind(e.target.value)}>{documentTypes.map(kind =>
        <option key={kind} value={kind}>{kind.replaceAll('_', ' ')}</option>)}</select></label>
      <label>File<input type="file" name="file" key={kind} accept={kind === "photo" ? "image/jpeg,image/png" : ".pdf,.jpeg,.jpg,.png"} required /></label>
      <p className="text-sm text-slate-600">{kind === "photo" ? "JPEG or PNG" : "PDF, JPEG or PNG"} up to 8 MiB</p>
      <button disabled={pending}>Upload document</button>
    </form>
    <ul className="grid gap-4 lg:grid-cols-2">
      {versions.map(doc => <li key={doc.id} className="rounded border border-slate-200 bg-white p-4">
        <p className="font-semibold capitalize">{doc.kind.replaceAll('_', ' ')} {checklist?.documents.some(current => current.id === doc.id) ? '· Current' : '· Previous version'} <span className="state" data-state={doc.status}>{doc.status}</span></p>
        <p>{doc.filename}{doc.expires_on && ` · Expires ${doc.expires_on}`}</p>
        <div className="my-2 flex flex-wrap gap-4">
          <a className="underline" href={`${apiOrigin}${path}/${doc.id}/file?preview=true`} target="_blank" rel="noreferrer">Preview</a>
          <a className="underline" href={`${apiOrigin}${path}/${doc.id}/file`}>Download</a>
          <button className="underline" onClick={() => loadHistory(doc.id)}>Review history</button>
        </div>
        {history[doc.id]?.map((entry, index) => <p key={index}>
          {new Date(entry.reviewed_at).toLocaleString()} · {entry.status} {entry.reason && `· ${entry.reason}`}
        </p>)}
        {staff && checklist?.documents.some(current => current.id === doc.id) && <form className="auth-form mt-4 max-w-md" onSubmit={event => update(event, doc.id)}>
          <label>Expiry date<input type="date" name="expires_on" /></label>
          <label>Review reason<input name="reason" maxLength={500} /></label>
          <button name="status" value="verified" disabled={pending}>Verify</button>
          <button name="status" value="rejected" disabled={pending}>Reject</button>
        </form>}
      </li>)}
    </ul>
  </>;
}
