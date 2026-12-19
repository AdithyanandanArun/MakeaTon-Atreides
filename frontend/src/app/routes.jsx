/* Define honest scaffold routes; authenticated feature routes follow agreed contracts. */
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

function Layout() {
  return <div className="min-h-screen">
    <header className="border-b border-slate-200 bg-white px-6 py-5">
      <nav aria-label="Main navigation" className="mx-auto flex max-w-5xl flex-wrap items-center gap-6">
        <span className="mr-auto text-xl font-bold">FirstGear</span>
        <NavLink to="/" end>Overview</NavLink><NavLink to="/project">Project status</NavLink>
        <NavLink to="/account">Account</NavLink>
      </nav>
    </header>
    <main className="mx-auto max-w-5xl px-6 py-12"><Outlet /></main>
  </div>;
}

function Overview() {
  return <section aria-labelledby="overview-title">
    <p className="mb-3 text-sm font-semibold uppercase tracking-widest text-blue-700">Driving school management</p>
    <h1 id="overview-title" className="text-4xl font-bold">Welcome to FirstGear</h1>
    <p className="mt-5 max-w-2xl text-lg text-slate-600">One connected journey from first enquiry to driving licence.</p>
    <div className="mt-10 rounded-xl border border-slate-200 bg-white p-6">
      <h2 className="text-xl font-semibold">Framework ready for team development</h2>
      <p className="mt-3 text-slate-600">Registration, scheduling and learning workflows will be built together once the team is connected.</p>
    </div>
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
    <Route path="*" element={<section><h1 className="text-3xl font-bold">Page not found</h1><p className="mt-4">Use the navigation to return to the overview.</p></section>} />
  </Route></Routes>;
}
