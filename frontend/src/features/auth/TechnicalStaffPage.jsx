import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext.jsx';

export function TechnicalStaffPage({ request }) {
  const { user } = useAuth();
  const [result, setResult] = useState(null);
  const [page, setPage] = useState(1);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const load = useCallback(async () => {
    try {
      setResult(await request('/auth/technical-staff?page=' + page));
    } catch (failure) {
      setError(failure.message);
    }
  }, [page, request]);
  useEffect(() => { load(); }, [load]);

  async function submit(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const body = Object.fromEntries(new FormData(form));
    setPending(true);
    setError('');
    try {
      await request('/auth/technical-staff', { method: 'POST', body });
      form.reset();
      await load();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setPending(false);
    }
  }

  async function setAvailability(account) {
    setPending(true);
    setError('');
    try {
      await request('/auth/technical-staff/' + account.id, {
        method: 'PATCH', body: { active: !account.active },
      });
      await load();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setPending(false);
    }
  }

  return <section className="space-y-5">
    <h2 className="text-xl font-semibold">Technical staff</h2>
    {error && <p role="alert">{error}</p>}
    {user.role === 'admin' ? <Link className="inline-flex min-h-11 items-center text-blue-700 underline" to="/accounts">Add an employee</Link>
    : <form className="auth-form form-columns" onSubmit={submit}>
      <label>Name<input name="display_name" required maxLength={120} /></label>
      <label>Email<input name="email" required type="email" /></label>
      <label>Initial password<input name="password" required type="password" autoComplete="new-password" minLength={15} maxLength={128} /></label>
      <button disabled={pending}>Add technical staff</button>
    </form>}
    {result?.items.length === 0 && <p className="empty-state">No office staff accounts yet.</p>}
    {result?.items.map(account => <div key={account.id} className="panel flex flex-wrap items-center justify-between gap-3 p-4">
      <div>
        <strong>{account.display_name}</strong>
        <span className="state" data-state={account.active ? 'verified' : 'rejected'}>{account.active ? 'Active' : 'Inactive'}</span>
        <p>{account.email}</p>
      </div>
      <button type="button" className="rounded-lg border border-slate-300 px-4 py-2" disabled={pending}
        onClick={() => setAvailability(account)}>{account.active ? 'Deactivate account' : 'Activate account'}</button>
    </div>)}
    {result?.total > result?.page_size && <div className="pagination">
      <button disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</button>
      <span>Page {page}</span>
      <button disabled={page * result.page_size >= result.total} onClick={() => setPage(page + 1)}>Next</button>
    </div>}
  </section>;
}
