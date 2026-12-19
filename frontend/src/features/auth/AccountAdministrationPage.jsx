import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';

import { apiRequest } from '../../api/client.js';

const accountsPath = '/api/v1/auth/accounts';
const roles = ['student', 'instructor', 'manager', 'technical_staff', 'administrator'];

function RoleOptions() {
  return roles.map(role => <option key={role} value={role}>{role.replaceAll('_', ' ')}</option>);
}

export function AccountAdministrationPage() {
  const [result, setResult] = useState(null);
  const [page, setPage] = useState(1);
  const [revision, setRevision] = useState(0);
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    apiRequest(`${accountsPath}?page=${page}`, { signal: controller.signal })
      .then(setResult)
      .catch(failure => {
        if (!controller.signal.aborted) setError(failure.message);
      });
    return () => controller.abort();
  }, [page, revision]);

  async function submit(event, id) {
    event.preventDefault();
    const form = event.currentTarget;
    const body = Object.fromEntries(new FormData(form));
    if (!body.student_id) delete body.student_id;
    if (id) body.active = body.active === 'true';
    setPending(true);
    setError('');
    try {
      await apiRequest(id ? `${accountsPath}/${id}` : accountsPath, {
        method: id ? 'PUT' : 'POST', body,
      });
      if (!id) {
        form.reset();
        setPage(1);
      }
      setRevision(value => value + 1);
    } catch (failure) {
      setError(failure.message);
    } finally {
      setPending(false);
    }
  }

  async function linkInstructor(event, accountId) {
    event.preventDefault();
    const form = event.currentTarget;
    const instructorId = Number(new FormData(form).get('instructor_id'));
    setPending(true);
    setError('');
    try {
      await apiRequest(`/api/v1/audit/instructor-links/${accountId}`, {
        method: 'PUT', body: { instructor_id: instructorId },
      });
      form.reset();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setPending(false);
    }
  }

  return <section>
    <Link className="underline" to="/account">Your account</Link>
    <h1 className="my-5 text-3xl font-bold">Manage accounts</h1>
    {error && <p role="alert" className="mb-4">{error}</p>}
    {!result && !error && <p role="status">Loading accounts…</p>}
    {result && <>
      <form className="auth-form mb-8 max-w-md" onSubmit={event => submit(event)}>
        <h2 className="text-xl font-semibold">Create account</h2>
        <label>Full name<input name="display_name" maxLength={120} required /></label>
        <label>Email<input name="email" type="email" required /></label>
        <label>Initial password<input name="password" type="password" autoComplete="new-password" minLength={15} maxLength={128} required /></label>
        <label>Role<select name="role" defaultValue="instructor"><RoleOptions /></select></label>
        <label>Converted student ID (optional)<input type="number" min="1" name="student_id" /></label>
        <button disabled={pending}>Create account</button>
      </form>
      <h2 className="mb-4 text-xl font-semibold">Existing accounts</h2>
      <ul className="grid gap-4">
        {result.items.map(account => <li className="rounded-lg border border-slate-200 bg-white p-4" key={account.id}>
          <p className="font-semibold">{account.display_name}</p>
          <p>{account.email} · Operations ID #{account.operations_id}</p>
          <form className="auth-form mt-3 max-w-md" key={`${account.role}-${account.active}`} onSubmit={event => submit(event, account.id)}>
            <label>Role<select name="role" defaultValue={account.role}><RoleOptions /></select></label>
            <label>Status<select name="active" defaultValue={String(account.active)}>
              <option value="true">Active</option><option value="false">Inactive</option>
            </select></label>
            <button disabled={pending}>Save changes</button>
          </form>
          {account.role === 'instructor' && account.active &&
            <form className="auth-form mt-3 max-w-md" onSubmit={event => linkInstructor(event, account.id)}>
              <label>Operations instructor ID<input name="instructor_id" type="number" min="1" required /></label>
              <button disabled={pending}>Link instructor</button>
            </form>}
        </li>)}
      </ul>
      <div className="mt-5 flex gap-4">
        <button className="underline disabled:opacity-40" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</button>
        <span>Page {page}</span>
        <button className="underline disabled:opacity-40" disabled={result.page * result.page_size >= result.total} onClick={() => setPage(page + 1)}>Next</button>
      </div>
    </>}
  </section>;
}
