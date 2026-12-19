import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';

import { apiRequest } from '../../api/client.js';

export function SignInPage() {
  const navigate = useNavigate();
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);

  async function submit(event) {
    event.preventDefault();
    const body = Object.fromEntries(new FormData(event.currentTarget));
    setError('');
    setPending(true);
    try {
      const account = await apiRequest('/api/v1/auth/login', { method: 'POST', body });
      if (account.role === 'student') {
        const preferences = await apiRequest('/api/v1/auth/me/booking-preferences');
        if (!preferences.configured) {
          navigate('/settings/booking-setup', { replace: true });
          return;
        }
      }
      navigate('/account', { replace: true });
    } catch (failure) {
      setError(failure.message);
    } finally {
      setPending(false);
    }
  }

  return <section className="max-w-md">
    <h1 className="mb-6 text-3xl font-bold">Sign in</h1>
    <form className="auth-form" onSubmit={submit}>
      <label>Email<input name="email" type="email" autoComplete="username" required /></label>
      <label>Password<input name="password" type="password" autoComplete="current-password" required maxLength={128} /></label>
      {error && <p role="alert">{error}</p>}
      <button disabled={pending}>{pending ? 'Signing in…' : 'Sign in'}</button>
    </form>
    <Link className="mt-5 inline-block underline" to="/sign-up">Create a student account</Link>
  </section>;
}
