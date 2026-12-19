import { announceSessionChange } from '../../api/session';
import { useState } from 'react';
import { Link, useNavigate, useLocation } from 'react-router-dom';

import { apiRequest } from '../../api/client.js';

export function SignInPage() {
  const navigate = useNavigate();
  const next = useLocation().state?.next || '/home';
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
      if (account.role === 'student' && next === '/home') {
        const preferences = await apiRequest('/api/v1/auth/me/booking-preferences');
        if (!preferences.configured) {
          navigate('/settings/booking-setup', { replace: true });
          return;
        }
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
    <p className="subtitle">Sign in to your FirstGear account.</p>
    <form className="auth-form" onSubmit={submit}>
      <label>Email<input name="email" type="email" placeholder="you@example.com" autoComplete="username" required /></label>
      <label>Password<input name="password" type="password" placeholder="Enter your password" autoComplete="current-password" required maxLength={128} /></label>
      {error && <p role="alert">{error}</p>}
      <button disabled={pending}>{pending ? 'Signing in…' : 'Sign in'}</button>
    </form>
    <Link className="mt-5 inline-block underline" to="/sign-up">Create a student account</Link>
  <details><summary>Install FirstGear</summary><p>On iPhone, open Safari’s Share menu and choose Add to Home Screen. On Android or desktop, choose Install app in the browser menu if available.</p></details>
  </section></div>;
}
