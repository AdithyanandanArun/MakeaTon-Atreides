import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { apiRequest } from '../../api/client.js';
import { RegistrationSummary } from './EnrolmentPage.jsx';

export function StudentRecordsPage() {
  const [query, setQuery] = useState({ search: '', page: 1 });
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');
  const [expandedId, setExpandedId] = useState(null);

  useEffect(() => {
    const controller = new AbortController();
    setExpandedId(null);
    const params = new URLSearchParams(query);
    apiRequest(`/api/v1/students?${params}`, { signal: controller.signal }).then(setResult)
      .catch(failure => { if (!controller.signal.aborted) setError(failure.message); });
    return () => controller.abort();
  }, [query]);

  function saveRecord(record) {
    setResult(current => ({ ...current, items: current.items.map(item => item.id === record.id ? record : item) }));
  }

  return <section>
    <h1>Student records</h1>
    <p className="subtitle">Find a student to review their registration, documents and licence applications.</p>
    <form className="auth-form search-students" onSubmit={event => {
      event.preventDefault();
      setError('');
      setQuery({ search: new FormData(event.currentTarget).get('search'), page: 1 });
    }}>
      <label>Search by name, email, or phone<input name="search" maxLength={120} /></label>
      <button>Search</button>
    </form>
    {error && <p role="alert">{error}</p>}
    {result && <>
      <ul className="grid gap-2">
        {result.items.map(item => {
          const open = expandedId === item.id;
          return <li key={item.id} className="min-w-0">
            <button className="panel student-row" onClick={() => setExpandedId(open ? null : item.id)}
              aria-expanded={open} aria-controls={`record-${item.id}`}>
              <strong>{item.display_name}</strong><span>{item.phone}</span>
              <span>{open ? 'Hide record' : 'View record'} <span aria-hidden="true">{open ? '▴' : '▾'}</span></span>
            </button>
            <div id={`record-${item.id}`} hidden={!open}>
              {open && <section className="max-w-xl px-3 pt-4" aria-label={`Record for ${item.display_name}`}>
                <Link className="mb-4 inline-block underline" to={`/students/${item.id}/documents`}>Review documents</Link>
                <Link className="mb-4 ml-4 inline-block underline" to={`/students/${item.id}/licensing`}>Licence applications</Link>
                <SetupSummary id={item.id} />
                <RegistrationSummary record={item} />
                {item.registrations.filter(row => ['submitted', 'trial_requested'].includes(row.status))
                  .map(row => <ReviewForm key={row.id} studentId={item.id} row={row} onSave={saveRecord} />)}
              </section>}
            </div>
          </li>;
        })}
      </ul>
      {result.total === 0 && <p>No student records found.</p>}
      <div className="pagination">
        <button disabled={query.page <= 1} onClick={() => setQuery({ ...query, page: query.page - 1 })}>Previous</button>
        <span>Page {result.page}</span>
        <button disabled={result.page * result.page_size >= result.total} onClick={() => setQuery({ ...query, page: query.page + 1 })}>Next</button>
      </div>
    </>}
  </section>;
}

function ReviewForm({ studentId, row, onSave }) {
  const [courses, setCourses] = useState([]);
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  const isTrial = row.status === 'trial_requested';

  useEffect(() => {
    if (isTrial) return;
    const controller = new AbortController();
    apiRequest(`/api/v1/students/course-options?category=${row.category}`, { signal: controller.signal })
      .then(setCourses).catch(failure => { if (!controller.signal.aborted) setError(failure.message); });
    return () => controller.abort();
  }, [isTrial, row.category]);

  async function submit(event) {
    event.preventDefault();
    const values = new FormData(event.currentTarget, event.nativeEvent.submitter);
    const body = isTrial ? { booking_id: Number(values.get('booking')) } : {
      status: values.get('status'), course_id: Number(values.get('course')) || null,
      reason: values.get('reason').trim() || null,
    };
    setPending(true);
    setError('');
    try {
      onSave(await apiRequest(`/api/v1/students/${studentId}/registrations/${row.id}/${isTrial ? 'convert' : 'review'}`,
        { method: 'POST', body }));
    } catch (failure) {
      setError(failure.message);
    } finally {
      setPending(false);
    }
  }

  return <form className="auth-form my-4 rounded border border-slate-200 p-4" onSubmit={submit}>
    <h3 className="font-semibold capitalize">{row.category.replaceAll('_', ' ')} review</h3>
    {isTrial ? <>
      <label>Completed trial booking ID<input name="booking" type="number" min="1" required /></label>
      <button disabled={pending}>Convert trial to enrolment</button>
    </> : <>
      <label>Course<select name="course"><option value="">Select a course</option>
        {courses.map(course => <option key={course.id} value={course.id}>{course.name}</option>)}
      </select></label>
      <label>Rejection reason<input name="reason" maxLength={500} /></label>
      <button disabled={pending || !courses.length} name="status" value="approved">Approve</button>
      <button disabled={pending} name="status" value="rejected">Reject</button>
    </>}
    {error && <p role="alert">{error}</p>}
  </form>;
}

function SetupSummary({ id }) {
  const [info, setInfo] = useState(null);
  useEffect(() => {
    const controller = new AbortController();
    apiRequest(`/api/v1/students/${id}/setup`, { signal: controller.signal })
      .then(setInfo).catch(() => { if (!controller.signal.aborted) setInfo({ failed: true }); });
    return () => controller.abort();
  }, [id]);
  if (info?.failed) return <p role="alert">Could not load learner preferences.</p>;
  if (!info?.category) return null;
  return <div className="panel mb-4 break-words">
    <h3>Student preferences</h3>
    <p>Age {info.age} · {info.both ? 'Both categories' : info.category.replace('_', '-')}</p>
    <p>{info.has_learner_licence ? 'Learner’s licence reported · check verification' : 'Needs learner’s licence'}</p>
    <p>Address · {info.address}</p>
    <p>Pickup · {info.pickup}</p><p>Drop-off · {info.dropoff}</p>
    {!info.route_id && <p>Custom stops require approval before use.</p>}
  </div>;
}
