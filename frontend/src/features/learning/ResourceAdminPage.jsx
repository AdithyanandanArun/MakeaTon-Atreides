/* Let authorized staff author YouTube, PDF, theory, traffic-rule and road-sign resources and assign them. */
import { useCallback, useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext.jsx';
import {
  archiveResource,
  createAssignment,
  createResource,
  deleteAssignment,
  listAssignments,
  listResources,
  syncEnrolment,
  uploadResourcePdf,
} from './learningApi.js';

const AUTHOR_ROLES = new Set(['instructor', 'manager', 'technical_staff', 'admin']);

const RESOURCE_TYPES = [
  { value: 'youtube', label: 'YouTube Video' },
  { value: 'pdf', label: 'PDF Document' },
  { value: 'theory_lesson', label: 'Theory Lesson' },
  { value: 'traffic_rule', label: 'Traffic Rule' },
  { value: 'road_sign', label: 'Road Sign' },
];

const VEHICLE_CATEGORIES = [
  { value: 'both', label: '2W & 4W (Both)' },
  { value: 'two_wheeler', label: 'Two-Wheeler' },
  { value: 'four_wheeler', label: 'Four-Wheeler' },
];

export function ResourceAdminPage() {
  const { token, user } = useAuth();
  const [searchParams] = useSearchParams();
  const prefilledStudent = searchParams.get('student_id') || '';
  const [resources, setResources] = useState([]);
  const [assignments, setAssignments] = useState([]);
  const [typeFilter, setTypeFilter] = useState('');
  const [search, setSearch] = useState('');
  const [statusMsg, setStatusMsg] = useState('');
  const [errorMsg, setErrorMsg] = useState('');
  const [loading, setLoading] = useState(false);

  const [form, setForm] = useState({
    title: '',
    description: '',
    resource_type: 'theory_lesson',
    vehicle_category: 'both',
    topic: 'road_signs',
    youtube_url: '',
    content_body: '',
    road_sign_code: '',
    road_sign_category: 'mandatory',
    estimated_minutes: 10,
  });
  const [pdfFile, setPdfFile] = useState(null);

  const [assignForm, setAssignForm] = useState({
    resource_id: '',
    target_type: prefilledStudent ? 'student' : 'course',
    student_id: prefilledStudent,
    course_id: '',
    due_at: '',
    notes: '',
  });

  const [enrolForm, setEnrolForm] = useState({
    student_id: '',
    course_id: '',
    vehicle_category: 'both',
  });

  const isAuthorized = Boolean(user && AUTHOR_ROLES.has(user.role));

  const loadData = useCallback(async () => {
    if (!token || !isAuthorized) return;
    setLoading(true);
    setErrorMsg('');
    try {
      const [resPage, assignPage] = await Promise.all([
        listResources(token, { resource_type: typeFilter, search, page_size: 50 }),
        listAssignments(token, { page_size: 50 }),
      ]);
      setResources(resPage.items);
      setAssignments(assignPage.items);
      if (resPage.items.length > 0 && !assignForm.resource_id) {
        setAssignForm((prev) => ({ ...prev, resource_id: resPage.items[0].id }));
      }
    } catch (err) {
      setErrorMsg(err.message || 'Could not load learning resources.');
    } finally {
      setLoading(false);
    }
  }, [token, isAuthorized, typeFilter, search, assignForm.resource_id]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  async function handleCreateResource(event) {
    event.preventDefault();
    setErrorMsg('');
    setStatusMsg('');
    try {
      const payload = {
        title: form.title,
        description: form.description,
        resource_type: form.resource_type,
        vehicle_category: form.vehicle_category,
        topic: form.topic,
        estimated_minutes: Number(form.estimated_minutes) || 10,
        youtube_url: form.resource_type === 'youtube' ? form.youtube_url : null,
        content_body: ['theory_lesson', 'traffic_rule', 'road_sign'].includes(form.resource_type)
          ? form.content_body
          : form.content_body || null,
        road_sign_code: form.resource_type === 'road_sign' ? form.road_sign_code || null : null,
        road_sign_category: form.resource_type === 'road_sign' ? form.road_sign_category || null : null,
      };
      const created = await createResource(token, payload);
      if (form.resource_type === 'pdf' && pdfFile) {
        await uploadResourcePdf(token, created.id, pdfFile);
      }
      setStatusMsg(`Created "${created.title}".`);
      setForm((prev) => ({ ...prev, title: '', description: '', youtube_url: '', content_body: '', road_sign_code: '' }));
      setPdfFile(null);
      await loadData();
    } catch (err) {
      setErrorMsg(err.message || 'Failed to create resource.');
    }
  }

  async function handleAssign(event) {
    event.preventDefault();
    setErrorMsg('');
    setStatusMsg('');
    try {
      const payload = {
        resource_id: assignForm.resource_id,
        target_type: assignForm.target_type,
        student_id: assignForm.target_type === 'student' ? assignForm.student_id : null,
        course_id: assignForm.target_type === 'course' ? assignForm.course_id : null,
        due_at: assignForm.due_at ? new Date(assignForm.due_at).toISOString() : null,
        notes: assignForm.notes || null,
      };
      await createAssignment(token, payload);
      setStatusMsg('Assignment created.');
      setAssignForm((prev) => ({ ...prev, student_id: '', course_id: '', notes: '' }));
      await loadData();
    } catch (err) {
      setErrorMsg(err.message || 'Could not assign resource.');
    }
  }

  async function handleEnrol(event) {
    event.preventDefault();
    setErrorMsg('');
    setStatusMsg('');
    try {
      await syncEnrolment(token, { ...enrolForm, status: 'active' });
      setStatusMsg(`Linked student ${enrolForm.student_id} to course ${enrolForm.course_id}.`);
      setEnrolForm({ student_id: '', course_id: '', vehicle_category: 'both' });
    } catch (err) {
      setErrorMsg(err.message || 'Could not sync course enrolment.');
    }
  }

  async function handleArchive(resourceId) {
    setErrorMsg('');
    try {
      await archiveResource(token, resourceId);
      setStatusMsg('Resource archived.');
      await loadData();
    } catch (err) {
      setErrorMsg(err.message || 'Could not archive resource.');
    }
  }

  async function handleDeleteAssignment(assignmentId) {
    setErrorMsg('');
    try {
      await deleteAssignment(token, assignmentId);
      setStatusMsg('Assignment removed.');
      await loadData();
    } catch (err) {
      setErrorMsg(err.message || 'Could not remove assignment.');
    }
  }

  if (!token || !isAuthorized) {
    return (
      <section className="rounded-xl border border-amber-200 bg-amber-50 p-6">
        <h1 className="text-2xl font-bold text-slate-900">Resource &amp; Assignment Manager</h1>
        <p className="mt-2 text-slate-700">
          Sign in with an <strong>instructor</strong>, <strong>manager</strong>,{' '}
          <strong>technical_staff</strong>, or <strong>admin</strong> session token to author and assign learning materials.
        </p>
      </section>
    );
  }

  const resourceTitles = Object.fromEntries(resources.map((r) => [r.id, r.title]));

  return (
    <section className="space-y-8">
      <div>
        <p className="text-sm font-semibold uppercase tracking-widest text-blue-700">Staff Learning Management</p>
        <h1 className="mt-1 text-3xl font-bold text-slate-900">Manage Learning Resources &amp; Assignments</h1>
        <p className="mt-2 text-slate-600">
          Author YouTube videos, PDFs, theory lessons, traffic rules, and road signs, then assign them to students or courses without duplicate tracking.
        </p>
      </div>

      {statusMsg && <p role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-emerald-900">{statusMsg}</p>}
      {errorMsg && <p role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-rose-900">{errorMsg}</p>}

      <div className="grid gap-6 lg:grid-cols-2">
        <form onSubmit={handleCreateResource} className="space-y-4 rounded-xl border border-slate-200 bg-white p-6">
          <h2 className="text-xl font-semibold">Create Learning Resource</h2>
          <div className="grid gap-4 sm:grid-cols-2">
            <label className="block text-sm font-medium text-slate-700">
              Type
              <select
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                value={form.resource_type}
                onChange={(e) => setForm({ ...form, resource_type: e.target.value })}
              >
                {RESOURCE_TYPES.map((t) => (
                  <option key={t.value} value={t.value}>{t.label}</option>
                ))}
              </select>
            </label>
            <label className="block text-sm font-medium text-slate-700">
              Vehicle Category
              <select
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                value={form.vehicle_category}
                onChange={(e) => setForm({ ...form, vehicle_category: e.target.value })}
              >
                {VEHICLE_CATEGORIES.map((c) => (
                  <option key={c.value} value={c.value}>{c.label}</option>
                ))}
              </select>
            </label>
          </div>

          <label className="block text-sm font-medium text-slate-700">
            Title
            <input
              required
              minLength={2}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
              value={form.title}
              onChange={(e) => setForm({ ...form, title: e.target.value })}
              placeholder="e.g. Mandatory Road Signs Guide"
            />
          </label>

          <div className="grid gap-4 sm:grid-cols-2">
            <label className="block text-sm font-medium text-slate-700">
              Topic
              <input
                required
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                value={form.topic}
                onChange={(e) => setForm({ ...form, topic: e.target.value })}
                placeholder="road_signs"
              />
            </label>
            <label className="block text-sm font-medium text-slate-700">
              Estimated Minutes
              <input
                type="number"
                min={1}
                max={300}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                value={form.estimated_minutes}
                onChange={(e) => setForm({ ...form, estimated_minutes: e.target.value })}
              />
            </label>
          </div>

          <label className="block text-sm font-medium text-slate-700">
            Description
            <input
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
              value={form.description}
              onChange={(e) => setForm({ ...form, description: e.target.value })}
              placeholder="Short summary for students"
            />
          </label>

          {form.resource_type === 'youtube' && (
            <label className="block text-sm font-medium text-slate-700">
              YouTube URL
              <input
                required
                type="url"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                value={form.youtube_url}
                onChange={(e) => setForm({ ...form, youtube_url: e.target.value })}
                placeholder="https://www.youtube.com/watch?v=..."
              />
            </label>
          )}

          {form.resource_type === 'pdf' && (
            <label className="block text-sm font-medium text-slate-700">
              PDF File (up to 15 MB)
              <input
                type="file"
                accept="application/pdf,.pdf"
                className="mt-1 block w-full text-sm text-slate-600"
                onChange={(e) => setPdfFile(e.target.files?.[0] || null)}
              />
            </label>
          )}

          {form.resource_type === 'road_sign' && (
            <div className="grid gap-4 sm:grid-cols-2">
              <label className="block text-sm font-medium text-slate-700">
                Sign Code
                <input
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                  value={form.road_sign_code}
                  onChange={(e) => setForm({ ...form, road_sign_code: e.target.value })}
                  placeholder="M-01"
                />
              </label>
              <label className="block text-sm font-medium text-slate-700">
                Sign Category
                <select
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                  value={form.road_sign_category}
                  onChange={(e) => setForm({ ...form, road_sign_category: e.target.value })}
                >
                  <option value="mandatory">Mandatory</option>
                  <option value="cautionary">Cautionary</option>
                  <option value="informatory">Informatory</option>
                </select>
              </label>
            </div>
          )}

          {['theory_lesson', 'traffic_rule', 'road_sign'].includes(form.resource_type) && (
            <label className="block text-sm font-medium text-slate-700">
              Lesson / Rule Content
              <textarea
                required
                rows={4}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                value={form.content_body}
                onChange={(e) => setForm({ ...form, content_body: e.target.value })}
                placeholder="Write the full study explanation or traffic rule..."
              />
            </label>
          )}

          <button
            type="submit"
            className="rounded-lg bg-blue-700 px-4 py-2 font-medium text-white hover:bg-blue-800"
          >
            Save Resource
          </button>
        </form>

        <div className="space-y-6">
          <form onSubmit={handleAssign} className="space-y-4 rounded-xl border border-slate-200 bg-white p-6">
            <h2 className="text-xl font-semibold">Assign Resource</h2>
            <label className="block text-sm font-medium text-slate-700">
              Resource
              <select
                required
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                value={assignForm.resource_id}
                onChange={(e) => setAssignForm({ ...assignForm, resource_id: e.target.value })}
              >
                <option value="">Select a resource…</option>
                {resources.map((r) => (
                  <option key={r.id} value={r.id}>{r.title} ({r.resource_type})</option>
                ))}
              </select>
            </label>

            <div className="grid gap-4 sm:grid-cols-2">
              <label className="block text-sm font-medium text-slate-700">
                Assign To
                <select
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                  value={assignForm.target_type}
                  onChange={(e) => setAssignForm({ ...assignForm, target_type: e.target.value })}
                >
                  <option value="course">Entire Course</option>
                  <option value="student">Individual Student</option>
                </select>
              </label>

              {assignForm.target_type === 'course' ? (
                <label className="block text-sm font-medium text-slate-700">
                  Course ID
                  <input
                    required
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                    value={assignForm.course_id}
                    onChange={(e) => setAssignForm({ ...assignForm, course_id: e.target.value })}
                    placeholder="course-lmv-101"
                  />
                </label>
              ) : (
                <label className="block text-sm font-medium text-slate-700">
                  Student ID
                  <input
                    required
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                    value={assignForm.student_id}
                    onChange={(e) => setAssignForm({ ...assignForm, student_id: e.target.value })}
                    placeholder="stu-1"
                  />
                </label>
              )}
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <label className="block text-sm font-medium text-slate-700">
                Due Date (optional)
                <input
                  type="datetime-local"
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                  value={assignForm.due_at}
                  onChange={(e) => setAssignForm({ ...assignForm, due_at: e.target.value })}
                />
              </label>
              <label className="block text-sm font-medium text-slate-700">
                Notes (optional)
                <input
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                  value={assignForm.notes}
                  onChange={(e) => setAssignForm({ ...assignForm, notes: e.target.value })}
                  placeholder="Complete before practical slot"
                />
              </label>
            </div>

            <button
              type="submit"
              className="rounded-lg bg-slate-900 px-4 py-2 font-medium text-white hover:bg-slate-800"
            >
              Assign Material
            </button>
          </form>

          <form onSubmit={handleEnrol} className="space-y-4 rounded-xl border border-slate-200 bg-white p-6">
            <h2 className="text-lg font-semibold">Link Student to Course Enrolment</h2>
            <p className="text-sm text-slate-600">
              Used until registration &amp; course sync hooks automatically mirror enrolments.
            </p>
            <div className="grid gap-3 sm:grid-cols-3">
              <input
                required
                className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
                placeholder="Student ID"
                value={enrolForm.student_id}
                onChange={(e) => setEnrolForm({ ...enrolForm, student_id: e.target.value })}
              />
              <input
                required
                className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
                placeholder="Course ID"
                value={enrolForm.course_id}
                onChange={(e) => setEnrolForm({ ...enrolForm, course_id: e.target.value })}
              />
              <button
                type="submit"
                className="rounded-lg border border-slate-300 bg-slate-100 px-3 py-2 text-sm font-medium hover:bg-slate-200"
              >
                Link Enrolment
              </button>
            </div>
          </form>
        </div>
      </div>

      <div className="rounded-xl border border-slate-200 bg-white p-6">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <h2 className="text-xl font-semibold">Resource Library ({resources.length})</h2>
          <div className="flex flex-wrap gap-3">
            <select
              aria-label="Filter by resource type"
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
              value={typeFilter}
              onChange={(e) => setTypeFilter(e.target.value)}
            >
              <option value="">All types</option>
              {RESOURCE_TYPES.map((t) => (
                <option key={t.value} value={t.value}>{t.label}</option>
              ))}
            </select>
            <input
              aria-label="Search resources"
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
              placeholder="Search title or topic…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
        </div>

        {loading ? (
          <p className="mt-4 text-slate-500">Loading library…</p>
        ) : resources.length === 0 ? (
          <p className="mt-4 text-slate-500">No resources found. Create one above to get started.</p>
        ) : (
          <ul className="mt-4 divide-y divide-slate-200">
            {resources.map((res) => (
              <li key={res.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <div>
                  <p className="font-medium text-slate-900">
                    {res.title}{' '}
                    <span className="ml-2 rounded bg-slate-100 px-2 py-0.5 text-xs uppercase text-slate-700">
                      {res.resource_type.replace('_', ' ')}
                    </span>
                    <span className="ml-2 rounded bg-blue-50 px-2 py-0.5 text-xs text-blue-700">
                      {res.vehicle_category}
                    </span>
                  </p>
                  <p className="text-sm text-slate-600">
                    Topic: {res.topic} · {res.estimated_minutes} min
                    {res.has_pdf ? ` · PDF: ${res.pdf_filename}` : ''}
                    {res.road_sign_code ? ` · Sign ${res.road_sign_code}` : ''}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => handleArchive(res.id)}
                  className="rounded-lg border border-rose-200 px-3 py-1 text-sm text-rose-700 hover:bg-rose-50"
                >
                  Archive
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="rounded-xl border border-slate-200 bg-white p-6">
        <h2 className="text-xl font-semibold">Active Assignments ({assignments.length})</h2>
        {assignments.length === 0 ? (
          <p className="mt-3 text-slate-500">No assignments yet.</p>
        ) : (
          <ul className="mt-4 divide-y divide-slate-200">
            {assignments.map((a) => (
              <li key={a.id} className="flex flex-wrap items-center justify-between gap-3 py-3 text-sm">
                <div>
                  <span className="font-medium text-slate-900">
                    {resourceTitles[a.resource_id] || a.resource_id}
                  </span>{' '}
                  →{' '}
                  <span className="rounded bg-slate-100 px-2 py-0.5 font-mono text-xs">
                    {a.target_type === 'course' ? `Course: ${a.course_id}` : `Student: ${a.student_id}`}
                  </span>
                  {a.due_at && (
                    <span className="ml-2 text-slate-500">
                      Due {new Date(a.due_at).toLocaleDateString()}
                    </span>
                  )}
                </div>
                <button
                  type="button"
                  onClick={() => handleDeleteAssignment(a.id)}
                  className="text-rose-700 hover:underline"
                >
                  Remove
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
