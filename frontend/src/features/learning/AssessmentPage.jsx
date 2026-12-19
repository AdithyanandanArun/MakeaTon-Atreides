/* Present road-sign quizzes, timed practice exams, LL mock tests, server-graded explanations and weak topics. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext.jsx';
import {
  createExam,
  createQuestion,
  getExamAttempt,
  getStudentRecommendedResources,
  getStudentTheoryProgress,
  listExams,
  listQuestions,
  listStudentAttempts,
  startExamAttempt,
  submitExamAttempt,
} from './learningApi.js';

const AUTHOR_ROLES = new Set(['instructor', 'manager', 'technical_staff', 'admin', 'administrator']);

const EXAM_TYPE_LABELS = {
  road_sign_quiz: 'Road-Sign Quiz',
  practice_exam: 'Practice Exam',
  ll_mock_test: "Learner's Licence Mock Test",
};

function formatSeconds(totalSeconds) {
  const clamped = Math.max(0, totalSeconds);
  const mins = String(Math.floor(clamped / 60)).padStart(2, '0');
  const secs = String(clamped % 60).padStart(2, '0');
  return `${mins}:${secs}`;
}

export function AssessmentPage() {
  const { user } = useAuth();
  const isStaff = Boolean(user && AUTHOR_ROLES.has(user.role));

  const [tab, setTab] = useState(isStaff ? 'author' : 'take');
  const [studentIdInput, setStudentIdInput] = useState(user?.studentId || '');
  const [activeStudentId, setActiveStudentId] = useState(user?.studentId || '');
  const [examTypeFilter, setExamTypeFilter] = useState('');

  const [exams, setExams] = useState([]);
  const [attempts, setAttempts] = useState([]);
  const [theoryProgress, setTheoryProgress] = useState(null);
  const [recommendedResources, setRecommendedResources] = useState([]);
  const [activeAttempt, setActiveAttempt] = useState(null);
  const [selectedAnswers, setSelectedAnswers] = useState({});
  const [secondsLeft, setSecondsLeft] = useState(null);
  const [gradedResult, setGradedResult] = useState(null);

  const [questions, setQuestions] = useState([]);
  const [qForm, setQForm] = useState({
    question_type: 'mcq',
    prompt: '',
    opt0: '',
    opt1: '',
    opt2: '',
    opt3: '',
    correct_option_index: 0,
    explanation: '',
    topic: 'road_signs',
    vehicle_category: 'both',
    difficulty: 'medium',
    road_sign_code: '',
  });
  const [examForm, setExamForm] = useState({
    title: '',
    description: '',
    exam_type: 'll_mock_test',
    vehicle_category: 'both',
    time_limit_minutes: 15,
    pass_score_pct: 60,
    question_ids: [],
  });

  const [statusMsg, setStatusMsg] = useState('');
  const [errorMsg, setErrorMsg] = useState('');
  const submittingRef = useRef(false);

  useEffect(() => {
    if (user?.studentId) {
      setStudentIdInput(user.studentId);
      setActiveStudentId(user.studentId);
    }
  }, [user]);

  const loadTakeData = useCallback(async () => {
    if (!user) return;
    setErrorMsg('');
    try {
      const examPage = await listExams({ exam_type: examTypeFilter, page_size: 50 });
      setExams(examPage.items);
      if (activeStudentId) {
        const [attemptPage, progress, recs] = await Promise.all([
          listStudentAttempts(activeStudentId, { page_size: 20 }),
          getStudentTheoryProgress(activeStudentId),
          getStudentRecommendedResources(activeStudentId, 8),
        ]);
        setAttempts(attemptPage.items);
        setTheoryProgress(progress);
        setRecommendedResources(recs);
      }
    } catch (err) {
      setErrorMsg(err.message || 'Could not load quizzes and exams.');
    }
  }, [user, examTypeFilter, activeStudentId]);

  const loadQuestionBank = useCallback(async () => {
    if (!isStaff) return;
    try {
      const qPage = await listQuestions({ page_size: 100 });
      setQuestions(qPage.items);
    } catch (err) {
      setErrorMsg(err.message || 'Could not load question bank.');
    }
  }, [isStaff]);

  useEffect(() => {
    loadTakeData();
  }, [loadTakeData]);

  useEffect(() => {
    if (tab === 'author' && isStaff) {
      loadQuestionBank();
    }
  }, [tab, isStaff, loadQuestionBank]);

  const handleSubmitAttempt = useCallback(async () => {
    if (!activeAttempt || submittingRef.current) return;
    submittingRef.current = true;
    setErrorMsg('');
    try {
      const answers = activeAttempt.questions.map((q) => ({
        question_id: q.question_id,
        selected_option_index:
          selectedAnswers[q.question_id] !== undefined ? selectedAnswers[q.question_id] : null,
      }));
      const result = await submitExamAttempt(activeAttempt.attempt_id, answers);
      setActiveAttempt(null);
      setSecondsLeft(null);
      setGradedResult(result);
      await loadTakeData();
    } catch (err) {
      setErrorMsg(err.message || 'Could not submit exam attempt.');
    } finally {
      submittingRef.current = false;
    }
  }, [activeAttempt, selectedAnswers, loadTakeData]);

  useEffect(() => {
    if (!activeAttempt) return undefined;
    const updateTimer = () => {
      const remaining = Math.ceil((new Date(activeAttempt.expires_at).getTime() - Date.now()) / 1000);
      setSecondsLeft(remaining);
      if (remaining <= 0) {
        handleSubmitAttempt();
      }
    };
    updateTimer();
    const id = window.setInterval(updateTimer, 1000);
    return () => window.clearInterval(id);
  }, [activeAttempt, handleSubmitAttempt]);

  async function handleStartExam(examId) {
    setErrorMsg('');
    setGradedResult(null);
    try {
      const started = await startExamAttempt(examId, activeStudentId || undefined);
      setActiveAttempt(started);
      setSelectedAnswers({});
    } catch (err) {
      setErrorMsg(err.message || 'Could not start exam attempt.');
    }
  }

  async function handleInspectAttempt(attemptId) {
    setErrorMsg('');
    try {
      const detail = await getExamAttempt(attemptId);
      if (detail.review) {
        setActiveAttempt(null);
        setGradedResult(detail);
      } else {
        setGradedResult(null);
        setActiveAttempt(detail);
      }
    } catch (err) {
      setErrorMsg(err.message || 'Could not load attempt review.');
    }
  }

  async function handleCreateQuestion(event) {
    event.preventDefault();
    setErrorMsg('');
    setStatusMsg('');
    const options = [qForm.opt0, qForm.opt1, qForm.opt2, qForm.opt3].map((o) => o.trim()).filter(Boolean);
    try {
      await createQuestion({
        question_type: qForm.question_type,
        prompt: qForm.prompt,
        options,
        correct_option_index: Number(qForm.correct_option_index),
        explanation: qForm.explanation,
        topic: qForm.topic,
        vehicle_category: qForm.vehicle_category,
        difficulty: qForm.difficulty,
        road_sign_code: qForm.question_type === 'road_sign' ? qForm.road_sign_code || null : null,
      });
      setStatusMsg('Question added to bank.');
      setQForm((prev) => ({ ...prev, prompt: '', opt0: '', opt1: '', opt2: '', opt3: '', explanation: '', road_sign_code: '' }));
      await loadQuestionBank();
    } catch (err) {
      setErrorMsg(err.message || 'Could not create question.');
    }
  }

  async function handleCreateExam(event) {
    event.preventDefault();
    setErrorMsg('');
    setStatusMsg('');
    try {
      const created = await createExam({
        ...examForm,
        time_limit_minutes: Number(examForm.time_limit_minutes) || 15,
        pass_score_pct: Number(examForm.pass_score_pct) || 60,
      });
      setStatusMsg(`Created exam "${created.title}".`);
      setExamForm((prev) => ({ ...prev, title: '', description: '', question_ids: [] }));
      await loadTakeData();
    } catch (err) {
      setErrorMsg(err.message || 'Could not create exam.');
    }
  }

  function toggleQuestionSelection(qid) {
    setExamForm((prev) => {
      const exists = prev.question_ids.includes(qid);
      return {
        ...prev,
        question_ids: exists
          ? prev.question_ids.filter((id) => id !== qid)
          : [...prev.question_ids, qid],
      };
    });
  }


  return (
    <section className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1>Exams</h1>
          <p className="subtitle">Explore quizzes, practice exams and learner’s licence mock tests.</p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setTab('take')}
            className={`rounded-lg px-3 py-1.5 text-sm font-medium ${
              tab === 'take' ? 'bg-blue-700 text-white' : 'border border-slate-300 bg-white text-slate-700'
            }`}
          >
            Exams &amp; Progress
          </button>
          {isStaff && (
            <button
              type="button"
              onClick={() => setTab('author')}
              className={`rounded-lg px-3 py-1.5 text-sm font-medium ${
                tab === 'author' ? 'bg-blue-700 text-white' : 'border border-slate-300 bg-white text-slate-700'
              }`}
            >
              Question Bank &amp; Builder
            </button>
          )}
        </div>
      </div>

      {statusMsg && <p role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-emerald-900">{statusMsg}</p>}
      {errorMsg && <p role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-rose-900">{errorMsg}</p>}

      {tab === 'take' ? (
        <div className="space-y-8">
          {isStaff && (
            <form
              className="flex flex-wrap items-center gap-2"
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
                Load Student Progress
              </button>
            </form>
          )}

          {theoryProgress && (
            <div className="space-y-4 rounded-xl border border-slate-200 bg-white p-6">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-xl font-semibold">Theory Preparation Summary</h2>
                <span
                  className={`rounded-full px-3 py-1 text-xs font-semibold ${
                    theoryProgress.ll_theory_ready
                      ? 'bg-emerald-100 text-emerald-800'
                      : 'bg-amber-100 text-amber-800'
                  }`}
                >
                  {theoryProgress.ll_theory_ready ? 'LL Theory Ready' : 'Needs More Mock Practice'}
                </span>
              </div>

              <div className="grid gap-4 sm:grid-cols-4">
                <div className="rounded-lg bg-slate-50 p-3">
                  <p className="text-xs uppercase text-slate-500">Graded Attempts</p>
                  <p className="mt-1 text-2xl font-bold">{theoryProgress.graded_attempts}</p>
                </div>
                <div className="rounded-lg bg-slate-50 p-3">
                  <p className="text-xs uppercase text-slate-500">Average Score</p>
                  <p className="mt-1 text-2xl font-bold text-blue-700">{theoryProgress.average_score_pct}%</p>
                </div>
                <div className="rounded-lg bg-slate-50 p-3">
                  <p className="text-xs uppercase text-slate-500">Best Mock Test</p>
                  <p className="mt-1 text-2xl font-bold text-emerald-700">
                    {theoryProgress.best_mock_test_score_pct !== null
                      ? `${theoryProgress.best_mock_test_score_pct}%`
                      : '—'}
                  </p>
                </div>
                <div className="rounded-lg bg-slate-50 p-3">
                  <p className="text-xs uppercase text-slate-500">Weak Topics</p>
                  <p className="mt-1 text-2xl font-bold text-rose-700">{theoryProgress.weak_topics.length}</p>
                </div>
              </div>

              {theoryProgress.weak_topics.length > 0 && (
                <div className="space-y-3">
                  <div>
                    <p className="text-sm font-medium text-slate-700">Focus Topics (&lt; 70% accuracy)</p>
                    <div className="mt-2 flex flex-wrap gap-2">
                      {theoryProgress.weak_topics.map((wt) => (
                        <Link
                          key={wt.topic}
                          to={`/learning?topic=${encodeURIComponent(wt.topic)}`}
                          className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-1 text-xs font-medium text-rose-800 hover:bg-rose-100"
                        >
                          {wt.topic.replaceAll('_', ' ')}: {wt.accuracy_pct}% ({wt.correct_count}/{wt.total_answered}) → Study
                        </Link>
                      ))}
                    </div>
                  </div>

                  {recommendedResources.length > 0 && (
                    <div className="rounded-lg border border-blue-100 bg-blue-50/40 p-4">
                      <p className="text-sm font-semibold text-slate-900">
                        Recommended Study Materials for Your Weak Topics
                      </p>
                      <ul className="mt-2 space-y-2 text-sm">
                        {recommendedResources.map((rec) => (
                          <li
                            key={rec.resource.id}
                            className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2"
                          >
                            <div>
                              <span className="font-medium text-slate-900">{rec.resource.title}</span>
                              <span className="ml-2 text-xs text-slate-500">
                                {rec.topic.replaceAll('_', ' ')} ({rec.topic_accuracy_pct}%) ·{' '}
                                {rec.resource.resource_type.replaceAll('_', ' ')}
                                {rec.resource.source_publisher ? ` · ${rec.resource.source_publisher}` : ''}
                              </span>
                            </div>
                            <div className="flex flex-wrap items-center gap-2 text-xs font-medium">
                              <Link
                                to={`/learning?topic=${encodeURIComponent(rec.topic)}&resource_id=${encodeURIComponent(rec.resource.id)}`}
                                className="rounded-lg bg-blue-700 px-2.5 py-1 text-white hover:bg-blue-800"
                              >
                                Open in Learning Centre
                              </Link>
                              {rec.resource.youtube_url && (
                                <a
                                  href={rec.resource.youtube_url}
                                  target="_blank"
                                  rel="noreferrer"
                                  className="rounded-lg border border-slate-300 px-2.5 py-1 text-slate-700 hover:bg-slate-50"
                                >
                                  Watch on YouTube
                                </a>
                              )}
                            </div>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {activeAttempt && (
            <div className="space-y-5 rounded-xl border-2 border-blue-300 bg-white p-6">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 pb-4">
                <div>
                  <h2 className="text-xl font-bold text-slate-900">{activeAttempt.exam_title}</h2>
                  <p className="text-sm text-slate-600">
                    Pass mark: {activeAttempt.pass_score_pct}% · {activeAttempt.total_questions} questions
                  </p>
                </div>
                <div
                  className={`rounded-lg px-4 py-2 font-mono text-lg font-bold ${
                    secondsLeft !== null && secondsLeft <= 60
                      ? 'bg-rose-100 text-rose-800'
                      : 'bg-blue-50 text-blue-800'
                  }`}
                >
                  Time Left: {secondsLeft !== null ? formatSeconds(secondsLeft) : '--:--'}
                </div>
              </div>

              <div className="space-y-4">
                {activeAttempt.questions.map((q) => (
                  <fieldset key={q.question_id} className="rounded-lg border border-slate-200 p-4">
                    <legend className="px-1 text-sm font-semibold text-slate-900">
                      Q{q.position}. {q.prompt}
                    </legend>
                    <p className="mt-1 text-xs text-slate-500">
                      Topic: {q.topic}
                      {q.road_sign_code ? ` · Road Sign ${q.road_sign_code}` : ''}
                    </p>
                    <div className="mt-3 space-y-2">
                      {q.options.map((opt, idx) => (
                        <label
                          key={idx}
                          className="flex cursor-pointer items-center gap-2 rounded-lg border border-slate-200 px-3 py-2 text-sm hover:bg-slate-50"
                        >
                          <input
                            type="radio"
                            name={`q-${q.question_id}`}
                            checked={selectedAnswers[q.question_id] === idx}
                            onChange={() =>
                              setSelectedAnswers((prev) => ({ ...prev, [q.question_id]: idx }))
                            }
                          />
                          <span>{opt}</span>
                        </label>
                      ))}
                    </div>
                  </fieldset>
                ))}
              </div>

              <button
                type="button"
                onClick={handleSubmitAttempt}
                className="rounded-lg bg-emerald-700 px-5 py-2.5 font-semibold text-white hover:bg-emerald-800"
              >
                Submit for Server Grading
              </button>
            </div>
          )}

          {gradedResult && (
            <div className="space-y-5 rounded-xl border border-slate-200 bg-white p-6">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 pb-4">
                <div>
                  <h2 className="text-xl font-bold text-slate-900">
                    Result: {gradedResult.exam_title}
                  </h2>
                  <p className="text-sm text-slate-600">
                    Score: <strong>{gradedResult.score_pct}%</strong> ({gradedResult.correct_count}/
                    {gradedResult.total_questions}) · Status: {gradedResult.status}
                  </p>
                </div>
                <span
                  className={`rounded-full px-3 py-1 text-sm font-semibold ${
                    gradedResult.passed
                      ? 'bg-emerald-100 text-emerald-800'
                      : 'bg-rose-100 text-rose-800'
                  }`}
                >
                  {gradedResult.passed ? 'PASSED' : 'NOT PASSED'}
                </span>
              </div>

              <div className="space-y-3">
                {gradedResult.review.map((item) => (
                  <div
                    key={item.question_id}
                    className={`rounded-lg border p-4 ${
                      item.is_correct
                        ? 'border-emerald-200 bg-emerald-50/50'
                        : 'border-rose-200 bg-rose-50/50'
                    }`}
                  >
                    <p className="font-medium text-slate-900">
                      Q{item.position}. {item.prompt}
                    </p>
                    <p className="mt-1 text-sm text-slate-700">
                      Your answer:{' '}
                      <strong>
                        {item.selected_option_index !== null
                          ? item.options[item.selected_option_index]
                          : 'Unanswered'}
                      </strong>{' '}
                      · Correct answer: <strong>{item.options[item.correct_option_index]}</strong>
                    </p>
                    <p className="mt-2 text-sm text-slate-600">
                      <strong>Explanation:</strong> {item.explanation}
                    </p>
                  </div>
                ))}
              </div>
            </div>
          )}

          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="text-xl font-semibold">Available Quizzes &amp; Mock Tests</h2>
              <select
                aria-label="Filter exam type"
                className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm"
                value={examTypeFilter}
                onChange={(e) => setExamTypeFilter(e.target.value)}
              >
                <option value="">All exam types</option>
                <option value="road_sign_quiz">Road-Sign Quiz</option>
                <option value="practice_exam">Practice Exam</option>
                <option value="ll_mock_test">LL Mock Test</option>
              </select>
            </div>

            {exams.length === 0 ? (
              <p className="rounded-xl border border-slate-200 bg-white p-5 text-slate-500">
                No exams published yet.
              </p>
            ) : (
              <div className="grid gap-4 md:grid-cols-2">
                {exams.map((exam) => (
                  <article key={exam.id} className="rounded-xl border border-slate-200 bg-white p-5">
                    <span className="rounded bg-blue-50 px-2.5 py-0.5 text-xs font-semibold text-blue-700">
                      {EXAM_TYPE_LABELS[exam.exam_type] || exam.exam_type}
                    </span>
                    <h3 className="mt-2 text-lg font-semibold text-slate-900">{exam.title}</h3>
                    {exam.description && <p className="mt-1 text-sm text-slate-600">{exam.description}</p>}
                    <p className="mt-2 text-xs text-slate-500">
                      {exam.question_count} questions · {exam.time_limit_minutes} min · Pass {exam.pass_score_pct}%
                    </p>
                    <button
                      type="button"
                      disabled={Boolean(activeAttempt)}
                      onClick={() => handleStartExam(exam.id)}
                      className="mt-4 rounded-lg bg-blue-700 px-4 py-2 text-sm font-medium text-white hover:bg-blue-800 disabled:opacity-50"
                    >
                      Start Timed Attempt
                    </button>
                  </article>
                ))}
              </div>
            )}
          </div>

          {attempts.length > 0 && (
            <div className="rounded-xl border border-slate-200 bg-white p-6">
              <h2 className="text-xl font-semibold">Attempt History</h2>
              <ul className="mt-4 divide-y divide-slate-200">
                {attempts.map((a) => (
                  <li key={a.attempt_id} className="flex flex-wrap items-center justify-between gap-3 py-3 text-sm">
                    <div>
                      <span className="font-medium text-slate-900">{a.exam_title}</span>
                      <span className="ml-2 text-slate-500">
                        {a.score_pct}% ({a.correct_count}/{a.total_questions}) · {a.status}
                      </span>
                    </div>
                    <button
                      type="button"
                      onClick={() => handleInspectAttempt(a.attempt_id)}
                      className="rounded-lg border border-slate-300 px-3 py-1 text-xs font-medium hover:bg-slate-50"
                    >
                      {a.status === 'in_progress' ? 'Resume' : 'View Explanations'}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      ) : (
        <div className="grid gap-6 lg:grid-cols-2">
          <form onSubmit={handleCreateQuestion} className="space-y-4 rounded-xl border border-slate-200 bg-white p-6">
            <h2 className="text-xl font-semibold">Add Question to Bank</h2>
            <div className="grid gap-3 sm:grid-cols-3">
              <select
                className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
                value={qForm.question_type}
                onChange={(e) => setQForm({ ...qForm, question_type: e.target.value })}
              >
                <option value="mcq">Multiple Choice</option>
                <option value="road_sign">Road Sign</option>
              </select>
              <input
                required
                className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
                placeholder="Topic (e.g. road_signs)"
                value={qForm.topic}
                onChange={(e) => setQForm({ ...qForm, topic: e.target.value })}
              />
              <select
                className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
                value={qForm.difficulty}
                onChange={(e) => setQForm({ ...qForm, difficulty: e.target.value })}
              >
                <option value="easy">Easy</option>
                <option value="medium">Medium</option>
                <option value="hard">Hard</option>
              </select>
            </div>

            {qForm.question_type === 'road_sign' && (
              <input
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                placeholder="Road Sign Code (e.g. M-01)"
                value={qForm.road_sign_code}
                onChange={(e) => setQForm({ ...qForm, road_sign_code: e.target.value })}
              />
            )}

            <textarea
              required
              rows={2}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              placeholder="Question prompt…"
              value={qForm.prompt}
              onChange={(e) => setQForm({ ...qForm, prompt: e.target.value })}
            />

            <div className="grid gap-2 sm:grid-cols-2">
              {['opt0', 'opt1', 'opt2', 'opt3'].map((key, idx) => (
                <input
                  key={key}
                  required={idx < 2}
                  className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  placeholder={`Option ${idx + 1}`}
                  value={qForm[key]}
                  onChange={(e) => setQForm({ ...qForm, [key]: e.target.value })}
                />
              ))}
            </div>

            <label className="block text-sm font-medium text-slate-700">
              Correct Option Index (0–3)
              <input
                type="number"
                min={0}
                max={3}
                className="mt-1 w-28 rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
                value={qForm.correct_option_index}
                onChange={(e) => setQForm({ ...qForm, correct_option_index: e.target.value })}
              />
            </label>

            <textarea
              required
              rows={2}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              placeholder="Explanation shown after submission…"
              value={qForm.explanation}
              onChange={(e) => setQForm({ ...qForm, explanation: e.target.value })}
            />

            <button
              type="submit"
              className="rounded-lg bg-blue-700 px-4 py-2 text-sm font-medium text-white hover:bg-blue-800"
            >
              Save Question
            </button>
          </form>

          <form onSubmit={handleCreateExam} className="space-y-4 rounded-xl border border-slate-200 bg-white p-6">
            <h2 className="text-xl font-semibold">Build Timed Exam / Mock Test</h2>
            <input
              required
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              placeholder="Exam title (e.g. LL Mock Test #1)"
              value={examForm.title}
              onChange={(e) => setExamForm({ ...examForm, title: e.target.value })}
            />
            <div className="grid gap-3 sm:grid-cols-3">
              <select
                className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
                value={examForm.exam_type}
                onChange={(e) => setExamForm({ ...examForm, exam_type: e.target.value })}
              >
                <option value="road_sign_quiz">Road-Sign Quiz</option>
                <option value="practice_exam">Practice Exam</option>
                <option value="ll_mock_test">LL Mock Test</option>
              </select>
              <input
                type="number"
                min={1}
                max={180}
                className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
                placeholder="Minutes"
                value={examForm.time_limit_minutes}
                onChange={(e) => setExamForm({ ...examForm, time_limit_minutes: e.target.value })}
              />
              <input
                type="number"
                min={1}
                max={100}
                className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
                placeholder="Pass %"
                value={examForm.pass_score_pct}
                onChange={(e) => setExamForm({ ...examForm, pass_score_pct: e.target.value })}
              />
            </div>

            <div className="max-h-60 space-y-2 overflow-y-auto rounded-lg border border-slate-200 p-3">
              <p className="text-xs font-semibold uppercase text-slate-500">
                Select Questions ({examForm.question_ids.length} selected)
              </p>
              {questions.map((q) => (
                <label key={q.id} className="flex cursor-pointer items-start gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={examForm.question_ids.includes(q.id)}
                    onChange={() => toggleQuestionSelection(q.id)}
                  />
                  <span>
                    <strong>[{q.topic}]</strong> {q.prompt}
                  </span>
                </label>
              ))}
            </div>

            <button
              type="submit"
              disabled={examForm.question_ids.length === 0}
              className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
            >
              Publish Exam
            </button>
          </form>
        </div>
      )}
    </section>
  );
}
