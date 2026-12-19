/* One route tree for registration, operations and learning. */
import { useEffect, useState } from 'react';
import { apiRequest } from '../api/client.js';
import { SignInPage } from '../features/auth/SignInPage.jsx';
import { StudentSignupPage } from '../features/auth/StudentSignupPage.jsx';
import { AccountPage } from '../features/auth/AccountPage.jsx';
import { AccountAdministrationPage } from '../features/auth/AccountAdministrationPage.jsx';
import { NavLink, Outlet, Route, Routes } from 'react-router-dom';

import { EnrolmentPage } from '../features/students/EnrolmentPage.jsx';
import { StudentRecordsPage } from '../features/students/StudentRecordsPage.jsx';

import { StudentDocumentsPage } from '../features/documents/StudentDocumentsPage.jsx';
import { DocumentReviewPage } from '../features/documents/DocumentReviewPage.jsx';

import { LicenceApplicationsPage } from '../features/licensing/LicenceApplicationsPage.jsx';
import { RtoApplicationsPage } from '../features/licensing/RtoApplicationsPage.jsx';

import { AuditLogPage } from '../features/audit/AuditLogPage.jsx';

import { useAuth } from '../context/AuthContext.jsx';
import { LessonAssessmentPage } from '../features/assessments/LessonAssessmentPage.jsx';
import { InstructorDashboardPage } from '../features/dashboard/InstructorDashboardPage.jsx';
import { StudentDashboardPage } from '../features/dashboard/StudentDashboardPage.jsx';
import { StudentProgressReportPage } from '../features/dashboard/StudentProgressReportPage.jsx';
import { AssessmentPage } from '../features/learning/AssessmentPage.jsx';
import { LearningCentrePage } from '../features/learning/LearningCentrePage.jsx';
import { ResourceAdminPage } from '../features/learning/ResourceAdminPage.jsx';
import { NotificationCentrePage } from '../features/notifications/NotificationCentrePage.jsx';
import { InstructorTimetablePage } from '../features/scheduling/InstructorTimetablePage.jsx';

import { Operations } from './Operations.jsx';

function Layout() {
  const { user } = useAuth();
  const student = user?.role === 'student';
  const instructor = ['instructor', 'manager', 'admin'].includes(user?.role);
  return <div className="min-h-screen">
    <header className="border-b border-slate-200 bg-white px-6 py-5">
      <nav aria-label="Main navigation" className="mx-auto flex max-w-5xl flex-wrap items-center gap-6">
        <span className="mr-auto text-xl font-bold">FirstGear</span>
        {!user && <NavLink to="/" end>Overview</NavLink>}
        {student && <NavLink to="/dashboard/student">My progress</NavLink>}
        {instructor && <NavLink to="/dashboard/instructor">Instructor dashboard</NavLink>}
        {user && <>
          <NavLink to="/operations">Operations</NavLink>
          <NavLink to={student ? '/learning' : '/learning/manage'}>Learning</NavLink>
          <NavLink to="/learning/exams">Exams</NavLink>
          <NavLink to="/assessments">Skills</NavLink>
          <NavLink to="/notifications">Notifications</NavLink>
        </>}
        <NavLink to="/account">Account</NavLink>
      </nav>
    </header>
    <main className="mx-auto max-w-5xl px-6 py-12"><Outlet /></main>
  </div>;
}

function Overview() {
  return <section aria-labelledby="overview-title">
    <h1 id="overview-title" className="text-4xl font-bold">Welcome to FirstGear</h1>
    <p className="mt-5 max-w-2xl text-lg text-slate-600">One connected journey from first enquiry to driving licence.</p>
    <NavLink className="mt-8 inline-block rounded bg-blue-700 px-4 py-2 text-white" to="/account">Go to your account</NavLink>
  </section>;
}

function ProjectStatus() {
  const [status, setStatus] = useState('Checking database connection…');

  useEffect(() => {
    const controller = new AbortController();
    apiRequest('/health/db', { signal: controller.signal })
      .then(() => setStatus('API and database connected.'))
      .catch(error => {
        if (!controller.signal.aborted) {
          setStatus(error.status === 503 ? 'Database unavailable.' : 'Connection check failed.');
        }
      });
    return () => controller.abort();
  }, []);

  return <section>
    <h1 className="text-3xl font-bold">Project status</h1>
    <p role="status" className="mt-5">{status}</p>
  </section>;
}

export function AppRoutes() {
  return <Routes><Route element={<Layout />}>
    <Route index element={<Overview />} /><Route path="project" element={<ProjectStatus />} />
    <Route path="sign-in" element={<SignInPage />} />
    <Route path="sign-up" element={<StudentSignupPage />} />
    <Route path="account" element={<AccountPage />} />
    <Route path="accounts" element={<AccountAdministrationPage />} />
    <Route path="enrolment" element={<EnrolmentPage />} />
    <Route path="students" element={<StudentRecordsPage />} />
    <Route path="documents" element={<StudentDocumentsPage />} />
    <Route path="students/:studentId/documents" element={<DocumentReviewPage />} />
    <Route path="licensing" element={<LicenceApplicationsPage />} />
    <Route path="students/:studentId/licensing" element={<RtoApplicationsPage />} />
    <Route path="audit" element={<AuditLogPage />} />
    <Route path="operations" element={<Operations />} />
    <Route path="dashboard/student" element={<StudentDashboardPage />} />
    <Route path="dashboard/instructor" element={<InstructorDashboardPage />} />
    <Route path="instructor/timetable" element={<InstructorTimetablePage />} />
    <Route path="learning" element={<LearningCentrePage />} />
    <Route path="learning/exams" element={<AssessmentPage />} />
    <Route path="assessments" element={<LessonAssessmentPage />} />
    <Route path="progress-report" element={<StudentProgressReportPage />} />
    <Route path="learning/manage" element={<ResourceAdminPage />} />
    <Route path="notifications" element={<NotificationCentrePage />} />
    <Route path="*" element={<section><h1 className="text-3xl font-bold">Page not found</h1><p className="mt-4">Use the navigation to return to the overview.</p></section>} />
  </Route></Routes>;
}
