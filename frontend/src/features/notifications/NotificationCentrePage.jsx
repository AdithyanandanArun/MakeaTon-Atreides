/* In-app notification centre for lifecycle events, reminders and optional external channel status. */
import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext.jsx';
import {
  emitNotificationEvent,
  listMyNotifications,
  listNotificationAdapters,
  markAllNotificationsRead,
  markNotificationRead,
} from './notificationsApi.js';

const STAFF_ROLES = new Set(['instructor', 'manager', 'technical_staff', 'admin']);

const EVENT_TYPES = [
  { value: 'registration', label: 'Registration' },
  { value: 'document_review', label: 'Document Review' },
  { value: 'resource_assignment', label: 'Resource Assignment' },
  { value: 'lesson_booking', label: 'Lesson Booking' },
  { value: 'lesson_cancellation', label: 'Cancellation' },
  { value: 'instructor_reassignment', label: 'Reassignment' },
  { value: 'test_appointment', label: 'Test Appointment' },
  { value: 'payment_reminder', label: 'Payment Reminder' },
];

export function NotificationCentrePage() {
  const { token, user } = useAuth();
  const isStaff = Boolean(user && STAFF_ROLES.has(user.role));

  const [notifications, setNotifications] = useState([]);
  const [adapters, setAdapters] = useState([]);
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [eventFilter, setEventFilter] = useState('');
  const [loading, setLoading] = useState(false);
  const [statusMsg, setStatusMsg] = useState('');
  const [errorMsg, setErrorMsg] = useState('');

  const [emitForm, setEmitForm] = useState({
    recipient_user_id: '',
    event_type: 'payment_reminder',
    title: '',
    body: '',
    dedupe_key: '',
    channels: [],
  });

  const loadData = useCallback(async () => {
    if (!token || !user) return;
    setLoading(true);
    setErrorMsg('');
    try {
      const page = await listMyNotifications(token, {
        unread_only: unreadOnly ? 'true' : undefined,
        event_type: eventFilter,
        page_size: 50,
      });
      setNotifications(page.items);
      if (isStaff) {
        const adapterList = await listNotificationAdapters(token);
        setAdapters(adapterList);
      }
    } catch (err) {
      setErrorMsg(err.message || 'Could not load notifications.');
    } finally {
      setLoading(false);
    }
  }, [token, user, unreadOnly, eventFilter, isStaff]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  async function handleMarkRead(id) {
    setErrorMsg('');
    try {
      await markNotificationRead(token, id);
      await loadData();
    } catch (err) {
      setErrorMsg(err.message || 'Could not update notification.');
    }
  }

  async function handleMarkAllRead() {
    setErrorMsg('');
    try {
      const res = await markAllNotificationsRead(token);
      setStatusMsg(`Marked ${res.marked_read} notification(s) as read.`);
      await loadData();
    } catch (err) {
      setErrorMsg(err.message || 'Could not mark notifications as read.');
    }
  }

  function toggleChannel(channel) {
    setEmitForm((prev) => ({
      ...prev,
      channels: prev.channels.includes(channel)
        ? prev.channels.filter((c) => c !== channel)
        : [...prev.channels, channel],
    }));
  }

  async function handleEmit(event) {
    event.preventDefault();
    setErrorMsg('');
    setStatusMsg('');
    try {
      const res = await emitNotificationEvent(token, {
        recipient_user_id: emitForm.recipient_user_id,
        event_type: emitForm.event_type,
        title: emitForm.title,
        body: emitForm.body,
        dedupe_key: emitForm.dedupe_key || null,
        channels: emitForm.channels,
      });
      setStatusMsg(
        res.deduplicated
          ? 'Duplicate reminder skipped (dedupe_key already delivered).'
          : 'Notification sent.',
      );
      setEmitForm((prev) => ({ ...prev, title: '', body: '', dedupe_key: '' }));
      await loadData();
    } catch (err) {
      setErrorMsg(err.message || 'Could not emit notification.');
    }
  }

  if (!token || !user) {
    return (
      <section className="rounded-xl border border-amber-200 bg-amber-50 p-6">
        <h1 className="text-2xl font-bold text-slate-900">Notification Centre</h1>
        <p className="mt-2 text-slate-700">
          Set an authenticated session token in the header to view your notifications and reminders.
        </p>
      </section>
    );
  }

  return (
    <section className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-sm font-semibold uppercase tracking-widest text-blue-700">Alerts &amp; Reminders</p>
          <h1 className="mt-1 text-3xl font-bold text-slate-900">Notification Centre</h1>
          <p className="mt-2 text-slate-600">
            Updates for registration, document reviews, assignments, bookings, cancellations, reassignments, tests and payments.
          </p>
        </div>

        <button
          type="button"
          onClick={handleMarkAllRead}
          className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium hover:bg-slate-50"
        >
          Mark All Read
        </button>
      </div>

      {statusMsg && <p role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-emerald-900">{statusMsg}</p>}
      {errorMsg && <p role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-rose-900">{errorMsg}</p>}

      <div className="flex flex-wrap items-center gap-3">
        <select
          aria-label="Filter by event type"
          className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
          value={eventFilter}
          onChange={(e) => setEventFilter(e.target.value)}
        >
          <option value="">All event types</option>
          {EVENT_TYPES.map((ev) => (
            <option key={ev.value} value={ev.value}>{ev.label}</option>
          ))}
        </select>

        <label className="flex items-center gap-2 text-sm text-slate-700">
          <input
            type="checkbox"
            checked={unreadOnly}
            onChange={(e) => setUnreadOnly(e.target.checked)}
          />
          Unread only
        </label>
      </div>

      {loading ? (
        <p className="text-slate-500">Loading notifications…</p>
      ) : notifications.length === 0 ? (
        <div className="rounded-xl border border-slate-200 bg-white p-6 text-slate-600">
          No notifications match these filters.
        </div>
      ) : (
        <div className="space-y-3">
          {notifications.map((n) => (
            <article
              key={n.id}
              className={`rounded-xl border p-5 ${
                n.is_read ? 'border-slate-200 bg-white' : 'border-blue-200 bg-blue-50/40'
              }`}
            >
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded bg-slate-100 px-2 py-0.5 text-xs font-semibold uppercase text-slate-700">
                      {n.event_type.replaceAll('_', ' ')}
                    </span>
                    {!n.is_read && (
                      <span className="rounded bg-blue-700 px-2 py-0.5 text-xs font-semibold text-white">
                        Unread
                      </span>
                    )}
                    <span className="text-xs text-slate-500">
                      {new Date(n.created_at).toLocaleString()}
                    </span>
                  </div>
                  <h2 className="mt-2 text-lg font-semibold text-slate-900">{n.title}</h2>
                  <p className="mt-1 text-sm text-slate-700">{n.body}</p>

                  {n.deliveries && n.deliveries.length > 0 && (
                    <div className="mt-2 flex flex-wrap gap-1.5">
                      {n.deliveries.map((d) => (
                        <span key={d.channel} className="rounded bg-slate-100 px-2 py-0.5 text-xs text-slate-600">
                          {d.channel}: {d.status}
                        </span>
                      ))}
                    </div>
                  )}
                </div>

                <div className="flex items-center gap-2">
                  {typeof n.payload?.action_url === 'string' && n.payload.action_url.startsWith('/') && (
                    <Link
                      to={n.payload.action_url}
                      className="rounded-lg border border-blue-200 bg-white px-3 py-1 text-xs font-medium text-blue-700 hover:bg-blue-50"
                    >
                      Open
                    </Link>
                  )}
                  {!n.is_read && (
                    <button
                      type="button"
                      onClick={() => handleMarkRead(n.id)}
                      className="rounded-lg border border-slate-300 bg-white px-3 py-1 text-xs font-medium hover:bg-slate-50"
                    >
                      Mark Read
                    </button>
                  )}
                </div>
              </div>
            </article>
          ))}
        </div>
      )}

      {isStaff && (
        <div className="grid gap-6 lg:grid-cols-3">
          <form onSubmit={handleEmit} className="space-y-4 rounded-xl border border-slate-200 bg-white p-6 lg:col-span-2">
            <h2 className="text-xl font-semibold">Send Notification / Reminder (Staff)</h2>
            <div className="grid gap-3 sm:grid-cols-2">
              <input
                required
                className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
                placeholder="Recipient User ID (e.g. stu-1)"
                value={emitForm.recipient_user_id}
                onChange={(e) => setEmitForm({ ...emitForm, recipient_user_id: e.target.value })}
              />
              <select
                className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
                value={emitForm.event_type}
                onChange={(e) => setEmitForm({ ...emitForm, event_type: e.target.value })}
              >
                {EVENT_TYPES.map((ev) => (
                  <option key={ev.value} value={ev.value}>{ev.label}</option>
                ))}
              </select>
            </div>
            <input
              required
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              placeholder="Title"
              value={emitForm.title}
              onChange={(e) => setEmitForm({ ...emitForm, title: e.target.value })}
            />
            <textarea
              required
              rows={2}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              placeholder="Message body…"
              value={emitForm.body}
              onChange={(e) => setEmitForm({ ...emitForm, body: e.target.value })}
            />
            <input
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              placeholder="Dedupe Key (optional, prevents duplicate reminders)"
              value={emitForm.dedupe_key}
              onChange={(e) => setEmitForm({ ...emitForm, dedupe_key: e.target.value })}
            />
            <div className="flex flex-wrap items-center gap-4 text-sm text-slate-700">
              <span>Optional external channels:</span>
              {['email', 'sms', 'whatsapp'].map((ch) => (
                <label key={ch} className="flex items-center gap-1.5">
                  <input
                    type="checkbox"
                    checked={emitForm.channels.includes(ch)}
                    onChange={() => toggleChannel(ch)}
                  />
                  {ch.toUpperCase()}
                </label>
              ))}
            </div>
            <button
              type="submit"
              className="rounded-lg bg-blue-700 px-4 py-2 text-sm font-medium text-white hover:bg-blue-800"
            >
              Send Notification
            </button>
          </form>

          <div className="rounded-xl border border-slate-200 bg-white p-6">
            <h2 className="text-lg font-semibold">Optional External Adapters</h2>
            <p className="mt-1 text-xs text-slate-500">
              Email, SMS and WhatsApp stay optional behind replaceable adapters.
            </p>
            <ul className="mt-4 space-y-2 text-sm">
              {adapters.map((a) => (
                <li key={a.channel} className="flex items-center justify-between rounded-lg bg-slate-50 px-3 py-2">
                  <span className="font-medium uppercase">{a.channel}</span>
                  <span
                    className={`rounded px-2 py-0.5 text-xs font-semibold ${
                      a.enabled ? 'bg-emerald-100 text-emerald-800' : 'bg-slate-200 text-slate-700'
                    }`}
                  >
                    {a.enabled ? a.provider : 'Optional (disabled)'}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </section>
  );
}
