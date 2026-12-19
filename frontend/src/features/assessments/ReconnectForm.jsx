import { useEffect, useRef, useState } from 'react';
import { apiRequest } from '../../api/client.js';

// Only an explicit offline save may cross the network. Editing or switching
// lessons invalidates it. Never automatically retry an ambiguous write.
export function ReconnectForm({ owner, scope, onSubmit, children, ...props }) {
  const form = useRef(null);
  const [queued, setQueued] = useState(null);
  const [message, setMessage] = useState('');
  function cancel() {
    setQueued(null);
    setMessage('');
  }
  useEffect(() => {
    if (!queued) return;
    if (queued.scope !== scope || queued.owner !== owner) {
      setQueued(null);
      return;
    }
    const controller = new AbortController();
    let checking = false;
    async function resume() {
      if (checking || !navigator.onLine) return;
      checking = true;
      try {
        const account = await apiRequest('/api/v1/auth/me', { signal: controller.signal });
        if (controller.signal.aborted) return;
        if (String(account.operations_id) !== String(owner) || account.must_change_password) {
          setQueued(null);
          setMessage('Your account changed. Sign in again before saving.');
          return;
        }
        setQueued(null);
        form.current?.requestSubmit();
      } catch {
        if (!controller.signal.aborted) {
          setQueued(null);
          setMessage('Could not verify your session. Check your connection and save again.');
        }
      }
    }
    window.addEventListener('online', resume);
    resume();
    return () => {
      controller.abort();
      window.removeEventListener('online', resume);
    };
  }, [queued, owner, scope]);

  return <form {...props} ref={form} onClickCapture={e => { if (e.target.closest("button[type=button]")) cancel(); }} onChangeCapture={cancel} onSubmit={event => {
    cancel();
    if (navigator.onLine) return onSubmit(event);
    event.preventDefault();
    if (owner && scope) setQueued({ owner, scope });
    else setMessage('Choose a lesson before saving.');
  }}>
    {children}
    {queued && <p role="status">Queued for reconnect. Keep this form open. Editing cancels the queued save.
      <button type="button" onClick={cancel}>Cancel queued save</button>
    </p>}
    {message && <p role="alert">{message}</p>}
  </form>;
}
