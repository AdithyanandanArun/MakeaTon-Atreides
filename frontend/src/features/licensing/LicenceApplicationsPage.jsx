import { useEffect, useState } from 'react';
import { apiRequest } from '../../api/client.js';

export function LicenceApplicationsPage() {
  const [applications, setApplications] = useState(null);
  const [studentId, setStudentId] = useState(null);
  const [pendingReview, setPendingReview] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    const options = { signal: controller.signal };
    apiRequest('/api/v1/students/me', options)
      .then(student => {
        setStudentId(student.id);
        return apiRequest(`/api/v1/students/${student.id}/licensing`, options);
      })
      .then(setApplications)
      .catch(failure => { if (!controller.signal.aborted) setError(failure.message); });
    return () => controller.abort();
  }, []);

  async function submitReview(event, application) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    setError('');
    setPendingReview(application.id);
    try {
      const updated = await apiRequest(`/api/v1/students/${studentId}/licensing/${application.id}/review`, {
        method: 'POST',
        body: {
          rating: Number(values.get('rating')),
          feedback: values.get('feedback').trim() || null,
        },
      });
      setApplications(rows => rows.map(row => row.id === updated.id ? updated : row));
    } catch (failure) {
      setError(failure.message);
    } finally {
      setPendingReview(null);
    }
  }

  return <section className="max-w-2xl">
    <h1>Licence applications</h1>
    <p className="subtitle">Check application status, test appointments and results.</p>
    {error && <p role="alert">{error}</p>}
    {!applications && !error && <p role="status">Loading applications…</p>}
    {applications?.length === 0 && <p className="empty-state">No licence applications yet.</p>}
    <div className="grid gap-4">
      {applications?.map(application => <article key={application.id} className="rounded border border-slate-200 bg-white p-4">
        <ApplicationSummary application={application} />
        {['passed', 'issued'].includes(application.status) && application.attempts.at(-1)?.outcome === 'passed' && !application.review && <form
          className="auth-form mt-4 rounded border border-slate-200 p-4"
          onSubmit={event => submitReview(event, application)}
        >
          <h3 className="font-semibold">How was your training?</h3>
          <p>Share private feedback with the school. This stays in FirstGear.</p>
          <label>Rating<select name="rating" defaultValue="" required>
            <option value="" disabled>Choose a rating</option>
            {[5, 4, 3, 2, 1].map(rating => <option key={rating} value={rating}>{rating} · {rating === 5 ? 'Excellent' : rating === 1 ? 'Needs improvement' : 'Good'}</option>)}
          </select></label>
          <label>Comments<textarea name="feedback" maxLength={2000} rows={3} placeholder="What went well or could be better?" /></label>
          <button disabled={pendingReview === application.id || !studentId}>
            {pendingReview === application.id ? 'Submitting…' : 'Submit feedback'}
          </button>
        </form>}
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
    {application.practice_prompt && <div className="my-3 rounded border border-amber-300 bg-amber-50 p-3">
      <h3 className="font-semibold">Practice before your retest</h3>
      <p>{application.practice_prompt}</p>
      {application.retest_prompt && <p className="mt-1">{application.retest_prompt}</p>}
    </div>}
    {application.next_course_offer && <div className="my-3 rounded border border-blue-200 bg-blue-50 p-3">
      <h3 className="font-semibold">A next step for you: {application.next_course_offer.name}</h3>
      <p>{application.next_course_offer.reason}</p>
      <p>{application.next_course_offer.category.replaceAll('_', ' ')} · ₹{application.next_course_offer.price}</p>
      <p>Contact the school to discuss this course.</p>
    </div>}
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
    {application.review && <p className="mt-3 rounded bg-emerald-50 p-3" role="status">
      Feedback submitted · {application.review.rating}/5{application.review.feedback ? ` · ${application.review.feedback}` : ''}
    </p>}
  </>;
}
