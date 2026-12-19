/* Operations timetable view for instructors linking directly to assessments, resource assignment and readiness approval. */
import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext.jsx';
import { getMyInstructorDashboard } from '../dashboard/dashboardApi.js';

const ALLOWED_ROLES = new Set(['instructor', 'manager', 'admin']);

export function InstructorTimetablePage() {
  const { user } = useAuth();
  const isAllowed = Boolean(user && ALLOWED_ROLES.has(user.role));
  const [timeZone, setTimeZone] = useState('Asia/Kolkata');
  const [slots, setSlots] = useState([]);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');

  useEffect(() => {
    if (!isAllowed) return;
    setLoading(true);
    getMyInstructorDashboard()
      .then((data) => {
        setTimeZone(data.school_timezone);
        setSlots(data.upcoming_timetable || []);
      })
      .catch((err) => setErrorMsg(err.message || 'Could not load instructor timetable.'))
      .finally(() => setLoading(false));
  }, [isAllowed]);

  if (!isAllowed) {
    return (
      <section className="rounded-xl border border-amber-200 bg-amber-50 p-6">
        <h1 className="text-2xl font-bold text-slate-900">Instructor Timetable</h1>
        <p className="mt-2 text-slate-700">
          Sign in as an instructor, manager, or admin to view scheduled sessions and workflow shortcuts.
        </p>
      </section>
    );
  }

  return (
    <section className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-sm font-semibold uppercase tracking-widest text-blue-700">Operations Timetable</p>
          <h1 className="mt-1 text-3xl font-bold text-slate-900">Scheduled Lessons &amp; Quick Actions</h1>
          <p className="mt-2 text-slate-600">
            Jump directly from each lesson slot to practical skill assessments, learning resource assignments, or driving-test readiness approval.
          </p>
        </div>
        <Link
          to="/dashboard/instructor"
          className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium hover:bg-slate-50"
        >
          Back to Instructor Dashboard
        </Link>
      </div>

      {errorMsg && <p role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-rose-900">{errorMsg}</p>}

      {loading ? (
        <p className="text-slate-500">Loading timetable…</p>
      ) : slots.length === 0 ? (
        <div className="rounded-xl border border-slate-200 bg-white p-6 text-slate-600">
          No upcoming lessons are currently scheduled in your timetable.
        </div>
      ) : (
        <div className="space-y-4">
          {slots.map((slot) => (
            <article key={slot.booking_id} className="rounded-xl border border-slate-200 bg-white p-5">
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="space-y-1">
                  <p className="text-lg font-semibold text-slate-900">
                    {new Date(slot.scheduled_at).toLocaleString('en-IN', { timeZone: timeZone, timeZoneName: 'short' })} — {slot.student_name || slot.student_id}
                  </p>
                  <p className="text-sm text-slate-600">
                    Vehicle: <strong>{slot.vehicle_category.replaceAll('_', ' ')}</strong> · Route:{' '}
                    <strong>{slot.route_name || 'Standard'}</strong>
                  </p>
                  <p className="text-sm text-slate-600">
                    Pickup: {slot.pickup_point || 'School'} → Drop-off: {slot.dropoff_point || 'School'}
                  </p>
                </div>

                <div className="flex flex-wrap gap-2 text-xs font-medium">
                  <Link
                    to={`/dashboard/instructor?student_id=${encodeURIComponent(slot.student_id)}`}
                    className="rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-indigo-800 hover:bg-indigo-100"
                  >
                    Handover Notes
                  </Link>
                  <Link
                    to={slot.action_links.assessment_url}
                    className="rounded-lg bg-blue-700 px-3 py-1.5 text-white hover:bg-blue-800"
                  >
                    Assess Lesson
                  </Link>
                  <Link
                    to={slot.action_links.assign_resource_url}
                    className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-slate-700 hover:bg-slate-50"
                  >
                    Assign Resource
                  </Link>
                  <Link
                    to={slot.action_links.readiness_url}
                    className="rounded-lg border border-emerald-300 bg-emerald-50 px-3 py-1.5 text-emerald-800 hover:bg-emerald-100"
                  >
                    Readiness Approval
                  </Link>
                </div>
              </div>
            </article>
          ))}
        </div>
      )}
    </section>
  );
}
