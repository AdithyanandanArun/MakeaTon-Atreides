/* Printable Student Progress Report combining six-stage journey, charts, lesson counts and readiness. */
import { useCallback, useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext.jsx';
import { getStudentProgressReport } from './dashboardApi.js';
import { JourneyProgress } from './JourneyProgress.jsx';
import { SkillMasteryChart, TheoryScoreChart } from './ProgressCharts.jsx';

export function StudentProgressReportPage() {
  const { token, user } = useAuth();
  const [searchParams] = useSearchParams();
  const initialStudent = searchParams.get('student_id') || user?.studentId || '';
  const initialCategory =
    searchParams.get('vehicle_category') === 'two_wheeler' ? 'two_wheeler' : 'four_wheeler';

  const [studentIdInput, setStudentIdInput] = useState(initialStudent);
  const [activeStudentId, setActiveStudentId] = useState(initialStudent);
  const [vehicleCategory, setVehicleCategory] = useState(initialCategory);
  const [report, setReport] = useState(null);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');

  useEffect(() => {
    if (!searchParams.get('student_id') && user?.studentId) {
      setStudentIdInput(user.studentId);
      setActiveStudentId(user.studentId);
    }
  }, [user, searchParams]);

  const loadReport = useCallback(async () => {
    if (!token || !activeStudentId) return;
    setLoading(true);
    setErrorMsg('');
    try {
      const data = await getStudentProgressReport(token, activeStudentId, vehicleCategory);
      setReport(data);
    } catch (err) {
      setErrorMsg(err.message || 'Could not load student progress report.');
    } finally {
      setLoading(false);
    }
  }, [token, activeStudentId, vehicleCategory]);

  useEffect(() => {
    loadReport();
  }, [loadReport]);

  if (!token || !user) {
    return (
      <section className="rounded-xl border border-amber-200 bg-amber-50 p-6">
        <h1 className="text-2xl font-bold text-slate-900">Student Progress Report</h1>
        <p className="mt-2 text-slate-700">
          Set a student or staff session token in the header to view six-stage journey progress reports.
        </p>
      </section>
    );
  }

  return (
    <section className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-sm font-semibold uppercase tracking-widest text-blue-700">Progress Visualization</p>
          <h1 className="mt-1 text-3xl font-bold text-slate-900">Student Progress Report</h1>
          <p className="mt-2 text-slate-600">
            End-to-end six-stage journey status, skill &amp; theory analytics, lesson counts, and driving-test readiness.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Vehicle category"
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
            value={vehicleCategory}
            onChange={(e) => setVehicleCategory(e.target.value)}
          >
            <option value="four_wheeler">Four-Wheeler (4W)</option>
            <option value="two_wheeler">Two-Wheeler (2W)</option>
          </select>

          {user.role !== 'student' && (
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
                placeholder="Student ID (e.g. stu-1)"
                value={studentIdInput}
                onChange={(e) => setStudentIdInput(e.target.value)}
              />
              <button
                type="submit"
                className="rounded-lg bg-slate-900 px-3 py-2 text-sm font-medium text-white hover:bg-slate-800"
              >
                Generate
              </button>
            </form>
          )}

          {report && (
            <button
              type="button"
              onClick={() => window.print()}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium hover:bg-slate-50"
            >
              Print Report
            </button>
          )}
        </div>
      </div>

      {errorMsg && <p role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-rose-900">{errorMsg}</p>}

      {!activeStudentId ? (
        <p className="rounded-xl border border-slate-200 bg-white p-6 text-slate-600">
          Enter a Student ID above to generate a progress report.
        </p>
      ) : loading ? (
        <p className="text-slate-500">Generating progress report…</p>
      ) : report ? (
        <div className="space-y-6">
          {report.data_completeness_notes.length > 0 && (
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-700">
              <p className="font-semibold text-slate-900">Onboarding / Missing Data Notes</p>
              <ul className="mt-1 list-disc pl-5">
                {report.data_completeness_notes.map((note, idx) => (
                  <li key={idx}>{note}</li>
                ))}
              </ul>
            </div>
          )}

          <JourneyProgress journey={report.journey} />

          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-xl border border-slate-200 bg-white p-5">
              <p className="text-xs font-semibold uppercase text-slate-500">Practical Lessons</p>
              <p className="mt-1 text-2xl font-bold">
                {report.lesson_counts.completed_lessons} / {report.lesson_counts.required_lessons}
              </p>
              <p className="mt-1 text-xs text-slate-500">
                {report.lesson_counts.assessed_lessons} assessed ({report.lesson_counts.completion_pct}%)
              </p>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-5">
              <p className="text-xs font-semibold uppercase text-slate-500">Practical Mastery</p>
              <p className="mt-1 text-2xl font-bold text-blue-700">
                {report.readiness.practical_mastery_pct}%
              </p>
              <p className="mt-1 text-xs text-slate-500">Weighted skill score</p>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-5">
              <p className="text-xs font-semibold uppercase text-slate-500">Theory Readiness</p>
              <p
                className={`mt-1 text-xl font-bold ${
                  report.readiness.theory_ready ? 'text-emerald-700' : 'text-amber-700'
                }`}
              >
                {report.readiness.theory_ready ? 'LL Theory Ready' : 'In Progress'}
              </p>
              <p className="mt-1 text-xs text-slate-500">
                Avg {report.theory_progress.average_score_pct}% · {report.learning_summary.completion_rate_pct}% resources done
              </p>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-5">
              <p className="text-xs font-semibold uppercase text-slate-500">Driving Test Readiness</p>
              <p
                className={`mt-1 text-xl font-bold ${
                  report.readiness.recommended_for_driving_test ? 'text-emerald-700' : 'text-slate-700'
                }`}
              >
                {report.readiness.practical_readiness_status.replaceAll('_', ' ')}
              </p>
              <p className="mt-1 text-xs text-slate-500">
                {report.readiness.recommended_for_driving_test ? 'Approved for RTO test' : 'Pending approval'}
              </p>
            </div>
          </div>

          <div className="grid gap-6 lg:grid-cols-2">
            <SkillMasteryChart skills={report.skill_chart} />
            <TheoryScoreChart attempts={report.theory_chart} />
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-6">
            <h2 className="text-lg font-semibold text-slate-900">
              Assessment History ({report.assessment_history.length})
            </h2>
            {report.assessment_history.length === 0 ? (
              <p className="mt-3 text-sm text-slate-500">No practical lesson assessments recorded yet.</p>
            ) : (
              <div className="mt-4 space-y-3">
                {report.assessment_history.map((item) => (
                  <article key={item.id} className="rounded-lg border border-slate-200 p-4 text-sm">
                    <div className="flex flex-wrap justify-between gap-2">
                      <strong>
                        Lesson {item.lesson_id} · {item.instructor_name || item.instructor_id}
                      </strong>
                      <span className="text-xs text-slate-500">
                        {new Date(item.lesson_date).toLocaleDateString()} · Avg {item.lesson_average_score}/5
                      </span>
                    </div>
                    <p className="mt-1 text-slate-700">{item.feedback}</p>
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
