import { useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';

import { apiRequest } from '../../api/client.js';
import { announceSessionChange } from '../../api/session.js';

export function ForgotPasswordPage() {
  const [done, setDone] = useState(false);
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);

  async function submit(event) {
    event.preventDefault();
    const body = Object.fromEntries(new FormData(event.currentTarget));
    setPending(true);
    setError('');
    try {
      await apiRequest('/api/v1/auth/forgot-password', { method: 'POST', body });
      setDone(true);
    } catch (failure) {
      setError(failure.status === 503
        ? 'Password reset email is unavailable. Contact your school administrator or whoever manages this deployment.'
        : failure.message);
    } finally {
      setPending(false);
    }
  }

  return <section className="max-w-lg">
    <h1 className="text-3xl font-bold">Forgot password?</h1>
    {done ? <p className="subtitle" role="status">
      If an active account uses that email, you’ll receive a password reset link. Check your inbox and spam folder.
    </p> : <>
      <p className="subtitle">Enter the email you use to sign in to FirstGear.</p>
      <form className="auth-form mb-5" onSubmit={submit}>
        <label>Email<input type="email" name="email" autoComplete="username" maxLength={254} required /></label>
        {error && <p role="alert">{error}</p>}
        <button disabled={pending}>{pending ? 'Requesting link…' : 'Send reset link'}</button>
      </form>
    </>}
    <Link to="/sign-in" className="inline-flex min-h-11 items-center text-blue-700 underline">Back to sign-in</Link>
  </section>;
}

export function ResetPasswordPage() {
  const { hash } = useLocation();
  const token = new URLSearchParams(hash.slice(1)).get('token') || '';
  const navigate = useNavigate();
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);

  async function submit(event) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const password = fields.get('password');
    if (password !== fields.get('confirmation')) {
      setError('The passwords must match.');
      return;
    }
    setPending(true);
    setError('');
    try {
      await apiRequest('/api/v1/auth/reset-password', { method: 'POST', body: { token, password } });
      announceSessionChange();
      navigate('/sign-in', { replace: true, state: { passwordReset: true } });
    } catch (failure) {
      setError({
        400: 'This reset link is invalid or expired. Request a new one.',
        422: 'Choose a different password with at least 15 characters.',
      }[failure.status] || failure.message);
    } finally {
      setPending(false);
    }
  }

  return <section className="max-w-lg">
    <h1 className="text-3xl font-bold">Reset your password</h1>
    {/^[A-Za-z0-9_-]{43}$/.test(token) ? <>
      <p className="subtitle">Choose a new password with at least 15 characters.</p>
      <form className="auth-form mb-5" onSubmit={submit}>
        <label>New password<input type="password" name="password" autoComplete="new-password" minLength={15} maxLength={128} required /></label>
        <label>Confirm new password<input type="password" name="confirmation" autoComplete="new-password" minLength={15} maxLength={128} required /></label>
        {error && <p role="alert">{error}</p>}
        <button disabled={pending}>{pending ? 'Saving…' : 'Reset password'}</button>
      </form>
    </> : <p className="subtitle">Open the full reset link from your email or request a new one.</p>}
    <Link to="/forgot-password" className="inline-flex min-h-11 items-center text-blue-700 underline">Request a new link</Link>
  </section>;
}
