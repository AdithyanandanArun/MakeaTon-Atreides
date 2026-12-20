/* One route tree for registration, operations and learning. */
import { lazy, Suspense, useEffect, useState } from 'react';
import { apiRequest } from '../api/client.js';
import { SignInPage } from '../features/auth/SignInPage.jsx';
import { ChangeTemporaryPasswordPage } from '../features/auth/ChangeTemporaryPasswordPage.jsx';
import { StudentSignupPage } from '../features/auth/StudentSignupPage.jsx';
import { OwnerRegistrationPage } from '../features/auth/OwnerRegistrationPage.jsx';
import { ForgotPasswordPage, ResetPasswordPage } from '../features/auth/PasswordRecoveryPage.jsx';
import { AccountPage } from '../features/auth/AccountPage.jsx';
import { AccountAdministrationPage } from '../features/auth/AccountAdministrationPage.jsx';
import { homeFor } from "./home";
import { Navigate, Route, Routes } from 'react-router-dom';

import { EnrolmentPage } from '../features/students/EnrolmentPage.jsx';
import { CourseChoicesPage } from '../features/students/CourseChoicesPage.jsx';
import { StudentRecordsPage } from '../features/students/StudentRecordsPage.jsx';

import { StudentDocumentsPage } from '../features/documents/StudentDocumentsPage.jsx';
import { DocumentReviewPage } from '../features/documents/DocumentReviewPage.jsx';

import { LicenceApplicationsPage } from '../features/licensing/LicenceApplicationsPage.jsx';
import { RtoApplicationsPage } from '../features/licensing/RtoApplicationsPage.jsx';

import { AuditLogPage } from '../features/audit/AuditLogPage.jsx';

import { useAuth } from '../context/AuthContext.jsx';
import { SettingsPage, BookingSetupPage } from '../features/auth/SettingsPage.jsx';
import { Layout } from './Navigation.jsx';
import { LessonAssessmentPage } from '../features/assessments/LessonAssessmentPage.jsx';
import { InstructorDashboardPage } from '../features/dashboard/InstructorDashboardPage.jsx';
import { StudentDashboardPage } from '../features/dashboard/StudentDashboardPage.jsx';
import { StudentProgressReportPage } from '../features/dashboard/StudentProgressReportPage.jsx';
import { AssessmentPage } from '../features/learning/AssessmentPage.jsx';
import { LearningCentrePage } from '../features/learning/LearningCentrePage.jsx';
import { ResourceAdminPage } from '../features/learning/ResourceAdminPage.jsx';
import { NotificationCentrePage } from '../features/notifications/NotificationCentrePage.jsx';
import { InstructorTimetablePage } from '../features/scheduling/InstructorTimetablePage.jsx';

import Family, {Activate} from './Family';
import {Rto} from './Training';
import Calls from './Calls';
import Garage from './Garage';
import Finance from './Finance';
import { SchoolSetup } from './SchoolSetup';
const Operations = lazy(() => import('./Operations.jsx'));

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
  const { user } = useAuth();
  const role=user?.role;
  const office=['manager','admin','technical_staff'].includes(role);
  const denied=<Navigate replace to="/home"/>;
  return <Routes><Route element={<Layout />}>
    <Route index element={<Navigate replace to={homeFor(user?.role)} />} />
    <Route path="home" element={<Navigate replace to={homeFor(user?.role)} />} /><Route path="project" element={<ProjectStatus />} />
    <Route path="activate" element={<Activate/>}/>
    <Route path="family" element={role!=='instructor'?<Family/>:denied}/>
    <Route path="garage" element={office || role==='instructor'?<Garage/>:denied}/>
    <Route path="finance" element={['manager','admin'].includes(role)?<Finance/>:denied}/>
    <Route path="school-setup" element={role === 'admin' ? <SchoolSetup /> : denied} />
    <Route path="rto" element={office?<Rto/>:denied}/>
    <Route path="calls" element={role!=='parent'?<Calls/>:denied}/>
    <Route path="sign-in" element={<SignInPage />} />
    <Route path="change-password" element={<ChangeTemporaryPasswordPage />} />
    <Route path="sign-up" element={<StudentSignupPage />} />
    <Route path="setup-owner" element={<OwnerRegistrationPage />} />
    <Route path="forgot-password" element={<ForgotPasswordPage />} />
    <Route path="reset-password" element={<ResetPasswordPage />} />
    <Route path="account" element={<AccountPage />} />
    <Route path="accounts" element={role === 'admin' ? <AccountAdministrationPage /> : denied} />
    <Route path="enrolment" element={<EnrolmentPage />} />
    <Route path="choose-course" element={role === 'student' ? <CourseChoicesPage /> : denied} />
    <Route path="students" element={<StudentRecordsPage />} />
    <Route path="documents" element={<StudentDocumentsPage />} />
    <Route path="students/:studentId/documents" element={<DocumentReviewPage />} />
    <Route path="licensing" element={<LicenceApplicationsPage />} />
    <Route path="students/:studentId/licensing" element={<RtoApplicationsPage />} />
    <Route path="audit" element={<AuditLogPage />} />
    <Route path="operations" element={role==="parent"?denied:<Suspense fallback={<p role="status">Loading operations…</p>}><Operations /></Suspense>} />
    <Route path="dashboard/student" element={<StudentDashboardPage />} />
    <Route path="dashboard/instructor" element={<InstructorDashboardPage />} />
    <Route path="instructor/timetable" element={<InstructorTimetablePage />} />
    <Route path="learning" element={<LearningCentrePage />} />
    <Route path="learning/exams" element={<AssessmentPage />} />
    <Route path="assessments" element={<LessonAssessmentPage />} />
    <Route path="progress-report" element={<StudentProgressReportPage />} />
    <Route path="learning/manage" element={<ResourceAdminPage />} />
    <Route path="settings" element={<SettingsPage user={user} />} />
    <Route path="settings/booking-setup" element={user?.role === 'student' ? <BookingSetupPage /> : <SettingsPage user={user} />} />
    <Route path="settings/notifications" element={<NotificationCentrePage />} />
    <Route path="notifications" element={<NotificationCentrePage />} />
    <Route path="*" element={<section><h1 className="text-3xl font-bold">Page not found</h1><p className="mt-4">Use the navigation to return to the overview.</p></section>} />
  </Route></Routes>;
}
