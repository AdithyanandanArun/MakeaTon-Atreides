import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';

import { apiRequest } from '../../api/client.js';

const ownerSetupPath = '/api/v1/auth/owner-setup';

export function useOwnerSetup() {
  const [status, setStatus] = useState(null);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    apiRequest(ownerSetupPath, { signal: controller.signal })
      .then(setStatus)
      .catch(failure => {
        if (!controller.signal.aborted) setError(failure.message);
      });
    return () => controller.abort();
  }, [attempt]);

  function retry() {
    setError('');
    setAttempt(count => count + 1);
  }

  return { status, error, retry };
}

export function OwnerRegistrationPage() {
  const { status, error: loadError, retry } = useOwnerSetup();
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  const navigate = useNavigate();

  async function submit(event) {
    event.preventDefault();
    setPending(true);
    setError('');
    const body = Object.fromEntries(new FormData(event.currentTarget));
    try {
      const account = await apiRequest(ownerSetupPath, { method: 'POST', body });
      navigate('/sign-in', { replace: true, state: { email: account.email, ownerCreated: true } });
    } catch (failure) {
      setError({
        403: 'Check the setup code provided for this school.',
        409: 'This email may already be in use. If the Owner has already registered, sign in with that account.',
      }[failure.status] || failure.message);
    } finally {
      setPending(false);
    }
  }

  return <section className="max-w-lg">
    <h1 className="text-3xl font-bold">Create the Owner account</h1>
    {loadError ? <div className="my-4">
      <p role="alert">Couldn’t check setup availability. Please try again.</p>
      <button type="button" className="mt-2 text-blue-700 underline" onClick={retry}>Try again</button>
    </div> : !status ? <p role="status" className="subtitle">Checking setup availability…</p>
      : status.owner_exists ? <p className="subtitle">This school already has an Owner account. Sign in to manage it.</p>
      : !status.setup_enabled ? <p className="subtitle">Ask the person who deployed FirstGear to enable the Owner setup code for your school.</p>
      : <>
        <p className="subtitle">Enter the setup code provided for your school, then choose your sign-in password.</p>
        <form className="auth-form mb-5" onSubmit={submit}>
          <label>Full name<input name="display_name" autoComplete="name" maxLength={120} required /></label>
          <label>Email<input name="email" autoComplete="username" type="email" maxLength={254} required /></label>
          <label>Password<input name="password" autoComplete="new-password" type="password" minLength={15} maxLength={128} required /></label>
          <small>Use at least 15 characters.</small>
          <label>School setup code<input name="setup_code" autoComplete="off" type="password" maxLength={128} required /></label>
          {error && <p role="alert">{error}</p>}
          <button disabled={pending}>{pending ? 'Creating Owner…' : 'Create Owner account'}</button>
        </form>
      </>}
    <Link className="inline-flex min-h-11 items-center text-blue-700 underline" to="/sign-in">Back to sign-in</Link>
  </section>;
}
