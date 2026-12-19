import { ReconnectForm } from './ReconnectForm';
/* Record 2W/4W practical skill ratings, cross-instructor handover feedback and separate driving readiness. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { apiRequest } from '../../api/client.js';
import { getMyInstructorDashboard } from '../dashboard/dashboardApi.js';
import { useAuth } from '../../context/AuthContext.jsx';
import {
  createLessonAssessment,
  getStudentDrivingReadiness,
  getStudentPracticalMastery,
  listSkillRubrics,
  listStudentLessonAssessments,
  recordDrivingReadinessDecision,
} from './assessmentsApi.js';


// Session storage is confined to this tab and is never sent to the service worker.
const draftPrefix = 'firstgear-assessment-draft:';
function draftKey(user, student, booking, kind) {
  return [draftPrefix + encodeURIComponent(user), student, booking, kind].map(String).join(':');
}
function readDraft(key) {
  try {
    const value = JSON.parse(sessionStorage.getItem(key));
    if (value && Date.now() - value.savedAt < 24 * 60 * 60 * 1000) return value.data;
    sessionStorage.removeItem(key);
  } catch { /* Storage may be unavailable. */ }
  return null;
}
function writeDraft(key, data) {
  try { sessionStorage.setItem(key, JSON.stringify({ savedAt: Date.now(), data })); return true; }
  catch { return false; }
}
function removeDraft(key) { try { sessionStorage.removeItem(key); } catch { /* unavailable */ } }

function DraftFields({ user, student, item, kind, onSubmit }) {
  const key = draftKey(user.userId, student, item.lesson_id, kind);
  const defaults = kind === 'feedback' ? { feedback: item.feedback || '', next_lesson_focus: item.next_lesson_focus || '' } : { note: '' };
  const [values, setValues] = useState(() => readDraft(key) || defaults);
  const [storageError, setStorageError] = useState(false);
  const [busy, setBusy] = useState(false);
  const [uncertain, setUncertain] = useState(() => Boolean(readDraft(key + ':pending')));
  const lock = useRef(false);
  function change(event) {
    const next = { ...values, [event.target.name]: event.target.value };
    setValues(next);
    setStorageError(!writeDraft(key, next));
  }
  async function submit(event) {
    event.preventDefault();
    if (lock.current || uncertain) return;
    lock.current = true; setBusy(true);
    try { const result = await onSubmit(values, item); if (result === true) { removeDraft(key); if (kind === 'handoff') setValues(defaults); } else if (result === 'uncertain') { writeDraft(key + ':pending', true); setUncertain(true); } }
    finally { lock.current = false; setBusy(false); }
  }
  return <ReconnectForm owner={user.userId} scope={key} className="auth-form mt-3" onSubmit={submit}>
    {kind === 'feedback' ? <><label>Feedback<textarea name="feedback" value={values.feedback} onChange={change} required minLength={3} maxLength={4000} rows={3} /></label><label>Next lesson focus<input name="next_lesson_focus" value={values.next_lesson_focus} onChange={change} maxLength={2000} /></label></> : <label>Private handoff for the next instructor<textarea name="note" value={values.note} onChange={change} required minLength={3} maxLength={2000} /></label>}
    <p>{storageError ? 'Draft could not be stored in this tab.' : 'Draft stays in this tab for up to 24 hours; save offline to send on reconnect.'}</p>
    {uncertain && <p role="alert">The last save may have succeeded. Check the latest record before trying again. <button type="button" onClick={() => { removeDraft(key + ':pending'); setUncertain(false); }}>I checked the latest record</button></p>}
    <button type="button" onClick={() => { removeDraft(key); setValues(defaults); }}>Discard draft</button>
    <button disabled={busy || uncertain}>{busy ? 'Saving…' : kind === 'feedback' ? 'Save feedback' : 'Save private handoff'}</button>
  </ReconnectForm>;
}

const ASSESSOR_ROLES = new Set(['instructor', 'manager', 'admin']);

const READINESS_BADGE = {
  ready_for_test: 'bg-emerald-100 text-emerald-800',
  in_review: 'bg-blue-100 text-blue-800',
  deferred: 'bg-amber-100 text-amber-800',
  not_ready: 'bg-slate-100 text-slate-700',
};

export function LessonAssessmentPage({ studentId, onSaved } = {}) {
  const { user } = useAuth();
  const [searchParams] = useSearchParams();
  const isAssessor = Boolean(user && ASSESSOR_ROLES.has(user.role));
  useEffect(() => {
    try { for (const key of Object.keys(sessionStorage)) if (key.startsWith(draftPrefix)) readDraft(key); } catch { /* Storage may be disabled. */ }
  }, [user?.userId]);

  const initialStudent = studentId || searchParams.get('student_id') || user?.studentId || '';
  const initialLesson = searchParams.get('lesson_id') || '';
  const initialCategory =
    searchParams.get('vehicle_category') === 'two_wheeler' ? 'two_wheeler' : 'four_wheeler';

  const [studentIdInput, setStudentIdInput] = useState(initialStudent);
  const [activeStudentId, setActiveStudentId] = useState(initialStudent);
  const [vehicleCategory, setVehicleCategory] = useState(initialCategory);

  const [rubrics, setRubrics] = useState([]);
  const [mastery, setMastery] = useState(null);
  const [coaching, setCoaching] = useState(null);
  const [readiness, setReadiness] = useState(null);
  const [history, setHistory] = useState([]);
  const [handoffs, setHandoffs] = useState([]);
  const [completedBookings, setCompletedBookings] = useState([]);
  const [assignedStudents, setAssignedStudents] = useState([]);

  useEffect(() => {
    if (studentId || user.role !== 'instructor') return;
    let active = true;
    getMyInstructorDashboard().then(data => {
      if (active) setAssignedStudents(data.assigned_students);
    }).catch(err => { if (active) setErrorMsg(err.message); });
    return () => { active = false; };
  }, [studentId, user.role]);

  useEffect(() => {
    setCompletedBookings([]);
    if (!isAssessor || !activeStudentId) return;
    const controller = new AbortController();
    const query = new URLSearchParams({
      status: 'completed', kind: 'practical', student_id: activeStudentId, category: vehicleCategory, limit: 200,
    });
    apiRequest('/api/v1/scheduling/bookings?' + query, { signal: controller.signal })
      .then(setCompletedBookings)
      .catch(err => { if (!controller.signal.aborted) setErrorMsg(err.message); });
    return () => controller.abort();
  }, [activeStudentId, isAssessor, vehicleCategory]);

  const initialDraft = initialLesson && initialStudent && user?.userId ? readDraft(draftKey(user.userId, initialStudent, initialLesson, 'checklist')) : null;
  const [lessonForm, setLessonForm] = useState(initialDraft?.form || {
    lesson_id: initialLesson,
    objectives: '',
    weaknessesText: '',
    feedback: '',
    next_lesson_focus: '',
    test_recommendation: 'needs_more_practice',
  });
  const [scores, setScores] = useState(initialDraft?.scores || {});
  const [saving, setSaving] = useState(false);
  const [draftError, setDraftError] = useState(false);
  const [uncertainKey, setUncertainKey] = useState(() => { const key = initialLesson && initialStudent && user?.userId && draftKey(user.userId, initialStudent, initialLesson, 'checklist'); return key && readDraft(key + ':pending') ? key : ''; });
  const saveLock = useRef(false);
  const currentDraftKey = lessonForm.lesson_id && user?.userId && activeStudentId ? draftKey(user.userId, activeStudentId, lessonForm.lesson_id, 'checklist') : null;
  function updateLesson(next) {
    setLessonForm(next);
    if (next.lesson_id) setDraftError(!writeDraft(draftKey(user.userId, activeStudentId, next.lesson_id, 'checklist'), { form: next, scores }));
  }
  function selectLesson(id) {
    const key = id && draftKey(user.userId, activeStudentId, id, 'checklist');
    setUncertainKey(key && readDraft(key + ':pending') ? key : '');
    const saved = id && readDraft(draftKey(user.userId, activeStudentId, id, 'checklist'));
    setLessonForm(saved?.form || { lesson_id: id, objectives: '', weaknessesText: '', feedback: '', next_lesson_focus: '', test_recommendation: 'needs_more_practice' });
    setScores(saved?.scores || {});
  }

  const [readinessForm, setReadinessForm] = useState({
    status: 'ready_for_test',
    rationale: '',
  });

  const [statusMsg, setStatusMsg] = useState('');
  const [errorMsg, setErrorMsg] = useState('');

  useEffect(() => {
    if (!searchParams.get('student_id') && user?.studentId) {
      setStudentIdInput(user.studentId);
      setActiveStudentId(user.studentId);
    }
  }, [user, searchParams]);

  const loadData = useCallback(async () => {
    if (!user) return;
    setErrorMsg('');
    try {
      const rubricList = await listSkillRubrics(vehicleCategory);
      setRubrics(rubricList);
      setScores((prev) => {
        const next = {};
        rubricList.forEach((r) => {
          next[r.id] = prev[r.id] || 3;
        });
        return next;
      });

      if (activeStudentId) {
        const [coachingData, masteryData, readinessData, lessonsPage] = await Promise.all([
          apiRequest(`/api/v1/assessments/students/${encodeURIComponent(activeStudentId)}/coaching-progress?vehicle_category=${vehicleCategory}`),
          getStudentPracticalMastery(activeStudentId, vehicleCategory),
          getStudentDrivingReadiness(activeStudentId, vehicleCategory),
          listStudentLessonAssessments(activeStudentId, {
            vehicle_category: vehicleCategory,
            page_size: 20,
          }),
        ]);
        setCoaching(coachingData);
        setMastery(masteryData);
        setReadiness(readinessData);
        setHistory(lessonsPage.items);
        if (isAssessor) {
          setHandoffs(await apiRequest(`/api/v1/assessments/students/${encodeURIComponent(activeStudentId)}/handoffs`));
        }
      }
    } catch (err) {
      setErrorMsg(err.message || 'Could not load practical skill assessments.');
    }
  }, [user, vehicleCategory, activeStudentId, isAssessor]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  async function handleSaveAssessment(event) {
    event.preventDefault();
    if (saveLock.current || uncertainKey) return;
    saveLock.current = true; setSaving(true);
    setErrorMsg('');
    setStatusMsg('');
    try {
      const weaknesses = lessonForm.weaknessesText
        .split(',')
        .map((w) => w.trim())
        .filter(Boolean);
      const skill_ratings = rubrics.map((r) => ({
        rubric_item_id: r.id,
        score: Number(scores[r.id]) || 3,
      }));
      await createLessonAssessment({
        lesson_id: lessonForm.lesson_id,
        lesson_status: 'completed',
        student_id: activeStudentId,
        vehicle_category: vehicleCategory,
        objectives: lessonForm.objectives,
        weaknesses,
        feedback: lessonForm.feedback,
        next_lesson_focus: lessonForm.next_lesson_focus,
        test_recommendation: lessonForm.test_recommendation,
        suggested_objective: coaching?.objective || null,
        override_reason: lessonForm.override_reason || null,
        skill_ratings,
      });
      if (currentDraftKey) removeDraft(currentDraftKey);
      setStatusMsg(`Assessment recorded for completed lesson ${lessonForm.lesson_id}.`);
      setLessonForm({
        lesson_id: '',
        objectives: '',
        weaknessesText: '',
        feedback: '',
        next_lesson_focus: '',
        test_recommendation: 'needs_more_practice',
      });
      await loadData();
      onSaved?.();
    } catch (err) {
      if (err.status === 0 && currentDraftKey) { writeDraft(currentDraftKey + ':pending', true); setUncertainKey(currentDraftKey); }
      setErrorMsg((err.message || 'Could not save lesson assessment.') + (err.status === 0 ? ' Check lesson history before submitting again.' : ''));
    } finally { saveLock.current = false; setSaving(false); }
  }

  async function reviseFeedback(values, item) {
    setErrorMsg('');
    setStatusMsg('');
    try {
      await apiRequest('/api/v1/assessments/lessons/' + encodeURIComponent(item.id) + '/feedback', {
        method: 'PATCH', body: values,
      });
      setStatusMsg('Lesson feedback updated.');
      await loadData();
      onSaved?.();
      return true;
    } catch (err) {
      setErrorMsg(err.message || 'Could not update lesson feedback.');
      return err.status === 0 ? 'uncertain' : false;
    }
  }

  async function saveHandoff(values, item) {
    try {
      await apiRequest(`/api/v1/assessments/lessons/${encodeURIComponent(item.id)}/handoffs`, {
        method: 'POST', body: values,
      });
      setStatusMsg('Private handoff saved.');
      await loadData();
      return true;
    } catch (err) { setErrorMsg((err.message || 'Could not save handoff.') + (err.status === 0 ? ' Check handoffs before submitting again.' : '')); return err.status === 0 ? 'uncertain' : false; }
  }

  async function handleRecordReadiness(event) {
    event.preventDefault();
    setErrorMsg('');
    setStatusMsg('');
    try {
      await recordDrivingReadinessDecision(activeStudentId, {
        vehicle_category: vehicleCategory,
        status: readinessForm.status,
        rationale: readinessForm.rationale,
        source_assessment_id: history[0]?.id || null,
      });
      setStatusMsg(`Updated driving readiness status to ${readinessForm.status.replaceAll('_', ' ')}.`);
      setReadinessForm((prev) => ({ ...prev, rationale: '' }));
      await loadData();
      onSaved?.();
    } catch (err) {
      setErrorMsg(err.message || 'Could not update driving readiness.');
    }
  }


  return (
    <section className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          {studentId ? <h3 className="text-xl font-semibold">Skills and readiness</h3> : <h1>Skills and readiness</h1>}
          <p className="subtitle">Review practical skills and driving test readiness for each vehicle category.</p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Vehicle category"
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
            value={vehicleCategory}
            onChange={(e) => { setVehicleCategory(e.target.value); setLessonForm({ lesson_id: '', objectives: '', weaknessesText: '', feedback: '', next_lesson_focus: '', test_recommendation: 'needs_more_practice' }); setScores({}); setUncertainKey(''); }}
          >
            <option value="four_wheeler">Four-Wheeler (4W)</option>
            <option value="two_wheeler">Two-Wheeler (2W)</option>
          </select>

          {!studentId && user.role === 'instructor' && (
            <select aria-label="Assigned student" className="rounded-lg border border-slate-300 bg-white px-3 py-2"
              value={activeStudentId} onChange={event => {
                setActiveStudentId(event.target.value);
                setLessonForm({ lesson_id: '', objectives: '', weaknessesText: '', feedback: '', next_lesson_focus: '', test_recommendation: 'needs_more_practice' });
                setScores({}); setUncertainKey('');
              }}>
              <option value="">Choose a student</option>
              {assignedStudents.map(student => <option key={student.student_id} value={student.student_id}>
                {student.student_name || 'Student #' + student.student_id}
              </option>)}
            </select>
          )}
          {!studentId && !['student', 'instructor'].includes(user.role) && (
            <form
              className="flex items-center gap-2"
              onSubmit={(e) => {
                e.preventDefault();
                setActiveStudentId(studentIdInput.trim());
                setLessonForm({ lesson_id: '', objectives: '', weaknessesText: '', feedback: '', next_lesson_focus: '', test_recommendation: 'needs_more_practice' }); setScores({}); setUncertainKey('');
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
                Load Student
              </button>
            </form>
          )}
        </div>
      </div>

      {statusMsg && <p role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-emerald-900">{statusMsg}</p>}
      {errorMsg && <p role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-rose-900">{errorMsg}</p>}

      {!activeStudentId ? (
        <p className="rounded-xl border border-slate-200 bg-white p-6 text-slate-600">
          Select a student to review feedback, skills and test readiness.
        </p>
      ) : (
        <>
          {isAssessor && <section className="rounded-xl border border-slate-200 bg-white p-4">
            <h2>Private instructor handoff</h2>
            <p>Visible to assigned instructors and managers, not learners or parents.</p>
            {handoffs.length === 0 && <p>No handoff notes yet.</p>}
            {handoffs.map(note => <p key={note.id} className="desk-item">{new Date(note.created_at).toLocaleString()} · {note.note}</p>)}
          </section>}
          {coaching?.timeline?.length > 0 && <section className="rounded-xl border border-slate-200 bg-white p-4">
            <h2>Practical progress by lesson</h2>
            <p>Average of skills rated in each lesson (out of 5).</p>
            {coaching.timeline.map(point => <div key={point.lesson_id} className="mt-2">
              <span>{new Date(point.lesson_date).toLocaleDateString()} · lesson {point.lesson_id} · {point.average_score}/5</span>
              <progress className="ml-2" value={point.average_score} max="5" aria-label={`Lesson ${point.lesson_id} average score`} />
            </div>)}
          </section>}
          <div className="grid gap-6 lg:grid-cols-2">
            {mastery && (
              <div className="space-y-4 rounded-xl border border-slate-200 bg-white p-6">
                <div className="flex items-center justify-between">
                  <div>
                    <h2 className="text-xl font-semibold">Practical skill mastery</h2>
                    <p className="text-xs text-slate-500">
                      Calculated strictly from {mastery.assessed_lessons_count} completed lesson assessments
                    </p>
                  </div>
                  <span className="text-3xl font-bold text-blue-700">{mastery.overall_mastery_pct}%</span>
                </div>

                <div className="space-y-3">
                  {mastery.skills.map((skill) => (
                    <div key={skill.rubric_item_id}>
                      <div className="flex justify-between text-sm">
                        <span className="font-medium text-slate-800">
                          {skill.rubric_name}
                          {skill.is_weak && (
                            <span className="ml-2 rounded bg-rose-100 px-1.5 py-0.5 text-xs text-rose-800">
                              Needs work
                            </span>
                          )}
                        </span>
                        <span className="text-slate-600">
                          {skill.latest_score !== null ? `${skill.latest_score}/5 (${skill.trend})` : 'Unrated'}
                        </span>
                      </div>
                      <div className="mt-1 h-2 w-full overflow-hidden rounded-full bg-slate-100">
                        <div
                          className={`h-full rounded-full ${skill.is_weak ? 'bg-rose-500' : 'bg-blue-600'}`}
                          style={{ width: `${skill.mastery_pct}%` }}
                        />
                      </div>
                    </div>
                  ))}
                </div>

                {mastery.recurring_weaknesses.length > 0 && (
                  <div className="border-t border-slate-100 pt-3">
                    <p className="text-xs font-semibold uppercase text-slate-500">Recurring weaknesses</p>
                    <div className="mt-2 flex flex-wrap gap-2">
                      {mastery.recurring_weaknesses.map((w) => (
                        <span key={w.weakness} className="rounded bg-amber-50 px-2.5 py-1 text-xs text-amber-900">
                          {w.weakness} ({w.occurrences}x)
                        </span>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}

            {readiness && (
              <div className="space-y-4 rounded-xl border border-slate-200 bg-white p-6">
                <div className="flex items-center justify-between gap-2">
                  <div>
                    <h2 className="text-xl font-semibold">Driving test readiness</h2>
                    <p className="text-xs text-slate-500">
                      Formal approval tracked separately for licensing &amp; operations
                    </p>
                  </div>
                  <span
                    className={`rounded-full px-3 py-1 text-xs font-semibold uppercase ${
                      READINESS_BADGE[readiness.readiness_status] || 'bg-slate-100 text-slate-700'
                    }`}
                  >
                    {readiness.readiness_status.replaceAll('_', ' ')}
                  </span>
                </div>

                <div className="rounded-lg bg-slate-50 p-4 text-sm">
                  <p>
                    <strong>Recommended for RTO Driving Test:</strong>{' '}
                    {readiness.is_recommended_for_driving_test ? 'Yes' : 'Not yet'}
                  </p>
                  <p className="mt-1 text-slate-600">
                    Latest Lesson Signal:{' '}
                    {readiness.latest_lesson_recommendation
                      ? readiness.latest_lesson_recommendation.replaceAll('_', ' ')
                      : 'None yet'}
                  </p>
                  {readiness.latest_decision && (
                    <p className="mt-2 text-slate-700">
                      <strong>Latest Decision ({readiness.latest_decision.recommended_by_name}):</strong>{' '}
                      {readiness.latest_decision.rationale}
                    </p>
                  )}
                </div>

                {isAssessor && (
                  <form onSubmit={handleRecordReadiness} className="space-y-3 border-t border-slate-100 pt-4">
                    <h3 className="text-sm font-semibold text-slate-900">Update driving test readiness</h3>
                    <select
                      className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                      value={readinessForm.status}
                      onChange={(e) => setReadinessForm({ ...readinessForm, status: e.target.value })}
                    >
                      <option value="ready_for_test">Ready for Driving Test</option>
                      <option value="in_review">In review</option>
                      <option value="deferred">Deferred (Needs Additional Practice)</option>
                      <option value="not_ready">Not ready</option>
                    </select>
                    <textarea
                      required
                      rows={2}
                      className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                      placeholder="Rationale for licensing & operations…"
                      value={readinessForm.rationale}
                      onChange={(e) => setReadinessForm({ ...readinessForm, rationale: e.target.value })}
                    />
                    <button
                      type="submit"
                      className="rounded-lg bg-emerald-700 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-800"
                    >
                      Record Readiness Decision
                    </button>
                  </form>
                )}
              </div>
            )}
          </div>

          {isAssessor && (
            <ReconnectForm owner={user.userId} scope={currentDraftKey && currentDraftKey + vehicleCategory} onSubmit={handleSaveAssessment} className="space-y-4 rounded-xl border border-slate-200 bg-white p-6">
              <h2 className="text-xl font-semibold">Record completed lesson assessment</h2><p>{draftError ? "Draft could not be stored in this tab." : "Select a lesson to save a draft in this tab for up to 24 hours. Save offline to send on reconnect."}</p>
              <div className="grid gap-4 sm:grid-cols-2">
                <label className="block text-sm font-medium text-slate-700">
                  Completed lesson
                  <select required aria-label="Completed lesson" className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                    value={lessonForm.lesson_id}
                    onChange={event => selectLesson(event.target.value)}>
                    <option value="">Choose a completed lesson</option>
                    {completedBookings.filter(booking => !history.some(item => item.lesson_id === String(booking.id)))
                      .map(booking => <option key={booking.id} value={booking.id}>
                        #{booking.id} · {new Date(booking.start_at).toLocaleDateString()}
                      </option>)}
                  </select>
                </label>
                <label className="block text-sm font-medium text-slate-700">
                  Lesson Test Recommendation
                  <select
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                    value={lessonForm.test_recommendation}
                    onChange={(e) => updateLesson({ ...lessonForm, test_recommendation: e.target.value })}
                  >
                    <option value="not_ready">Not ready</option>
                    <option value="needs_more_practice">Needs more practice</option>
                    <option value="recommended_for_test">Recommended for Test</option>
                  </select>
                </label>
              </div>

              <div className="grid gap-3 sm:grid-cols-2">
                {rubrics.map((r) => (
                  <label key={r.id} className="flex items-center justify-between gap-3 rounded-lg border border-slate-200 p-3 text-sm">
                    <span className="font-medium text-slate-800">{r.name}</span>
                    <select
                      className="rounded border border-slate-300 px-2 py-1 text-sm"
                      value={scores[r.id] || 3}
                      onChange={(e) => { const next = { ...scores, [r.id]: Number(e.target.value) }; setScores(next); if (currentDraftKey) setDraftError(!writeDraft(currentDraftKey, { form: lessonForm, scores: next })); }}
                    >
                      <option value={1}>1 - Novice</option>
                      <option value={2}>2 - Developing</option>
                      <option value={3}>3 - Competent</option>
                      <option value={4}>4 - Proficient</option>
                      <option value={5}>5 - Mastered</option>
                    </select>
                  </label>
                ))}
              </div>

              {coaching?.latest_theory && <p>Latest theory: {coaching.latest_theory.score_pct}% · {coaching.latest_theory.passed ? 'passed' : 'needs review'} · {new Date(coaching.latest_theory.submitted_at).toLocaleDateString()}</p>}
              {coaching?.objective && <div className="rounded bg-blue-50 p-3">
                <p>Suggested objective{coaching.course_name ? ` · ${coaching.course_name}` : ''}: {coaching.objective}</p>
                <p>Based on {coaching.basis}.</p>
                <button type="button" onClick={() => updateLesson({ ...lessonForm, objectives: coaching.objective, suggested_objective: coaching.objective, override_reason: '' })}>Use suggested objective</button>
              </div>}
              {coaching?.objective && lessonForm.objectives.trim() !== coaching.objective.trim() && <label>Reason for changing the suggested objective
                <textarea required minLength={3} maxLength={2000} value={lessonForm.override_reason || ''} onChange={e => updateLesson({ ...lessonForm, override_reason: e.target.value })} />
              </label>}
              <div className="grid gap-4 sm:grid-cols-2">
                <label className="block text-sm font-medium text-slate-700">
                  Lesson Objectives
                  <textarea
                    required
                    rows={2}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                    placeholder="What was practised in this session…"
                    value={lessonForm.objectives}
                    onChange={(e) => updateLesson({ ...lessonForm, objectives: e.target.value })}
                  />
                </label>
                <label className="block text-sm font-medium text-slate-700">
                  Weaknesses (comma-separated)
                  <textarea
                    rows={2}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                    placeholder="slope rollback, late mirror checks"
                    value={lessonForm.weaknessesText}
                    onChange={(e) => updateLesson({ ...lessonForm, weaknessesText: e.target.value })}
                  />
                </label>
              </div>

              <div className="grid gap-4 sm:grid-cols-2">
                <label className="block text-sm font-medium text-slate-700">
                  Instructor Feedback
                  <textarea
                    required
                    rows={3}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                    placeholder="Detailed observation for student and next instructor…"
                    value={lessonForm.feedback}
                    onChange={(e) => updateLesson({ ...lessonForm, feedback: e.target.value })}
                  />
                </label>
                <label className="block text-sm font-medium text-slate-700">
                  Next Lesson Focus
                  <textarea
                    rows={3}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                    placeholder="Recommended drills for next session…"
                    value={lessonForm.next_lesson_focus}
                    onChange={(e) => updateLesson({ ...lessonForm, next_lesson_focus: e.target.value })}
                  />
                </label>
              </div>

              {currentDraftKey && <button type="button" onClick={() => { removeDraft(currentDraftKey); setLessonForm({ lesson_id: lessonForm.lesson_id, objectives: "", weaknessesText: "", feedback: "", next_lesson_focus: "", test_recommendation: "needs_more_practice" }); setScores({}); }}>Discard draft</button>}
              {uncertainKey && <p role="alert">The last save may have succeeded. Check lesson history before trying again. <button type="button" onClick={() => { removeDraft(uncertainKey + ":pending"); setUncertainKey(""); }}>I checked the latest record</button></p>}
              <button
                type="submit" disabled={saving || Boolean(uncertainKey)}
                className="rounded-lg bg-blue-700 px-5 py-2 font-medium text-white hover:bg-blue-800"
              >
                {saving ? 'Saving…' : 'Save Lesson Assessment'}
              </button>
            </ReconnectForm>
          )}

          <div className="rounded-xl border border-slate-200 bg-white p-6">
            <h2 className="text-xl font-semibold">Prior Assessments &amp; Instructor Handover ({history.length})</h2>
            {history.length === 0 ? (
              <p className="mt-3 text-slate-500">No practical assessments recorded yet for this category.</p>
            ) : (
              <div className="mt-4 space-y-4">
                {history.map((item) => (
                  <article key={item.id} className="rounded-lg border border-slate-200 p-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <p className="font-semibold text-slate-900">
                        Lesson {item.lesson_id} · Instructor: {item.instructor_name || item.instructor_id}
                      </p>
                      <span className="text-xs text-slate-500">
                        {new Date(item.lesson_date).toLocaleDateString()} · Avg {item.lesson_average_score}/5 ·{' '}
                        {item.test_recommendation.replaceAll('_', ' ')}
                      </span>
                    </div>
                    <p className="mt-2 text-sm text-slate-700">
                      <strong>Objectives:</strong> {item.objectives}
                    </p>
                    {item.override_reason && <p><strong>Objective change reason:</strong> {item.override_reason}</p>}
                    <p className="mt-1 text-sm text-slate-700">
                      <strong>Feedback:</strong> {item.feedback}
                    </p>
                    {isAssessor && (user.role !== 'instructor' || item.instructor_id === user.userId) && (
                      <details className="mt-3">
                        <summary className="text-sm font-medium text-blue-700">Edit feedback</summary>
                        <DraftFields key={`${user.userId}:${item.lesson_id}:feedback`} user={user} student={activeStudentId} item={item} kind="feedback" onSubmit={reviseFeedback} />
                      </details>
                    )}
                    {isAssessor && (user.role !== 'instructor' || item.instructor_id === user.userId) && (
                      <DraftFields key={`${user.userId}:${item.lesson_id}:handoff`} user={user} student={activeStudentId} item={item} kind="handoff" onSubmit={saveHandoff} />
                    )}
                    {item.next_lesson_focus && (
                      <p className="mt-1 text-sm text-slate-600">
                        <strong>Next Lesson Focus:</strong> {item.next_lesson_focus}
                      </p>
                    )}
                    {item.weaknesses.length > 0 && (
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        {item.weaknesses.map((w, i) => (
                          <span key={i} className="rounded bg-rose-50 px-2 py-0.5 text-xs text-rose-800">
                            {w}
                          </span>
                        ))}
                      </div>
                    )}
                  </article>
                ))}
              </div>
            )}
          </div>
        </>
      )}
    </section>
  );
}
