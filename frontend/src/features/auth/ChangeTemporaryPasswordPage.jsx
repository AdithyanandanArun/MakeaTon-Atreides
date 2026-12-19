import { useState } from 'react';
import { useNavigate } from 'react-router-dom';

import { apiRequest } from '../../api/client.js';
import { announceSessionChange } from '../../api/session.js';

// The only screen a temporary-password session may use; saving ends every session.
export function ChangeTemporaryPasswordPage() {
  const navigate = useNavigate();
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);

  async function submit(event) {
    event.preventDefault();
    setError('');
    setPending(true);
    try {
      await apiRequest('/api/v1/auth/password', {
        method: 'PUT', body: Object.fromEntries(new FormData(event.currentTarget)),
      });
      announceSessionChange();
      navigate('/sign-in', { replace: true });
    } catch (failure) {
      if (failure.status === 401) navigate('/sign-in', { replace: true });
      else setError(failure.message);
    } finally {
      setPending(false);
    }
  }

  return <section className="login">
    <h1 className="mb-2 text-3xl font-bold">Choose a new password</h1>
    <p className="subtitle">Your temporary password must be replaced before you can continue. You will sign in again afterwards.</p>
    <form className="auth-form" onSubmit={submit}>
      <label>Temporary password<input name="current_password" type="password" autoFocus autoComplete="current-password" maxLength={128} required /></label>
      <label>New password<input name="new_password" type="password" autoComplete="new-password" minLength={15} maxLength={128} required aria-describedby="new-password-help" /></label>
      <small id="new-password-help">Use at least 15 characters.</small>
      {error && <p role="alert">{error}</p>}
      <button disabled={pending}>{pending ? 'Saving…' : 'Save password'}</button>
    </form>
  </section>;
}
