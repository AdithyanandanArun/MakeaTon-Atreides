import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';

import { apiRequest } from '../../api/client.js';

export function StudentSignupPage() {
  const navigate = useNavigate();
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);

  async function submit(event) {
    event.preventDefault();
    const body = Object.fromEntries(new FormData(event.currentTarget));
    setPending(true);
    setError('');
    try {
      await apiRequest('/api/v1/auth/signup', { method: 'POST', body });
      navigate('/sign-in', { replace: true });
    } catch (failure) {
      setError(failure.message);
    } finally {
      setPending(false);
    }
  }

  return <section className="max-w-md">
    <h1 className="mb-6 text-3xl font-bold">Create a student account</h1>
    <form className="auth-form" onSubmit={submit}>
      <label>Full name<input name="display_name" autoComplete="name" maxLength={120} required /></label>
      <label>Email<input name="email" type="email" autoComplete="username" required /></label>
      <label>Password<input name="password" type="password" autoComplete="new-password" minLength={15} maxLength={128} required /></label>
      <p className="text-sm text-slate-600">Use at least 15 characters.</p>
      {error && <p role="alert">{error}</p>}
      <button disabled={pending}>{pending ? 'Creating account…' : 'Create account'}</button>
    </form>
    <Link className="mt-5 inline-block underline" to="/sign-in">Already have an account?</Link>
  </section>;
}
