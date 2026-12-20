import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';

import { apiRequest } from '../../api/client.js';
import { humanize, plural, rupees } from '../../utils/format.js';

const endpoint = '/api/v1/students/me/course-options';

function PackageCard({ course, category, registration, extraPrice, pending, onSelect }) {
  const selected = registration?.requested_course_id === course.id;
  const approved = registration?.status === 'approved';
  const assigned = approved && registration.course_id === course.id;
  const [extras, setExtras] = useState(selected ? registration.requested_extra_lessons : 0);
  const blocked = course.unavailable_reasons.length > 0;
  const extraCount = Number(extras);
  const version = course.current_version;
  const practical = version.lesson_types.find(lesson =>
    lesson.type === 'practical' && (!lesson.vehicle_category || lesson.vehicle_category === category));

  return <article className="panel p-5">
    <div className="flex flex-wrap items-start justify-between gap-2">
      <h3 className="text-lg font-semibold">{course.name}</h3>
      {(assigned || selected) && <span className="text-sm font-semibold text-emerald-700">{assigned ? 'Assigned' : 'Requested'}</span>}
    </div>
    <p className="mt-1 text-xl font-bold">{rupees(course.package_price)}</p>
    <p className="mt-1 text-sm text-slate-600">
      {plural(course.lesson_count, 'practical session')}{practical && ` · ${practical.duration_minutes} min each`}
    </p>
    {version.included_services.length > 0 && <ul className="my-4 list-disc space-y-1 pl-5 text-sm text-slate-700">
      {version.included_services.map(service => <li key={service}>{service}</li>)}
    </ul>}
    {blocked ? <ul className="mt-3 space-y-1 text-sm text-slate-600">
      {course.unavailable_reasons.map(reason => <li key={reason}>{reason}</li>)}
    </ul> : !approved && <form className="auth-form mt-4" onSubmit={event => {
      event.preventDefault();
      onSelect(course.id, category, extraCount);
    }}>
      <label>Extra sessions<input type="number" min="0" max="100" step="1" inputMode="numeric"
        value={extras} onChange={event => setExtras(event.target.value)} disabled={pending} /></label>
      <p className="text-sm text-slate-600">
        {rupees(extraPrice)} per extra session · {plural(course.lesson_count + extraCount, 'session')} total
      </p>
      <p className="font-semibold">{rupees(Number(course.package_price) + extraCount * Number(extraPrice))} before applicable taxes and fees</p>
      <button disabled={pending}>{selected ? 'Update request' : 'Request this course'}</button>
    </form>}
  </article>;
}

export function CourseChoicesPage() {
  const [catalog, setCatalog] = useState(null);
  const [attempt, setAttempt] = useState(0);
  const [pending, setPending] = useState(false);
  const [loadError, setLoadError] = useState('');
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    apiRequest(endpoint, { signal: controller.signal }).then(setCatalog).catch(failure => {
      if (!controller.signal.aborted) setLoadError(failure.status === 404
        ? 'Complete your student profile to see matching courses.' : failure.message);
    });
    return () => controller.abort();
  }, [attempt]);

  async function select(courseId, category, extraLessons) {
    setPending(true);
    setError('');
    setMessage('');
    try {
      const record = await apiRequest(endpoint + '/selection', { method: 'PUT', body: {
        course_id: courseId, category, extra_lessons: extraLessons,
      } });
      setCatalog(current => ({ ...current, registrations: record.registrations }));
      const registration = record.registrations.find(row => row.category === category);
      setMessage(registration.status === 'trial_requested'
        ? 'Course preference saved for after your trial.'
        : 'Course request saved. The school can now review it and prepare your invoice.');
    } catch (failure) {
      setError(failure.status === 409
        ? 'This package or registration changed. Reload the page or ask the school to review it.'
        : failure.message);
    } finally {
      setPending(false);
    }
  }

  return <section className="mx-auto max-w-5xl">
    <h1>Choose a course</h1>
    <p className="subtitle">Compare packages for your vehicle category, then send your choice to the school.</p>
    {loadError && <div className="panel p-4">
      <p role="alert">{loadError}</p>
      <div className="mt-3 flex flex-wrap gap-4">
        <Link to="/settings/booking-setup" className="text-blue-700 underline">Open student setup</Link>
        <button className="text-blue-700 underline" onClick={() => { setLoadError(''); setAttempt(n => n + 1); }}>Try again</button>
      </div>
    </div>}
    {!catalog && !loadError && <p role="status">Loading course choices…</p>}
    {error && <p role="alert" className="mb-4 text-red-700">{error}</p>}
    {message && <p role="status" className="mb-4 text-emerald-700">{message}</p>}
    {catalog?.groups.map(group => {
      const registration = catalog.registrations.find(row => row.category === group.category);
      return <section key={group.category} className="mb-7">
        <h2 className="mb-3 text-xl font-semibold">{humanize(group.category)} courses</h2>
        {registration?.status === 'approved' && <p className="mb-3 text-sm text-slate-700">
          Your registration is approved. Contact the school to change the package or add lessons to an existing invoice.
        </p>}
        {!group.courses.length && <p className="panel p-4 text-slate-600">The school has no published courses for this category yet.</p>}
        <div className="grid gap-4 lg:grid-cols-2">
          {group.courses.map(course => <PackageCard key={course.id} course={course} category={group.category}
            registration={registration} extraPrice={catalog.extra_lesson_price} pending={pending} onSelect={select} />)}
        </div>
      </section>;
    })}
    {catalog && <div className="flex flex-wrap gap-4">
      <Link className="inline-flex min-h-11 items-center font-semibold text-blue-700 underline"
        to={catalog.has_learner_licence ? '/documents?kind=learner_licence' : '/documents'}>Continue to documents</Link>
      <Link className="inline-flex min-h-11 items-center text-blue-700 underline" to="/enrolment">Training registration and trials</Link>
    </div>}
  </section>;
}
