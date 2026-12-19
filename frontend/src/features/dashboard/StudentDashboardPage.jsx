/* Unified student dashboard aggregating journey stages, next booking, credits, theory, mastery, readiness and feedback. */
import { useCallback, useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext.jsx';
import { getMyStudentDashboard, getStudentDashboardSummary, getStudentTimeline } from './dashboardApi.js';
import { StudentTimeline } from './StudentTimeline.jsx';
import { SkillMasteryChart, TheoryScoreChart } from './ProgressCharts.jsx';
import { humanize, lessonTime, rupees } from '../../utils/format';

export function StudentDashboardPage() {
  const { user } = useAuth();
  const [searchParams] = useSearchParams();
  const isStudent = user?.role === 'student';

  const initialStudent = searchParams.get('student_id') || user?.studentId || '';
  const [studentIdInput, setStudentIdInput] = useState(initialStudent);
  const [activeStudentId, setActiveStudentId] = useState(initialStudent);
  const [vehicleCategory, setVehicleCategory] = useState('');
  const [dashboard, setDashboard] = useState(null);
  const [timeline, setTimeline] = useState(null);
  const [timelineError, setTimelineError] = useState('');
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');

  useEffect(() => {
    if (isStudent && user?.studentId) {
      setActiveStudentId(user.studentId);
      setStudentIdInput(user.studentId);
    }
  }, [isStudent, user]);

  const loadDashboard = useCallback(async () => {
    if (!user) return;
    if (!isStudent && !activeStudentId) return;
    setLoading(true);
    setErrorMsg('');
    try {
      const data = isStudent
        ? await getMyStudentDashboard(vehicleCategory || undefined)
        : await getStudentDashboardSummary(activeStudentId, vehicleCategory || undefined);
      setDashboard(data);
      setTimeline(null);
      setTimelineError('');
      try {
        setTimeline(await getStudentTimeline(data.student_id, vehicleCategory || undefined));
      } catch (error) {
        setTimelineError(error.message || 'Could not load the timeline.');
      }
    } catch (err) {
      setErrorMsg(err.message || 'Could not load student dashboard.');
    } finally {
      setLoading(false);
    }
  }, [user, isStudent, activeStudentId, vehicleCategory]);

  useEffect(() => {
    loadDashboard();
  }, [loadDashboard]);


  return (
    <section className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1>My progress</h1>
          <p className="subtitle">Track lessons, licence milestones and driving readiness.</p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Vehicle category"
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
            value={vehicleCategory}
            onChange={(e) => setVehicleCategory(e.target.value)}
          >
            <option value="">All vehicles</option>
            <option value="four_wheeler">Car (four-wheeler)</option>
            <option value="two_wheeler">Scooter (two-wheeler)</option>
          </select>

          {!isStudent && (
            <form
              className="flex items-center gap-2"
              onSubmit={(e) => {
                e.preventDefault();
                setActiveStudentId(studentIdInput.trim());
              }}
            >
              <input
                aria-label="Student ID"
                className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                placeholder="Student ID (e.g. 3)"
                value={studentIdInput}
                onChange={(e) => setStudentIdInput(e.target.value)}
              />
              <button
                type="submit"
                className="rounded-lg bg-slate-900 px-3 py-2 text-sm font-medium text-white hover:bg-slate-800"
              >
                Inspect
              </button>
            </form>
          )}
        </div>
      </div>

      {errorMsg && <p role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-rose-900">{errorMsg}</p>}

      {!isStudent && !activeStudentId ? (
        <p className="rounded-xl border border-slate-200 bg-white p-6 text-slate-600">
          Enter a Student ID above to inspect their aggregated dashboard.
        </p>
      ) : loading ? (
        <p className="text-slate-500">Loading dashboard…</p>
      ) : dashboard ? (
        <div className="space-y-6">
          {timelineError && <p role="alert" className="text-rose-700">{timelineError}</p>}
          <StudentTimeline timeline={timeline} timezone={dashboard.school_timezone} isStudent={isStudent} />
          {(dashboard.recent_feedback[0]?.next_lesson_focus || dashboard.skill_chart.some(skill => skill.is_weak || skill.trend === 'declining') || dashboard.theory_progress.graded_attempts > 0) && <section className="rounded-xl border border-slate-200 bg-white p-6">
            <h2 className="text-lg font-semibold">Suggested focus</h2>
            <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-slate-700">
              {dashboard.recent_feedback[0]?.next_lesson_focus && <li>Instructor's next lesson focus: {dashboard.recent_feedback[0].next_lesson_focus}</li>}
              {dashboard.skill_chart.filter(skill => skill.is_weak || skill.trend === 'declining').slice(0, 3).map(skill => <li key={skill.rubric_code}>Practise {skill.label} ({skill.trend}).</li>)}
              {dashboard.theory_progress.graded_attempts > 0 && <li>Review theory: your average score is {dashboard.theory_progress.average_score_pct}%.</li>}
            </ul>
            <Link to="/learning" className="mt-2 inline-block text-sm font-semibold text-blue-700 underline">Open learning centre</Link>
          </section>}

          <div className="grid gap-6 lg:grid-cols-3">
            <div className="rounded-xl border border-slate-200 bg-white p-6">
              <p className="text-xs font-semibold uppercase tracking-widest text-blue-700">Next practical lesson</p>
              {dashboard.next_lesson ? (
                <div className="mt-3 space-y-2 text-sm text-slate-700">
                  <p className="text-lg font-bold text-slate-900">
                    {lessonTime(dashboard.next_lesson.scheduled_at, dashboard.school_timezone)}
                  </p>
                  <p>
                    <strong>Instructor:</strong> {dashboard.next_lesson.instructor_name || dashboard.next_lesson.instructor_id || 'Assigned shortly'}
                  </p>
                  <p>
                    <strong>Vehicle:</strong> {humanize(dashboard.next_lesson.vehicle_category)}
                  </p>
                  <p>
                    <strong>Route:</strong> {dashboard.next_lesson.route_name || 'Standard training route'}
                  </p>
                  <p>
                    <strong>Pickup:</strong> {dashboard.next_lesson.pickup_point || 'Driving school'}
                  </p>
                  <p>
                    <strong>Drop-off:</strong> {dashboard.next_lesson.dropoff_point || 'Driving school'}
                  </p>
                </div>
              ) : (
                <p className="mt-3 text-sm text-slate-500">
                  No upcoming practical lesson booked yet. Once your Learner&apos;s Licence is verified, book a slot with route, pickup and drop-off details.
                </p>
              )}
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-6">
              <p className="text-xs font-semibold uppercase tracking-widest text-blue-700">Lesson credits &amp; payments</p>
              <div className="mt-3 grid grid-cols-3 gap-2 text-center">
                <div className="rounded-lg bg-slate-50 p-2.5">
                  <p className="text-xs text-slate-500">Remaining</p>
                  <p className="text-xl font-bold text-blue-700">{dashboard.credits.remaining_credits}</p>
                </div>
                <div className="rounded-lg bg-slate-50 p-2.5">
                  <p className="text-xs text-slate-500">Used</p>
                  <p className="text-xl font-bold text-slate-900">{dashboard.credits.used_credits}</p>
                </div>
                <div className="rounded-lg bg-slate-50 p-2.5">
                  <p className="text-xs text-slate-500">Total</p>
                  <p className="text-xl font-bold text-slate-900">{dashboard.credits.total_credits}</p>
                </div>
              </div>
              <div className="mt-4 space-y-1 text-sm text-slate-700">
                <p>
                  <strong>Paid:</strong> {rupees(dashboard.credits.amount_paid, dashboard.credits.currency)}
                </p>
                <p>
                  <strong>Balance due:</strong>{' '}
                  <span className={dashboard.credits.amount_due > 0 ? 'font-semibold text-rose-700' : 'text-emerald-700'}>
                    {rupees(dashboard.credits.amount_due, dashboard.credits.currency)}
                  </span>
                </p>
              </div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-6">
              <p className="text-xs font-semibold uppercase tracking-widest text-blue-700">Documents, licence &amp; tests</p>
              <dl className="mt-3 space-y-2 text-sm text-slate-700">
                <div className="flex justify-between">
                  <dt className="text-slate-500">Registration</dt>
                  <dd className="font-medium capitalize">{dashboard.registration_status.replaceAll('_', ' ')}</dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-slate-500">Documents</dt>
                  <dd className="font-medium capitalize">{dashboard.documents_status.replaceAll('_', ' ')}</dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-slate-500">Learner&apos;s Licence</dt>
                  <dd className="font-medium capitalize">
                    {dashboard.learners_licence_status.replaceAll('_', ' ')}
                    {dashboard.learners_licence_number ? ` (${dashboard.learners_licence_number})` : ''}
                  </dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-slate-500">Driving test</dt>
                  <dd className="font-medium capitalize">
                    {dashboard.driving_test_status.replaceAll('_', ' ')}
                    {dashboard.driving_test_last_result ? ` · ${dashboard.driving_test_last_result}` : ''}
                  </dd>
                </div>
              </dl>

              {dashboard.pending_documents.length > 0 && (
                <div className="mt-3 flex flex-wrap gap-1.5">
                  {dashboard.pending_documents.map((doc) => (
                    <span key={doc} className="rounded bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-900">
                      Pending: {doc}
                    </span>
                  ))}
                </div>
              )}

              {dashboard.upcoming_appointments.length > 0 && (
                <div className="mt-3 border-t border-slate-100 pt-2">
                  <p className="text-xs font-semibold uppercase text-slate-500">Upcoming appointments</p>
                  <ul className="mt-1 space-y-1 text-xs text-slate-700">
                    {dashboard.upcoming_appointments.map((apt, idx) => (
                      <li key={idx}>
                        {humanize(apt.appointment_type)} · {lessonTime(apt.scheduled_at, dashboard.school_timezone)}
                        {apt.location ? ` (${apt.location})` : ''}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <p className="text-xs font-semibold uppercase text-slate-500">Lessons done</p>
              <p className="mt-1 text-2xl font-bold">
                {dashboard.lesson_counts.completed_lessons}/{dashboard.lesson_counts.required_lessons}
              </p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <p className="text-xs font-semibold uppercase text-slate-500">Theory average</p>
              <p className="mt-1 text-2xl font-bold text-blue-700">{dashboard.theory_progress.average_score_pct}%</p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <p className="text-xs font-semibold uppercase text-slate-500">Skill mastery</p>
              <p className="mt-1 text-2xl font-bold text-indigo-700">{dashboard.readiness.practical_mastery_pct}%</p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <p className="text-xs font-semibold uppercase text-slate-500">Driving readiness</p>
              <p className={`mt-1 text-lg font-bold ${dashboard.readiness.practical_readiness_status === 'ready' ? 'text-emerald-700' : 'text-amber-700'}`}>
                {humanize(dashboard.readiness.practical_readiness_status)}
              </p>
            </div>
            <Link
              to="/notifications"
              className="rounded-xl border border-slate-200 bg-white p-4 hover:border-blue-300"
            >
              <p className="text-xs font-semibold uppercase text-slate-500">Unread alerts</p>
              <p className="mt-1 text-2xl font-bold text-amber-700">{dashboard.unread_notifications}</p>
            </Link>
          </div>

          <div className="grid gap-6 lg:grid-cols-2">
            <SkillMasteryChart skills={dashboard.skill_chart} />
            <TheoryScoreChart attempts={dashboard.theory_chart} />
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-6">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="text-xl font-semibold">Recent instructor feedback</h2>
              <div className="flex gap-3 text-sm">
                <Link to="/learning" className="font-medium text-blue-700 hover:underline">Learning centre</Link>
                <Link to="/learning/exams" className="font-medium text-blue-700 hover:underline">Mock tests</Link>
                <Link
                  to={`/progress-report?student_id=${encodeURIComponent(dashboard.student_id)}`}
                  className="font-medium text-blue-700 hover:underline"
                >
                  Full progress report
                </Link>
              </div>
            </div>

            {dashboard.recent_feedback.length === 0 ? (
              <p className="mt-3 text-sm text-slate-500">No instructor lesson feedback recorded yet.</p>
            ) : (
              <div className="mt-4 space-y-3">
                {dashboard.recent_feedback.map((fb) => (
                  <article key={fb.id} className="rounded-lg border border-slate-200 p-4 text-sm">
                    <div className="flex flex-wrap justify-between gap-2">
                      <strong>
                        Lesson {fb.lesson_id} · {fb.instructor_name || fb.instructor_id}
                      </strong>
                      <span className="text-xs text-slate-500">
                        {new Date(fb.lesson_date).toLocaleDateString()} · Avg {fb.lesson_average_score}/5
                      </span>
                    </div>
                    <p className="mt-1 text-slate-700">{fb.feedback}</p>
                    {fb.next_lesson_focus && (
                      <p className="mt-1 text-xs text-slate-600">
                        <strong>Next Focus:</strong> {fb.next_lesson_focus}
                      </p>
                    )}
                  </article>
                ))}
              </div>
            )}
          </div>
        </div>
      ) : null}
    </section>
  );
}
