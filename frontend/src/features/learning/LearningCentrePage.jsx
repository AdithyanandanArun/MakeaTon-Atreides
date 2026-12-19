/* Show deduplicated assigned YouTube videos, PDFs, theory lessons, traffic rules and road signs with completion tracking. */
import { useCallback, useEffect, useState } from 'react';
import { useAuth } from '../../context/AuthContext.jsx';
import {
  downloadResourcePdf,
  getStudentLearningSummary,
  listStudentAssignedResources,
  updateResourceCompletion,
} from './learningApi.js';

export function LearningCentrePage() {
  const { token, user } = useAuth();
  const [studentIdInput, setStudentIdInput] = useState(user?.studentId || '');
  const [activeStudentId, setActiveStudentId] = useState(user?.studentId || '');
  const [typeFilter, setTypeFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [items, setItems] = useState([]);
  const [summary, setSummary] = useState(null);
  const [selectedItem, setSelectedItem] = useState(null);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');

  useEffect(() => {
    if (user?.studentId) {
      setStudentIdInput(user.studentId);
      setActiveStudentId(user.studentId);
    }
  }, [user]);

  const loadFeed = useCallback(async () => {
    if (!token || !activeStudentId) return;
    setLoading(true);
    setErrorMsg('');
    try {
      const [page, sum] = await Promise.all([
        listStudentAssignedResources(token, activeStudentId, {
          resource_type: typeFilter,
          completion_status: statusFilter,
          page_size: 50,
        }),
        getStudentLearningSummary(token, activeStudentId),
      ]);
      setItems(page.items);
      setSummary(sum);
    } catch (err) {
      setErrorMsg(err.message || 'Could not load assigned learning materials.');
    } finally {
      setLoading(false);
    }
  }, [token, activeStudentId, typeFilter, statusFilter]);

  useEffect(() => {
    loadFeed();
  }, [loadFeed]);

  async function handleProgressUpdate(resourceId, nextStatus, progressPercent) {
    setErrorMsg('');
    try {
      await updateResourceCompletion(token, activeStudentId, resourceId, {
        status: nextStatus,
        progress_percent: progressPercent,
      });
      await loadFeed();
    } catch (err) {
      setErrorMsg(err.message || 'Could not update completion progress.');
    }
  }

  async function handlePdfDownload(resource) {
    setErrorMsg('');
    try {
      await downloadResourcePdf(token, resource.id, resource.pdf_filename || `${resource.title}.pdf`);
    } catch (err) {
      setErrorMsg(err.message || 'Could not download PDF.');
    }
  }

  if (!token || !user) {
    return (
      <section className="rounded-xl border border-amber-200 bg-amber-50 p-6">
        <h1 className="text-2xl font-bold text-slate-900">Learning Centre</h1>
        <p className="mt-2 text-slate-700">
          Provide an authenticated student or staff session token in the header to view assigned learning materials and track completion.
        </p>
      </section>
    );
  }

  const isStaff = user.role !== 'student';

  return (
    <section className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-sm font-semibold uppercase tracking-widest text-blue-700">Learning Centre</p>
          <h1 className="mt-1 text-3xl font-bold text-slate-900">Assigned Study Materials</h1>
          <p className="mt-2 text-slate-600">
            Direct and course materials are automatically merged so each resource is tracked once.
          </p>
        </div>

        {isStaff && (
          <form
            className="flex items-center gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              setActiveStudentId(studentIdInput.trim());
            }}
          >
            <input
              aria-label="Inspect student ID"
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
              placeholder="Student ID (e.g. stu-1)"
              value={studentIdInput}
              onChange={(e) => setStudentIdInput(e.target.value)}
            />
            <button
              type="submit"
              className="rounded-lg bg-slate-900 px-3 py-2 text-sm font-medium text-white hover:bg-slate-800"
            >
              View Student
            </button>
          </form>
        )}
      </div>

      {summary && (
        <div className="grid gap-4 sm:grid-cols-4">
          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <p className="text-xs font-semibold uppercase text-slate-500">Assigned</p>
            <p className="mt-1 text-2xl font-bold">{summary.total_assigned}</p>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <p className="text-xs font-semibold uppercase text-slate-500">Completed</p>
            <p className="mt-1 text-2xl font-bold text-emerald-700">{summary.completed_count}</p>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <p className="text-xs font-semibold uppercase text-slate-500">In Progress</p>
            <p className="mt-1 text-2xl font-bold text-amber-700">{summary.in_progress_count}</p>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <p className="text-xs font-semibold uppercase text-slate-500">Completion Rate</p>
            <p className="mt-1 text-2xl font-bold text-blue-700">{summary.completion_rate_pct}%</p>
          </div>
        </div>
      )}

      <div className="flex flex-wrap gap-3">
        <select
          aria-label="Filter by resource type"
          className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
          value={typeFilter}
          onChange={(e) => setTypeFilter(e.target.value)}
        >
          <option value="">All types</option>
          <option value="youtube">YouTube Videos</option>
          <option value="pdf">PDF Documents</option>
          <option value="theory_lesson">Theory Lessons</option>
          <option value="traffic_rule">Traffic Rules</option>
          <option value="road_sign">Road Signs</option>
        </select>

        <select
          aria-label="Filter by completion status"
          className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
        >
          <option value="">All statuses</option>
          <option value="not_started">Not started</option>
          <option value="in_progress">In progress</option>
          <option value="completed">Completed</option>
        </select>
      </div>

      {errorMsg && (
        <p role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-rose-900">
          {errorMsg}
        </p>
      )}

      {!activeStudentId ? (
        <p className="text-slate-600">Enter a student ID above to inspect their learning centre.</p>
      ) : loading ? (
        <p className="text-slate-500">Loading assigned resources…</p>
      ) : items.length === 0 ? (
        <div className="rounded-xl border border-slate-200 bg-white p-6 text-slate-600">
          No assigned learning materials match these filters yet.
        </div>
      ) : (
        <div className="grid gap-5 md:grid-cols-2">
          {items.map((item) => {
            const { resource, completion, assignment_sources: sources, due_at: dueAt } = item;
            return (
              <article key={resource.id} className="flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-5">
                <div className="space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="rounded bg-blue-50 px-2.5 py-0.5 text-xs font-semibold uppercase text-blue-700">
                      {resource.resource_type.replace('_', ' ')}
                    </span>
                    <span
                      className={`rounded px-2.5 py-0.5 text-xs font-semibold ${
                        completion.status === 'completed'
                          ? 'bg-emerald-100 text-emerald-800'
                          : completion.status === 'in_progress'
                            ? 'bg-amber-100 text-amber-800'
                            : 'bg-slate-100 text-slate-700'
                      }`}
                    >
                      {completion.status.replace('_', ' ')} ({completion.progress_percent}%)
                    </span>
                  </div>

                  <div>
                    <h2 className="text-lg font-semibold text-slate-900">{resource.title}</h2>
                    {resource.description && <p className="mt-1 text-sm text-slate-600">{resource.description}</p>}
                  </div>

                  <p className="text-xs text-slate-500">
                    Topic: <span className="font-medium text-slate-700">{resource.topic}</span> ·{' '}
                    {resource.estimated_minutes} min · {resource.vehicle_category}
                    {dueAt ? ` · Due ${new Date(dueAt).toLocaleDateString()}` : ''}
                  </p>

                  <div className="flex flex-wrap gap-1.5">
                    {sources.map((src) => (
                      <span key={src.assignment_id} className="rounded bg-slate-100 px-2 py-0.5 text-xs text-slate-600">
                        {src.target_type === 'course' ? `Course: ${src.course_id}` : 'Direct assignment'}
                      </span>
                    ))}
                  </div>
                </div>

                <div className="mt-5 flex flex-wrap items-center gap-2 border-t border-slate-100 pt-4">
                  <button
                    type="button"
                    onClick={() => setSelectedItem(item)}
                    className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm font-medium hover:bg-slate-50"
                  >
                    Open Material
                  </button>
                  {resource.has_pdf && (
                    <button
                      type="button"
                      onClick={() => handlePdfDownload(resource)}
                      className="rounded-lg border border-blue-200 bg-blue-50 px-3 py-1.5 text-sm font-medium text-blue-800 hover:bg-blue-100"
                    >
                      Download PDF
                    </button>
                  )}
                  {completion.status !== 'in_progress' && completion.status !== 'completed' && (
                    <button
                      type="button"
                      onClick={() => handleProgressUpdate(resource.id, 'in_progress', 50)}
                      className="rounded-lg bg-amber-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-amber-700"
                    >
                      Start
                    </button>
                  )}
                  {completion.status !== 'completed' && (
                    <button
                      type="button"
                      onClick={() => handleProgressUpdate(resource.id, 'completed', 100)}
                      className="rounded-lg bg-emerald-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-emerald-800"
                    >
                      Mark Complete
                    </button>
                  )}
                </div>
              </article>
            );
          })}
        </div>
      )}

      {selectedItem && (
        <div className="rounded-xl border border-blue-200 bg-white p-6 shadow-sm">
          <div className="flex items-start justify-between gap-4">
            <div>
              <h2 className="text-xl font-bold text-slate-900">{selectedItem.resource.title}</h2>
              {selectedItem.resource.road_sign_code && (
                <p className="mt-1 text-sm text-slate-600">
                  Road Sign {selectedItem.resource.road_sign_code} ({selectedItem.resource.road_sign_category || 'standard'})
                </p>
              )}
            </div>
            <button
              type="button"
              onClick={() => setSelectedItem(null)}
              className="rounded-lg border border-slate-300 px-3 py-1 text-sm hover:bg-slate-50"
            >
              Close
            </button>
          </div>

          {selectedItem.resource.youtube_video_id && (
            <div className="mt-4 aspect-video w-full overflow-hidden rounded-lg bg-slate-900">
              <iframe
                className="h-full w-full"
                src={`https://www.youtube-nocookie.com/embed/${selectedItem.resource.youtube_video_id}`}
                title={selectedItem.resource.title}
                allowFullScreen
              />
            </div>
          )}

          {selectedItem.resource.content_body && (
            <div className="mt-4 whitespace-pre-wrap rounded-lg bg-slate-50 p-4 text-sm leading-relaxed text-slate-800">
              {selectedItem.resource.content_body}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
