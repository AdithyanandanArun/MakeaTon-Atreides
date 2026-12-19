import { useEffect, useState } from 'react';
import { apiRequest } from '../../api/client.js';

export function AuditLogPage() {
  const [query, setQuery] = useState({ page: 1 });
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    apiRequest(`/api/v1/audit?${new URLSearchParams(query)}`, { signal: controller.signal })
      .then(setResult)
      .catch(failure => { if (!controller.signal.aborted) setError(failure.message); });
    return () => controller.abort();
  }, [query]);

  function filter(event) {
    event.preventDefault();
    setError('');
    const values = Array.from(new FormData(event.currentTarget)).filter(([, value]) => value.trim());
    setQuery({ ...Object.fromEntries(values), page: 1 });
  }

  return <section>
    <h1>Audit history</h1>
    <p className="subtitle">Filter recorded activity by action, target or account.</p>
    <form className="auth-form form-columns" onSubmit={filter}>
      <label>Action<input name="action" maxLength={64} /></label>
      <label>Target type<input name="target_type" maxLength={32} /></label>
      <label>Target ID<input name="target_id" maxLength={64} /></label>
      <label>Actor account ID<input name="actor_id" maxLength={36} /></label>
      <button>Apply filters</button>
    </form>
    {error && <p role="alert">{error}</p>}
    {result && <div className="panel overflow-auto p-4">
      {result.total === 0 ? <p className="empty-state">No matching events.</p> : <table className="audit-events w-full text-left">
        <thead><tr><th>Time</th><th>Action</th><th>Target</th><th>Actor</th></tr></thead>
        <tbody>{result.items.map(event => <tr key={event.id} className="border-t border-slate-200">
          <td className="py-2 pr-3">{new Date(event.occurred_at).toLocaleString()}</td>
          <td className="pr-3">{event.action}</td>
          <td className="pr-3">{event.target_type} {event.target_id}</td>
          <td>{event.actor_id || 'System'}</td>
        </tr>)}</tbody>
      </table>}
      <div className="pagination">
        <button disabled={query.page <= 1} onClick={() => setQuery({ ...query, page: query.page - 1 })}>Previous</button>
        <span>Page {result.page}</span>
        <button disabled={result.page * result.page_size >= result.total} onClick={() => setQuery({ ...query, page: query.page + 1 })}>Next</button>
      </div>
    </div>}
  </section>;
}
