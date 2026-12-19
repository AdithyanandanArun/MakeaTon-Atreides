/* Define shared layout, navigation and feature routes for FirstGear. */
import { useEffect, useState } from 'react';
import { NavLink, Outlet, Route, Routes } from 'react-router-dom';
import { apiRequest } from '../api/client.js';
import { useAuth } from '../context/AuthContext.jsx';
import { LessonAssessmentPage } from '../features/assessments/LessonAssessmentPage.jsx';
import { InstructorDashboardPage } from '../features/dashboard/InstructorDashboardPage.jsx';
import { StudentDashboardPage } from '../features/dashboard/StudentDashboardPage.jsx';
import { StudentProgressReportPage } from '../features/dashboard/StudentProgressReportPage.jsx';
import { AssessmentPage } from '../features/learning/AssessmentPage.jsx';
import { LearningCentrePage } from '../features/learning/LearningCentrePage.jsx';
import { ResourceAdminPage } from '../features/learning/ResourceAdminPage.jsx';
import { NotificationCentrePage } from '../features/notifications/NotificationCentrePage.jsx';
import { getUnreadCount } from '../features/notifications/notificationsApi.js';
import { InstructorTimetablePage } from '../features/scheduling/InstructorTimetablePage.jsx';

function SessionTokenBar() {
  const { token, user, setToken, clearToken } = useAuth();
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState(token);

  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => {
          setDraft(token);
          setOpen((v) => !v);
        }}
        className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50"
      >
        {user ? `${user.fullName} (${user.role})` : 'Set Session Token'}
      </button>

      {open && (
        <div className="absolute right-0 z-20 mt-2 w-80 rounded-xl border border-slate-200 bg-white p-4 shadow-lg">
          <p className="text-xs font-semibold uppercase text-slate-500">Bearer JWT Session</p>
          <p className="mt-1 text-xs text-slate-600">
            Paste a signed FirstGear JWT until the Sign-In screen (Issue #2) is merged.
          </p>
          <textarea
            rows={3}
            className="mt-2 w-full rounded-lg border border-slate-300 p-2 font-mono text-xs"
            placeholder="eyJhbGciOiJIUzI1NiIs..."
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
          />
          <div className="mt-2 flex justify-end gap-2">
            {token && (
              <button
                type="button"
                onClick={() => {
                  clearToken();
                  setDraft('');
                  setOpen(false);
                }}
                className="rounded-lg border border-slate-300 px-2.5 py-1 text-xs text-slate-700 hover:bg-slate-50"
              >
                Clear
              </button>
            )}
            <button
              type="button"
              onClick={() => {
                setToken(draft);
                setOpen(false);
              }}
              className="rounded-lg bg-blue-700 px-3 py-1 text-xs font-medium text-white hover:bg-blue-800"
            >
              Apply
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

function Layout() {
  const { token, user } = useAuth();
  const [unreadCount, setUnreadCount] = useState(0);

  useEffect(() => {
    if (!token || !user) {
      setUnreadCount(0);
      return;
    }
    let active = true;
    getUnreadCount(token)
      .then((res) => {
        if (active) setUnreadCount(res.unread_count || 0);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [token, user]);

  const navClass = ({ isActive }) =>
    isActive ? 'font-semibold text-blue-700' : 'text-slate-700 hover:text-blue-700';

  return (
    <div className="min-h-screen">
      <header className="border-b border-slate-200 bg-white px-6 py-4">
        <nav aria-label="Main navigation" className="mx-auto flex max-w-6xl flex-wrap items-center gap-5">
          <span className="mr-auto text-xl font-bold text-slate-900">FirstGear</span>
          <NavLink to="/" end className={navClass}>Overview</NavLink>
          <NavLink to="/dashboard/student" className={navClass}>Student Dashboard</NavLink>
          <NavLink to="/dashboard/instructor" className={navClass}>Instructor Dashboard</NavLink>
          <NavLink to="/learning" className={navClass}>Learning Centre</NavLink>
          <NavLink to="/learning/exams" className={navClass}>Quizzes &amp; Exams</NavLink>
          <NavLink to="/assessments" className={navClass}>Skill Assessments</NavLink>
          <NavLink to="/progress-report" className={navClass}>Progress Report</NavLink>
          <NavLink to="/learning/manage" className={navClass}>Manage Resources</NavLink>
          <NavLink to="/notifications" className={navClass}>
            Notifications{unreadCount > 0 ? ` (${unreadCount})` : ''}
          </NavLink>
          <NavLink to="/project" className={navClass}>Project status</NavLink>
          <SessionTokenBar />
        </nav>
      </header>
      <main className="mx-auto max-w-6xl px-6 py-10">
        <Outlet />
      </main>
    </div>
  );
}

function Overview() {
  return (
    <section aria-labelledby="overview-title">
      <p className="mb-3 text-sm font-semibold uppercase tracking-widest text-blue-700">Driving school management</p>
      <h1 id="overview-title" className="text-4xl font-bold">Welcome to FirstGear</h1>
      <p className="mt-5 max-w-2xl text-lg text-slate-600">
        One connected journey from first enquiry to driving licence.
      </p>
      <div className="mt-10 rounded-xl border border-slate-200 bg-white p-6">
        <h2 className="text-xl font-semibold">Learning &amp; Progress Track</h2>
        <p className="mt-3 text-slate-600">
          Explore the Learning Centre and Staff Resource Manager from the navigation bar above.
        </p>
      </div>
    </section>
  );
}

function ProjectStatus() {
  const [status, setStatus] = useState('Checking database connection…');

  useEffect(() => {
    const controller = new AbortController();
    apiRequest('/health/db', { signal: controller.signal })
      .then(() => setStatus('API and database connected.'))
      .catch((error) => {
        if (!controller.signal.aborted) {
          setStatus(error.status === 503 ? 'Database unavailable.' : 'Connection check failed.');
        }
      });
    return () => controller.abort();
  }, []);

  return (
    <section>
      <h1 className="text-3xl font-bold">Project status</h1>
      <p role="status" className="mt-5">{status}</p>
    </section>
  );
}

export function AppRoutes() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Overview />} />
        <Route path="dashboard/student" element={<StudentDashboardPage />} />
        <Route path="dashboard/instructor" element={<InstructorDashboardPage />} />
        <Route path="instructor/timetable" element={<InstructorTimetablePage />} />
        <Route path="learning" element={<LearningCentrePage />} />
        <Route path="learning/exams" element={<AssessmentPage />} />
        <Route path="assessments" element={<LessonAssessmentPage />} />
        <Route path="progress-report" element={<StudentProgressReportPage />} />
        <Route path="learning/manage" element={<ResourceAdminPage />} />
        <Route path="notifications" element={<NotificationCentrePage />} />
        <Route path="project" element={<ProjectStatus />} />
        <Route
          path="*"
          element={
            <section>
              <h1 className="text-3xl font-bold">Page not found</h1>
              <p className="mt-4">Use the navigation to return to the overview.</p>
            </section>
          }
        />
      </Route>
    </Routes>
  );
}
