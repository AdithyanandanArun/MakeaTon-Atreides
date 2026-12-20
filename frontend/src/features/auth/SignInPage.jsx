import { announceSessionChange } from '../../api/session';
import { useState } from 'react';
import { Link, useNavigate, useLocation } from 'react-router-dom';

import { apiRequest } from '../../api/client.js';
import { schoolSetupDismissed } from '../../app/SchoolSetup.jsx';
import { useOwnerSetup } from './OwnerRegistrationPage.jsx';

const roles = [
  ['Owner', 'Set up the school and manage accounts'],
  ['Manager', 'Run schedules, billing, and school operations'],
  ['Technical staff', 'Handle enquiries, documents, and admissions'],
  ['Instructor', 'Teach lessons and record learner progress'],
  ['Parent', 'See progress and invoices for a linked learner'],
  ['Student', 'Book lessons and track your training'],
];

export function SignInPage() {
  const navigate = useNavigate();
  const { state } = useLocation();
  const next = state?.next || '/home';
  const { status: ownerSetup } = useOwnerSetup();
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);

  async function submit(event) {
    event.preventDefault();
    const body = Object.fromEntries(new FormData(event.currentTarget));
    setError('');
    setPending(true);
    try {
      const account = await apiRequest('/api/v1/auth/login', { method: 'POST', body });
      announceSessionChange();
      if (account.must_change_password) {
        navigate('/change-password', { replace: true });
        return;
      }
      if (account.role === 'student') {
        const preferences = await apiRequest('/api/v1/students/me/setup').catch(() => null);
        if (preferences && !preferences.configured) {
          navigate('/settings/booking-setup', { replace: true });
          return;
        }
      }
      if (account.role === 'administrator' && ['/', '/home'].includes(next)
        && !schoolSetupDismissed(account.operations_id)) {
        navigate('/school-setup', { replace: true, state: { fromOwnerSignIn: true } });
        return;
      }
      navigate(next, { replace: true });
    } catch (failure) {
      setError(failure.message);
    } finally {
      setPending(false);
    }
  }

  return <div className="gateway">
    <div className="pass"><span>FirstGear &nbsp; / &nbsp; Driving school</span>
      <p>Learn to drive.<br/>Go further.</p>
    </div>
    <section className="login">
    <p className="eyebrow">School portal</p>
    <h1 className="mb-2 text-3xl font-bold">Welcome back</h1>
    <p className="subtitle">Use your email and password. FirstGear opens the workspace for your role.</p>
    {state?.ownerCreated && <p className="mb-4 text-emerald-800" role="status">Your Owner account is ready. Sign in to set up the school.</p>}
    {state?.passwordReset && <p className="mb-4 text-emerald-800" role="status">Password changed. Sign in with your new password.</p>}
    <form className="auth-form" onSubmit={submit}>
      <label>Email<input name="email" type="email" placeholder="you@example.com" defaultValue={state?.email} autoComplete="username" required /></label>
      <label>Password<input name="password" type="password" placeholder="Enter your password" autoComplete="current-password" required maxLength={128} /></label>
      {error && <p role="alert">{error}</p>}
      <button disabled={pending}>{pending ? 'Signing in…' : 'Sign in'}</button>
    </form>
    <Link className="inline-flex min-h-11 items-center text-blue-700 underline" to="/forgot-password">Forgot password?</Link>
    <div className="mt-4">
      {ownerSetup?.owner_exists === false
        ? <Link className="inline-flex min-h-11 items-center font-semibold text-blue-700 underline" to="/setup-owner">Set up a new school</Link>
        : <Link className="inline-flex min-h-11 items-center text-blue-700 underline" to="/sign-up">Create a student account</Link>}
    </div>
    <aside aria-labelledby="sign-in-roles-title" className="mt-5 border-t border-slate-200 pt-4">
      <h2 id="sign-in-roles-title" className="font-semibold">Who can sign in?</h2>
      <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-3 text-sm">
        {roles.map(([role, description]) => <div key={role}>
          <dt className="font-semibold">{role}</dt><dd className="text-slate-600">{description}</dd>
        </div>)}
      </dl>
    </aside>
  <details><summary>Install FirstGear</summary><p>On iPhone, open Safari’s Share menu and choose Add to Home Screen. On Android or desktop, choose Install app in the browser menu if available.</p></details>
  </section></div>;
}
