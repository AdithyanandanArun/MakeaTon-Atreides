import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';

import { apiRequest } from '../../api/client.js';

export function AccountPage() {
  const navigate = useNavigate();
  const [account, setAccount] = useState(null);
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    apiRequest('/api/v1/auth/me', { signal: controller.signal })
      .then(setAccount)
      .catch(failure => {
        if (controller.signal.aborted) return;
        if (failure.status === 401) navigate('/sign-in', { replace: true });
        else setError(failure.message);
      });
    return () => controller.abort();
  }, [navigate]);

  async function endSession(method, path, body) {
    setPending(true);
    setError('');
    try {
      await apiRequest(path, { method, body });
      navigate('/sign-in', { replace: true });
    } catch (failure) {
      if (failure.status === 401) navigate('/sign-in', { replace: true });
      else setError(failure.message);
    } finally {
      setPending(false);
    }
  }

  function submitPassword(event) {
    event.preventDefault();
    endSession('PUT', '/api/v1/auth/password', Object.fromEntries(new FormData(event.currentTarget)));
  }

  return <section className="max-w-md">
    <h1 className="mb-6 text-3xl font-bold">Your account</h1>
    {error && <p role="alert" className="mb-4">{error}</p>}
    {!account && !error && <p role="status">Loading account…</p>}
    {account && <>
      <p className="font-semibold">{account.display_name}</p>
      <p>{account.email} · Operations ID #{account.operations_id}</p>
      <p className="capitalize">{account.role.replaceAll('_', ' ')}</p>
      {account.role === 'administrator' && <Link className="my-4 block underline" to="/accounts">Manage accounts</Link>}
      {['administrator', 'manager'].includes(account.role) &&
        <Link className="my-4 block underline" to="/audit">Audit history</Link>}
      {account.role === 'student' && <Link className="my-4 block underline" to="/enrolment">Training registration</Link>}
      {account.role === 'student' && <Link className="my-4 block underline" to="/documents">Your documents</Link>}
      {account.role === 'student' && <Link className="my-4 block underline" to="/licensing">Licence applications</Link>}
      {['administrator', 'manager', 'technical_staff'].includes(account.role) &&
        <Link className="my-4 block underline" to="/students">Student records</Link>}
      <button className="my-4 underline" onClick={() => endSession('POST', '/api/v1/auth/logout')} disabled={pending}>Sign out</button>
      <h2 className="mb-3 text-xl font-semibold">Change password</h2>
      <form className="auth-form" onSubmit={submitPassword}>
        <label>Current password<input name="current_password" type="password" autoComplete="current-password" maxLength={128} required /></label>
        <label>New password<input name="new_password" type="password" autoComplete="new-password" minLength={15} maxLength={128} required /></label>
        <button disabled={pending}>Save password and sign out</button>
      </form>
    </>}
  </section>;
}
