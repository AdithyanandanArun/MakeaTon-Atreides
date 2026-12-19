/* Show deduplicated assigned resources grouped by pack/stage with source attribution, language, YouTube fallback and completion tracking. */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext.jsx';
import {
  downloadResourcePdf,
  getStudentLearningSummary,
  listResources,
  listStudentAssignedResources,
  updateResourceCompletion,
} from './learningApi.js';

const STAGE_META = {
  pre_ll_theory: { label: 'Pre-LL Theory Pack', order: 1 },
  practical_training: { label: 'Practical Training Pack', order: 2 },
  driving_test_prep: { label: 'Driving Test Prep Pack', order: 3 },
  unassigned_stage: { label: 'General Study Materials', order: 4 },
};

const LANGUAGE_LABELS = {
  en: 'English',
  ml: 'Malayalam',
  hi: 'Hindi',
};

function formatLanguage(code) {
  if (!code) return 'English';
  return LANGUAGE_LABELS[code.toLowerCase()] || code.toUpperCase();
}

function formatTopic(topic) {
  return (topic || 'general').replaceAll('_', ' ');
}

function youtubeWatchUrl(resource) {
  if (resource.youtube_url) return resource.youtube_url;
  if (resource.youtube_video_id) return `https://www.youtube.com/watch?v=${resource.youtube_video_id}`;
  return null;
}

export function LearningCentrePage() {
  const { user } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();
  const [studentIdInput, setStudentIdInput] = useState(user?.studentId || '');
  const [activeStudentId, setActiveStudentId] = useState(user?.studentId || '');
  const [stageFilter, setStageFilter] = useState(searchParams.get('stage') || '');
  const [topicFilter, setTopicFilter] = useState(searchParams.get('topic') || '');
  const [categoryFilter, setCategoryFilter] = useState(searchParams.get('category') || '');
  const [typeFilter, setTypeFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [items, setItems] = useState([]);
  const [summary, setSummary] = useState(null);
  const [selectedItem, setSelectedItem] = useState(null);
  const reader = useRef(null);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');

  const deepLinkResourceId = searchParams.get('resource_id') || '';

  useEffect(() => {
    if (selectedItem && reader.current && !reader.current.open) {
      reader.current.showModal();
    }
  }, [selectedItem]);

  useEffect(() => {
    if (user?.studentId) {
      setStudentIdInput(user.studentId);
      setActiveStudentId(user.studentId);
    }
  }, [user]);

  const loadFeed = useCallback(async () => {
    if (!activeStudentId) return;
    setLoading(true);
    setErrorMsg('');
    try {
      const [page, sum] = await Promise.all([
        listStudentAssignedResources(activeStudentId, {
          resource_type: typeFilter,
          vehicle_category: categoryFilter,
          journey_stage: stageFilter,
          topic: topicFilter,
          completion_status: statusFilter,
          page_size: 100,
        }),
        getStudentLearningSummary(activeStudentId),
      ]);
      setItems(page.items);
      setSummary(sum);

      if (deepLinkResourceId) {
        const matched = page.items.find((i) => i.resource.id === deepLinkResourceId);
        if (matched) {
          setSelectedItem(matched);
        } else {
          // If linked from weak-topic recommendation to a published catalog item not yet assigned, open preview cleanly.
          try {
            const catalogPage = await listResources({ page_size: 100 });
            const catItem = catalogPage.items.find((r) => r.id === deepLinkResourceId);
            if (catItem) {
              setSelectedItem({
                resource: catItem,
                completion: null,
                assignment_sources: [],
              });
            }
          } catch {
            // Ignore fallback error if catalog lookup fails.
          }
        }
      }
    } catch (err) {
      setErrorMsg(err.message || 'Could not load assigned learning materials.');
    } finally {
      setLoading(false);
    }
  }, [activeStudentId, typeFilter, categoryFilter, stageFilter, topicFilter, statusFilter, deepLinkResourceId]);

  useEffect(() => {
    loadFeed();
  }, [loadFeed]);

  const availableTopics = useMemo(() => {
    const base = new Set(['road_signs', 'right_of_way', 'traffic_rules', 'vehicle_controls', 'parking', 'defensive_driving']);
    items.forEach((item) => {
      if (item.resource.topic) base.add(item.resource.topic);
    });
    if (topicFilter) base.add(topicFilter);
    return Array.from(base).sort();
  }, [items, topicFilter]);

  const groupedItems = useMemo(() => {
    const groups = new Map();
    items.forEach((item) => {
      const key = item.resource.journey_stage || 'unassigned_stage';
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(item);
    });
    return Array.from(groups.entries()).sort(
      ([a], [b]) => (STAGE_META[a]?.order || 99) - (STAGE_META[b]?.order || 99),
    );
  }, [items]);

  async function handleProgressUpdate(resourceId, nextStatus, progressPercent) {
    setErrorMsg('');
    try {
      await updateResourceCompletion(activeStudentId, resourceId, {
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
      await downloadResourcePdf(resource.id, resource.pdf_filename || `${resource.title}.pdf`);
    } catch (err) {
      setErrorMsg(err.message || 'Could not download PDF.');
    }
  }

  function clearFilters() {
    setStageFilter('');
    setTopicFilter('');
    setCategoryFilter('');
    setTypeFilter('');
    setStatusFilter('');
    if (searchParams.toString()) setSearchParams({});
  }

  const isStaff = user.role !== 'student';
  const hasActiveFilters = Boolean(stageFilter || topicFilter || categoryFilter || typeFilter || statusFilter);

  return (
    <section className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1>Learning centre</h1>
          <p className="subtitle">Curated theory, road signs and practical driving drills grouped by stage.</p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Link
            to="/learning/road-signs"
            className="rounded-lg border border-blue-200 bg-blue-50 px-3 py-2 text-sm font-medium text-blue-800 hover:bg-blue-100"
          >
            Road-Sign Reference
          </Link>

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
                placeholder="Student ID (e.g. 3)"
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
      </div>

      {summary && (
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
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

      <div className="flex flex-wrap items-center gap-3">
        <select
          aria-label="Filter by learning pack"
          className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
          value={stageFilter}
          onChange={(e) => setStageFilter(e.target.value)}
        >
          <option value="">All packs / stages</option>
          <option value="pre_ll_theory">Pre-LL Theory Pack</option>
          <option value="practical_training">Practical Training Pack</option>
          <option value="driving_test_prep">Driving Test Prep Pack</option>
        </select>

        <select
          aria-label="Filter by topic"
          className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
          value={topicFilter}
          onChange={(e) => setTopicFilter(e.target.value)}
        >
          <option value="">All topics</option>
          {availableTopics.map((topic) => (
            <option key={topic} value={topic}>{formatTopic(topic)}</option>
          ))}
        </select>

        <select
          aria-label="Filter by vehicle category"
          className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
          value={categoryFilter}
          onChange={(e) => setCategoryFilter(e.target.value)}
        >
          <option value="">All vehicles</option>
          <option value="two_wheeler">Two-Wheeler (2W)</option>
          <option value="four_wheeler">Four-Wheeler (4W)</option>
          <option value="both">2W &amp; 4W (Both)</option>
        </select>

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

        {hasActiveFilters && (
          <button
            type="button"
            onClick={clearFilters}
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-700 hover:bg-slate-50"
          >
            Clear filters
          </button>
        )}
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
        <div className="space-y-3 rounded-xl border border-slate-200 bg-white p-6 text-slate-600">
          <p className="font-medium text-slate-900">
            {hasActiveFilters
              ? 'No assigned materials match the current filters.'
              : 'No learning materials have been assigned to you yet.'}
          </p>
          <p className="text-sm">
            {hasActiveFilters
              ? 'Try clearing a filter to see all assigned resources, or browse the printable Road-Sign Reference.'
              : 'Once your course starter pack or instructor materials are assigned, they will appear here grouped by stage.'}
          </p>
          <div className="flex flex-wrap gap-2 pt-1">
            {hasActiveFilters && (
              <button
                type="button"
                onClick={clearFilters}
                className="rounded-lg bg-slate-900 px-3 py-1.5 text-sm font-medium text-white hover:bg-slate-800"
              >
                Reset filters
              </button>
            )}
            <Link
              to="/learning/road-signs"
              className="rounded-lg border border-blue-200 bg-blue-50 px-3 py-1.5 text-sm font-medium text-blue-800 hover:bg-blue-100"
            >
              Open Road-Sign Reference
            </Link>
          </div>
        </div>
      ) : (
        <div className="space-y-8">
          {groupedItems.map(([stageKey, stageItems]) => (
            <div key={stageKey} className="space-y-4">
              <div className="flex items-center justify-between border-b border-slate-200 pb-2">
                <h2 className="text-xl font-semibold text-slate-900">
                  {STAGE_META[stageKey]?.label || 'Study Materials'} ({stageItems.length})
                </h2>
              </div>

              <div className="grid gap-5 md:grid-cols-2">
                {stageItems.map((item) => {
                  const { resource, completion, assignment_sources: sources, due_at: dueAt } = item;
                  const watchUrl = youtubeWatchUrl(resource);
                  return (
                    <article
                      key={resource.id}
                      className="flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-5"
                    >
                      <div className="space-y-3">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="rounded bg-blue-50 px-2.5 py-0.5 text-xs font-semibold uppercase text-blue-700">
                              {resource.resource_type.replaceAll('_', ' ')}
                            </span>
                            <span className="rounded bg-indigo-50 px-2 py-0.5 text-xs font-medium text-indigo-800">
                              {formatLanguage(resource.language)}
                            </span>
                          </div>
                          <span
                            className={`rounded px-2.5 py-0.5 text-xs font-semibold ${
                              completion.status === 'completed'
                                ? 'bg-emerald-100 text-emerald-800'
                                : completion.status === 'in_progress'
                                  ? 'bg-amber-100 text-amber-800'
                                  : 'bg-slate-100 text-slate-700'
                            }`}
                          >
                            {completion.status.replaceAll('_', ' ')} ({completion.progress_percent}%)
                          </span>
                        </div>

                        <div>
                          <h3 className="text-lg font-semibold text-slate-900">{resource.title}</h3>
                          {resource.description && (
                            <p className="mt-1 text-sm text-slate-600">{resource.description}</p>
                          )}
                        </div>

                        <p className="text-xs text-slate-500">
                          Topic: <span className="font-medium capitalize text-slate-700">{formatTopic(resource.topic)}</span> ·{' '}
                          {resource.estimated_minutes} min · {resource.vehicle_category.replaceAll('_', ' ')}
                          {dueAt ? ` · Due ${new Date(dueAt).toLocaleDateString()}` : ''}
                        </p>

                        {(resource.source_publisher || resource.source_url) && (
                          <p className="text-xs text-slate-600">
                            Source:{' '}
                            {resource.source_url ? (
                              <a
                                href={resource.source_url}
                                target="_blank"
                                rel="noreferrer"
                                className="font-medium text-blue-700 underline hover:text-blue-900"
                              >
                                {resource.source_publisher || resource.source_url}
                              </a>
                            ) : (
                              <span className="font-medium">{resource.source_publisher}</span>
                            )}
                            {resource.verified_at ? ` · Verified ${resource.verified_at}` : ''}
                          </p>
                        )}

                        <div className="flex flex-wrap gap-1.5">
                          {sources.map((src) => (
                            <span
                              key={src.assignment_id}
                              className="rounded bg-slate-100 px-2 py-0.5 text-xs text-slate-600"
                            >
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
                          {completion.status === 'completed' ? 'Reopen lesson' : 'Open material'}
                        </button>
                        {watchUrl && (
                          <a
                            href={watchUrl}
                            target="_blank"
                            rel="noreferrer"
                            className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50"
                          >
                            Watch on YouTube
                          </a>
                        )}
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
            </div>
          ))}
        </div>
      )}

      <dialog
        ref={reader}
        className="lesson-reader"
        aria-labelledby="material-title"
        onClose={() => {
          setSelectedItem(null);
          if (searchParams.get('resource_id')) {
            const next = new URLSearchParams(searchParams);
            next.delete('resource_id');
            setSearchParams(next);
          }
        }}
      >
        {selectedItem && (
          <div className="p-5 sm:p-6">
            <div className="flex items-start justify-between gap-4">
              <div>
                <h2 id="material-title" className="text-xl font-bold text-slate-900">
                  {selectedItem.resource.title}
                </h2>
                <p className="mt-1 text-xs text-slate-600">
                  {formatLanguage(selectedItem.resource.language)}
                  {selectedItem.resource.journey_stage
                    ? ` · ${STAGE_META[selectedItem.resource.journey_stage]?.label || selectedItem.resource.journey_stage}`
                    : ''}
                  {selectedItem.resource.road_sign_category
                    ? ` · ${selectedItem.resource.road_sign_category} sign`
                    : ''}
                  {selectedItem.resource.road_sign_code
                    ? ` (${selectedItem.resource.road_sign_code})`
                    : ''}
                </p>
                {(selectedItem.resource.source_publisher || selectedItem.resource.source_url) && (
                  <p className="mt-1 text-xs text-slate-600">
                    Source:{' '}
                    {selectedItem.resource.source_url ? (
                      <a
                        href={selectedItem.resource.source_url}
                        target="_blank"
                        rel="noreferrer"
                        className="font-medium text-blue-700 underline"
                      >
                        {selectedItem.resource.source_publisher || selectedItem.resource.source_url}
                      </a>
                    ) : (
                      selectedItem.resource.source_publisher
                    )}
                  </p>
                )}
              </div>
              <button
                type="button"
                onClick={() => reader.current.close()}
                className="rounded-lg border border-slate-300 px-3 py-1 text-sm hover:bg-slate-50"
              >
                Close
              </button>
            </div>

            {selectedItem.resource.youtube_video_id && (
              <div className="mt-4 space-y-2">
                <div className="aspect-video w-full overflow-hidden rounded-lg bg-slate-900">
                  <iframe
                    className="h-full w-full"
                    src={`https://www.youtube-nocookie.com/embed/${selectedItem.resource.youtube_video_id}`}
                    title={selectedItem.resource.title}
                    allowFullScreen
                  />
                </div>
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-600">
                  <span>Having trouble playing the embedded video?</span>
                  <a
                    href={youtubeWatchUrl(selectedItem.resource)}
                    target="_blank"
                    rel="noreferrer"
                    className="font-semibold text-blue-700 underline hover:text-blue-900"
                  >
                    Watch on YouTube
                  </a>
                </div>
              </div>
            )}

            {selectedItem.resource.content_body && (
              <div className="mt-4 whitespace-pre-wrap rounded-lg bg-slate-50 p-4 text-sm leading-relaxed text-slate-800">
                {selectedItem.resource.content_body}
              </div>
            )}
          </div>
        )}
      </dialog>
    </section>
  );
}
