import { useEffect, useState } from 'react';
import { useLocation } from 'react-router-dom';

import { apiRequest } from '../../api/client.js';
import { EmployeeCredential, EmployeeForm, employeeRoles } from './EmployeeForm.jsx';

const accountsPath = '/api/v1/auth/accounts';
const roles = ['student', 'parent', 'instructor', 'manager', 'technical_staff', 'administrator'];

function RoleOptions({ choices = roles }) {
  return choices.map(role => <option key={role} value={role}>{role === 'administrator' ? 'Owner' : role.replaceAll('_', ' ')}</option>);
}

export function AccountAdministrationPage() {
  const { state } = useLocation();
  const [result, setResult] = useState(null);
  const [page, setPage] = useState(1);
  const [revision, setRevision] = useState(0);
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  const [credential, setCredential] = useState(null);

  async function issueCredential(path, body) {
    setPending(true);
    setError('');
    try {
      setCredential(await apiRequest(path, { method: 'POST', body }));
      setPage(1);
      setRevision(value => value + 1);
      return true;
    } catch (failure) {
      setError(failure.status === 409
        ? 'Check whether the account already exists or is inactive. Existing employee accounts can receive a new temporary password.'
        : failure.status === 422 ? 'Check the details. Instructors need a vehicle category, working days and valid hours.' : failure.message);
      return false;
    } finally {
      setPending(false);
    }
  }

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
    <h1>Manage accounts</h1>
    <p className="subtitle">Create accounts, assign roles and manage access.</p>
    {error && <p role="alert" className="mb-4">{error}</p>}
    {!result && !error && <p role="status">Loading accounts…</p>}
    {result && <>
      {credential ? <EmployeeCredential key={credential.expires_at} credential={credential} onDismiss={() => setCredential(null)} />
        : <EmployeeForm pending={pending} initialRole={state?.employeeRole}
          onCreate={body => issueCredential('/api/v1/auth/employees', body)} />}
      <details className="panel my-5 p-4">
        <summary className="cursor-pointer font-semibold">Create a learner, parent, or additional Owner account</summary>
        <form className="auth-form form-columns mt-3" onSubmit={event => submit(event)}>
          <label>Full name<input name="display_name" maxLength={120} required /></label>
          <label>Email<input name="email" type="email" required /></label>
          <label>Initial password<input name="password" type="password" autoComplete="new-password" minLength={15} maxLength={128} required /></label>
          <label>Role<select name="role" defaultValue="student"><RoleOptions choices={['student', 'parent', 'administrator']} /></select></label>
          <label>Converted student ID (optional)<input type="number" min="1" name="student_id" /></label>
          <button disabled={pending}>Create account</button>
        </form>
      </details>
      <h2 className="mb-4 text-xl font-semibold">Existing accounts</h2>
      <ul className="grid gap-4 lg:grid-cols-2">
        {result.items.map(account => <li className="rounded-lg border border-slate-200 bg-white p-4" key={account.id}>
          <p className="font-semibold">{account.display_name}</p>
          <p>{account.email} · Operations ID #{account.operations_id}</p>
          {account.employee_phone && <p>{account.employee_phone}</p>}
          {account.must_change_password && <p className="text-sm text-slate-600">Password change pending</p>}
          <form className="auth-form mt-3 max-w-md" key={`${account.role}-${account.active}`} onSubmit={event => submit(event, account.id)}>
            <label>Role<select name="role" defaultValue={account.role}><RoleOptions /></select></label>
            <label>Status<select name="active" defaultValue={String(account.active)}>
              <option value="true">Active</option><option value="false">Inactive</option>
            </select></label>
            <button disabled={pending}>Save changes</button>
          </form>
          {account.active && employeeRoles.some(([role]) => role === account.role) &&
            <button className="mt-2 text-sm text-blue-700 underline" type="button" disabled={pending || Boolean(credential)}
              onClick={() => {
                if (window.confirm('Reset this employee’s password and sign them out?')) {
                  issueCredential(`/api/v1/auth/employees/${account.id}/temporary-password`);
                  window.scrollTo({ top: 0, behavior: 'smooth' });
                }
              }}>Reset to a temporary password</button>}
          {account.role === 'instructor' && account.active &&
            <form className="auth-form mt-3 max-w-md" onSubmit={event => linkInstructor(event, account.id)}>
              <label>Operations instructor ID<input name="instructor_id" type="number" min="1" required /></label>
              <button disabled={pending}>Link instructor</button>
            </form>}
        </li>)}
      </ul>
      <div className="pagination">
        <button className="underline disabled:opacity-40" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</button>
        <span>Page {page}</span>
        <button className="underline disabled:opacity-40" disabled={result.page * result.page_size >= result.total} onClick={() => setPage(page + 1)}>Next</button>
      </div>
    </>}
  </section>;
}
