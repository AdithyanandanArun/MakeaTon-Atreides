/* Instructor learning dashboard: assigned students, cross-instructor handover feedback, weaknesses and timetable links. */
import { useCallback, useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext.jsx';
import {
  getInstructorDashboardById,
  getInstructorStudentHandover,
  getMyInstructorDashboard,
} from './dashboardApi.js';
import { JourneyProgress } from './JourneyProgress.jsx';

const ALLOWED_ROLES = new Set(['instructor', 'manager', 'admin']);

export function InstructorDashboardPage() {
  const { token, user } = useAuth();
  const [searchParams] = useSearchParams();
  const isAllowed = Boolean(user && ALLOWED_ROLES.has(user.role));
  const isManager = Boolean(user && (user.role === 'manager' || user.role === 'admin'));

  const [instructorIdInput, setInstructorIdInput] = useState(searchParams.get('instructor_id') || '');
  const [activeInstructorId, setActiveInstructorId] = useState(searchParams.get('instructor_id') || '');
  const [dashboard, setDashboard] = useState(null);
  const [selectedStudentId, setSelectedStudentId] = useState(searchParams.get('student_id') || '');
  const [handover, setHandover] = useState(null);
  const [loading, setLoading] = useState(false);
  const [handoverLoading, setHandoverLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');

  const loadDashboard = useCallback(async () => {
    if (!token || !isAllowed) return;
    setLoading(true);
    setErrorMsg('');
    try {
      const data =
        isManager && activeInstructorId
          ? await getInstructorDashboardById(token, activeInstructorId)
          : await getMyInstructorDashboard(token);
      setDashboard(data);
      if (!selectedStudentId && data.assigned_students.length > 0) {
        setSelectedStudentId(data.assigned_students[0].student_id);
      }
    } catch (err) {
      setErrorMsg(err.message || 'Could not load instructor learning dashboard.');
    } finally {
      setLoading(false);
    }
  }, [token, isAllowed, isManager, activeInstructorId, selectedStudentId]);

  useEffect(() => {
    loadDashboard();
  }, [loadDashboard]);

  useEffect(() => {
    if (!token || !isAllowed || !selectedStudentId) {
      setHandover(null);
      return;
    }
    let active = true;
    setHandoverLoading(true);
    getInstructorStudentHandover(token, selectedStudentId)
      .then((data) => {
        if (active) setHandover(data);
      })
      .catch((err) => {
        if (active) setErrorMsg(err.message || 'Could not load student handover record.');
      })
      .finally(() => {
        if (active) setHandoverLoading(false);
      });
    return () => {
      active = false;
    };
  }, [token, isAllowed, selectedStudentId]);

  if (!token || !isAllowed) {
    return (
      <section className="rounded-xl border border-amber-200 bg-amber-50 p-6">
        <h1 className="text-2xl font-bold text-slate-900">Instructor Learning Dashboard</h1>
        <p className="mt-2 text-slate-700">
          Sign in with an <strong>instructor</strong>, <strong>manager</strong>, or <strong>admin</strong> session token to view assigned students, cross-instructor handover notes, and timetable links.
        </p>
      </section>
    );
  }

  return (
    <section className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-sm font-semibold uppercase tracking-widest text-blue-700">Instructor Workspace</p>
          <h1 className="mt-1 text-3xl font-bold text-slate-900">Instructor Learning &amp; Handover Dashboard</h1>
          <p className="mt-2 text-slate-600">
            Review assigned students, feedback from previous instructors, recurring weaknesses, and jump directly to assessments, resource assignments, or readiness approvals.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Link
            to="/instructor/timetable"
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            Open Timetable
          </Link>

          {isManager && (
            <form
              className="flex items-center gap-2"
              onSubmit={(e) => {
                e.preventDefault();
                setActiveInstructorId(instructorIdInput.trim());
              }}
            >
              <input
                aria-label="Inspect instructor ID"
                className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                placeholder="Instructor ID (e.g. inst-b)"
                value={instructorIdInput}
                onChange={(e) => setInstructorIdInput(e.target.value)}
              />
              <button
                type="submit"
                className="rounded-lg bg-slate-900 px-3 py-2 text-sm font-medium text-white hover:bg-slate-800"
              >
                Switch Instructor
              </button>
            </form>
          )}
        </div>
      </div>

      {errorMsg && <p role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-rose-900">{errorMsg}</p>}

      {loading ? (
        <p className="text-slate-500">Loading instructor dashboard…</p>
      ) : dashboard ? (
        <>
          <div className="rounded-xl border border-slate-200 bg-white p-6">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-xl font-semibold">
                Upcoming Operations Timetable ({dashboard.upcoming_timetable.length})
              </h2>
              <span className="text-xs text-slate-500">
                Instructor: {dashboard.instructor_name || dashboard.instructor_id}
              </span>
            </div>

            {dashboard.upcoming_timetable.length === 0 ? (
              <p className="mt-3 text-sm text-slate-500">No upcoming scheduled slots synced yet.</p>
            ) : (
              <div className="mt-4 space-y-3">
                {dashboard.upcoming_timetable.map((slot) => (
                  <article
                    key={slot.booking_id}
                    className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-slate-200 p-4"
                  >
                    <div className="space-y-1 text-sm">
                      <p className="font-semibold text-slate-900">
                        {new Date(slot.scheduled_at).toLocaleString()} · {slot.student_name || slot.student_id}{' '}
                        <span className="rounded bg-blue-50 px-2 py-0.5 text-xs text-blue-700">
                          {slot.vehicle_category.replaceAll('_', ' ')}
                        </span>
                      </p>
                      <p className="text-xs text-slate-600">
                        Route: <strong>{slot.route_name || 'Standard'}</strong> · Pickup:{' '}
                        {slot.pickup_point || 'School'} → Drop-off: {slot.dropoff_point || 'School'}
                      </p>
                      {slot.weaknesses.length > 0 && (
                        <div className="flex flex-wrap gap-1.5 pt-1">
                          {slot.weaknesses.map((w) => (
                            <span key={w} className="rounded bg-rose-50 px-2 py-0.5 text-xs text-rose-800">
                              Watch: {w}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>

                    <div className="flex flex-wrap gap-2 text-xs font-medium">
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
                  </article>
                ))}
              </div>
            )}
          </div>

          <div className="grid gap-6 lg:grid-cols-3">
            <div className="space-y-3 rounded-xl border border-slate-200 bg-white p-5">
              <h2 className="text-lg font-semibold">
                Assigned Students ({dashboard.assigned_students_count})
              </h2>
              {dashboard.assigned_students.length === 0 ? (
                <p className="text-sm text-slate-500">No students currently assigned.</p>
              ) : (
                dashboard.assigned_students.map((stu) => {
                  const selected = stu.student_id === selectedStudentId;
                  return (
                    <button
                      key={stu.student_id}
                      type="button"
                      onClick={() => setSelectedStudentId(stu.student_id)}
                      className={`w-full rounded-xl border p-4 text-left transition ${
                        selected
                          ? 'border-blue-500 bg-blue-50/50'
                          : 'border-slate-200 bg-white hover:border-slate-300'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold text-slate-900">
                          {stu.student_name || stu.student_id}
                        </span>
                        <span className="rounded bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700">
                          {stu.practical_mastery_pct}% mastery
                        </span>
                      </div>
                      <p className="mt-1 text-xs text-slate-600">
                        Stage: {stu.current_stage.replaceAll('_', ' ')} · Readiness:{' '}
                        {stu.readiness_status.replaceAll('_', ' ')}
                      </p>
                      {stu.other_instructors_feedback_count > 0 && (
                        <p className="mt-1.5 text-xs font-medium text-indigo-700">
                          {stu.other_instructors_feedback_count} handover note(s) from other instructors
                        </p>
                      )}
                      {stu.recurring_weaknesses.length > 0 && (
                        <div className="mt-2 flex flex-wrap gap-1">
                          {stu.recurring_weaknesses.slice(0, 3).map((w) => (
                            <span key={w} className="rounded bg-amber-50 px-1.5 py-0.5 text-[11px] text-amber-900">
                              {w}
                            </span>
                          ))}
                        </div>
                      )}
                    </button>
                  );
                })
              )}
            </div>

            <div className="space-y-5 lg:col-span-2">
              {handoverLoading ? (
                <p className="rounded-xl border border-slate-200 bg-white p-6 text-slate-500">
                  Loading cross-instructor handover record…
                </p>
              ) : handover ? (
                <>
                  <JourneyProgress journey={handover.journey} compact />

                  <div className="space-y-4 rounded-xl border border-slate-200 bg-white p-6">
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <div>
                        <h2 className="text-xl font-bold text-slate-900">
                          Handover Dossier: {handover.student_name || handover.student_id}
                        </h2>
                        <p className="text-xs text-slate-500">
                          Mastery {handover.practical_mastery_pct}% · Readiness:{' '}
                          {handover.readiness_status.replaceAll('_', ' ')} · Learning resources{' '}
                          {handover.learning_summary.completion_rate_pct}% complete
                        </p>
                      </div>
                      <div className="flex flex-wrap gap-2 text-xs font-medium">
                        <Link
                          to={handover.action_links.assessment_url}
                          className="rounded-lg bg-blue-700 px-3 py-1.5 text-white hover:bg-blue-800"
                        >
                          Record Assessment
                        </Link>
                        <Link
                          to={handover.action_links.assign_resource_url}
                          className="rounded-lg border border-slate-300 px-3 py-1.5 text-slate-700 hover:bg-slate-50"
                        >
                          Assign Resource
                        </Link>
                        <Link
                          to={handover.action_links.readiness_url}
                          className="rounded-lg border border-emerald-300 bg-emerald-50 px-3 py-1.5 text-emerald-800 hover:bg-emerald-100"
                        >
                          Approve Readiness
                        </Link>
                      </div>
                    </div>

                    <div className="grid gap-3 sm:grid-cols-3">
                      <div className="rounded-lg bg-rose-50/70 p-3">
                        <p className="text-xs font-semibold uppercase text-rose-800">Weak Skills</p>
                        <p className="mt-1 text-xs text-rose-900">
                          {handover.weak_skills.length > 0 ? handover.weak_skills.join(', ') : 'None flagged'}
                        </p>
                      </div>
                      <div className="rounded-lg bg-amber-50/70 p-3">
                        <p className="text-xs font-semibold uppercase text-amber-800">Recurring Weaknesses</p>
                        <p className="mt-1 text-xs text-amber-900">
                          {handover.recurring_weaknesses.length > 0
                            ? handover.recurring_weaknesses.join(', ')
                            : 'None recorded'}
                        </p>
                      </div>
                      <div className="rounded-lg bg-indigo-50/70 p-3">
                        <p className="text-xs font-semibold uppercase text-indigo-800">Weak Theory Topics</p>
                        <p className="mt-1 text-xs text-indigo-900">
                          {handover.weak_theory_topics.length > 0
                            ? handover.weak_theory_topics.join(', ')
                            : 'None flagged'}
                        </p>
                      </div>
                    </div>

                    <div>
                      <h3 className="text-sm font-semibold uppercase tracking-wide text-indigo-800">
                        Feedback From Other Instructors ({handover.feedback_from_other_instructors.length})
                      </h3>
                      {handover.feedback_from_other_instructors.length === 0 ? (
                        <p className="mt-2 text-sm text-slate-500">No handover notes from other instructors yet.</p>
                      ) : (
                        <div className="mt-2 space-y-2">
                          {handover.feedback_from_other_instructors.map((fb) => (
                            <article key={fb.id} className="rounded-lg border border-indigo-200 bg-indigo-50/40 p-3 text-sm">
                              <div className="flex justify-between text-xs text-indigo-900">
                                <strong>{fb.instructor_name || fb.instructor_id} · Lesson {fb.lesson_id}</strong>
                                <span>{new Date(fb.lesson_date).toLocaleDateString()} · Avg {fb.lesson_average_score}/5</span>
                              </div>
                              <p className="mt-1 text-slate-800">{fb.feedback}</p>
                              {fb.next_lesson_focus && (
                                <p className="mt-1 text-xs text-slate-600">
                                  <strong>Handover Next Focus:</strong> {fb.next_lesson_focus}
                                </p>
                              )}
                            </article>
                          ))}
                        </div>
                      )}
                    </div>

                    <div>
                      <h3 className="text-sm font-semibold uppercase tracking-wide text-slate-600">
                        Complete Prior Lesson History ({handover.prior_lesson_history.length})
                      </h3>
                      {handover.prior_lesson_history.length === 0 ? (
                        <p className="mt-2 text-sm text-slate-500">No prior lessons assessed yet.</p>
                      ) : (
                        <div className="mt-2 space-y-2">
                          {handover.prior_lesson_history.map((item) => (
                            <article key={item.id} className="rounded-lg border border-slate-200 p-3 text-sm">
                              <div className="flex justify-between text-xs text-slate-500">
                                <strong className="text-slate-900">
                                  Lesson {item.lesson_id} · {item.instructor_name || item.instructor_id}
                                </strong>
                                <span>{new Date(item.lesson_date).toLocaleDateString()} · {item.lesson_average_score}/5</span>
                              </div>
                              <p className="mt-1 text-slate-700">{item.feedback}</p>
                            </article>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                </>
              ) : (
                <div className="rounded-xl border border-slate-200 bg-white p-6 text-slate-500">
                  Select an assigned student on the left to inspect prior lesson history and handover feedback.
                </div>
              )}
            </div>
          </div>
        </>
      ) : null}
    </section>
  );
}
