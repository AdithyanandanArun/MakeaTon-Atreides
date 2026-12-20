import { useEffect, useState } from 'react';
import { Link, Navigate, useLocation } from 'react-router-dom';

import { apiRequest } from '../api/client';
import { useAuth } from '../context/AuthContext';
import { homeFor } from './home';

const returnState = { fromSchoolSetup: true };

const steps = [
  {
    key: 'school_policy',
    title: 'Review school policy',
    detail: 'Save your opening hours, lesson durations and cancellation rules.',
    href: '/operations?page=school_policy',
  },
  {
    key: 'course',
    title: 'Add a course',
    detail: 'Set the price, vehicle category and number of lessons for your first package.',
    href: '/operations?page=courses',
  },
  {
    key: 'instructor_profile',
    title: 'Set up an instructor',
    detail: 'Create an instructor login, then save their qualifications and weekly availability.',
    href: '/operations?page=instructors',
  },
  {
    key: 'vehicle',
    title: 'Add a training vehicle',
    detail: 'Register an active car or scooter. Add its papers and transmission details in the fleet workspace.',
    href: '/operations?page=fleet',
  },
  {
    key: 'route',
    title: 'Add a training route',
    detail: 'Set a route with pickup and drop-off points that learners can choose when booking.',
    href: '/operations?page=routes',
  },
  {
    key: 'billing_settings',
    title: 'Set up your invoices',
    detail: 'Save the school’s billing name and applicable tax and payment settings.',
    href: '/finance',
  },
];

const dismissalKey = accountId => `firstgear.school-setup.dismissed.${accountId}`;

export function schoolSetupDismissed(accountId) {
  try {
    return localStorage.getItem(dismissalKey(accountId)) === '1';
  } catch {
    return false;
  }
}

function dismissSchoolSetup(accountId) {
  try {
    localStorage.setItem(dismissalKey(accountId), '1');
  } catch {
    // The dashboard is still accessible when browser storage is unavailable.
  }
}

export function SchoolSetup() {
  const { user } = useAuth();
  const { state } = useLocation();
  const [status, setStatus] = useState(null);
  const [error, setError] = useState('');
  const [refresh, setRefresh] = useState(0);
  const overview = homeFor(user.role);

  useEffect(() => {
    const controller = new AbortController();
    apiRequest('/api/v1/dashboard/school-setup', { signal: controller.signal })
      .then(setStatus)
      .catch(failure => {
        if (!controller.signal.aborted) setError(failure.message);
      });
    return () => controller.abort();
  }, [refresh]);

  const completed = status ? steps.filter(step => status[step.key]).length : 0;
  const allDone = completed === steps.length;
  if (state?.fromOwnerSignIn && (status?.has_school_activity || allDone)) {
    return <Navigate to={overview} replace />;
  }

  function retry() {
    setError('');
    setRefresh(count => count + 1);
  }

  return <section className="mx-auto max-w-3xl" aria-labelledby="school-setup-title">
    <h1 id="school-setup-title" className="text-3xl font-bold">Set up your school</h1>
    <p className="subtitle">Set up the basics before taking your first booking. Your checklist updates as you save changes.</p>
    {error ? <div className="panel mb-5 p-5">
      <p role="alert">Couldn’t load setup progress. {error}</p>
      <button className="mt-3 font-semibold text-blue-700 underline" type="button" onClick={retry}>Try again</button>
    </div> : !status ? <p className="mb-5" role="status">Loading setup progress…</p> : <>
      <div className="panel mb-5 p-5">
        <p className="font-semibold" id="school-setup-progress">{completed} of {steps.length} steps complete</p>
        <progress className="mt-2 w-full accent-blue-700" max={steps.length} value={completed} aria-labelledby="school-setup-progress" />
      </div>
      <ol className="space-y-3">
        {steps.map(step => {
          const needsLogin = step.key === 'instructor_profile' && !status.instructor_account;
          return <li key={step.key} className="panel flex flex-wrap items-center justify-between gap-3 p-4 sm:p-5">
            <div className="min-w-0 flex-1 basis-56">
              <p className={`text-xs font-semibold ${status[step.key] ? 'text-emerald-700' : 'text-slate-600'}`}>
                {status[step.key] ? 'Complete' : 'To do'}
              </p>
              <h2 className="mt-1 font-semibold">{step.title}</h2>
              <p className="mt-1 text-sm text-slate-600">{step.detail}</p>
            </div>
            <Link className="inline-flex min-h-11 items-center rounded-lg border border-slate-300 px-3 text-sm font-semibold text-blue-700"
              to={needsLogin ? '/accounts' : step.href} state={needsLogin ? { ...returnState, employeeRole: 'instructor' } : returnState}
              aria-label={needsLogin ? 'Create instructor account' : `${status[step.key] ? 'Review' : 'Open'}: ${step.title}`}>
              {needsLogin ? 'Create account' : status[step.key] ? 'Review' : 'Open'}
            </Link>
          </li>;
        })}
      </ol>
    </>}
    <div className="mt-6 flex flex-wrap items-center gap-x-5 gap-y-2">
      {allDone && <Link className="inline-flex min-h-11 items-center rounded-lg bg-blue-700 px-4 font-semibold text-white"
        to="/operations?page=enquiries">Add your first enquiry</Link>}
      <Link to={overview} onClick={() => dismissSchoolSetup(user.userId)}
        className="inline-flex min-h-11 items-center font-semibold text-blue-700 underline">
        {allDone ? 'Go to school overview' : 'Continue to overview'}
      </Link>
    </div>
  </section>;
}
