/* API helpers for Issue #27, #24 and #25: journey tracker, progress reports and dashboards. */
import { apiRequest } from '../../api/client.js';

function buildQuery(params) {
  const search = new URLSearchParams();
  Object.entries(params || {}).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') {
      search.set(key, String(value));
    }
  });
  const qs = search.toString();
  return qs ? `?${qs}` : '';
}

export function getStudentJourney(token, studentId, vehicleCategory) {
  return apiRequest(
    `/api/v1/dashboard/students/${encodeURIComponent(studentId)}/journey${buildQuery({
      vehicle_category: vehicleCategory,
    })}`,
    { token },
  );
}

export function getStudentProgressReport(token, studentId, vehicleCategory) {
  return apiRequest(
    `/api/v1/dashboard/students/${encodeURIComponent(studentId)}/progress-report${buildQuery({
      vehicle_category: vehicleCategory,
    })}`,
    { token },
  );
}

export function syncStudentLifecycle(token, studentId, payload) {
  return apiRequest(`/api/v1/dashboard/students/${encodeURIComponent(studentId)}/lifecycle`, {
    method: 'PUT',
    token,
    body: payload,
  });
}

export function getMyStudentDashboard(token, vehicleCategory) {
  return apiRequest(`/api/v1/dashboard/student${buildQuery({ vehicle_category: vehicleCategory })}`, {
    token,
  });
}

export function getStudentDashboardSummary(token, studentId, vehicleCategory) {
  return apiRequest(
    `/api/v1/dashboard/students/${encodeURIComponent(studentId)}/summary${buildQuery({
      vehicle_category: vehicleCategory,
    })}`,
    { token },
  );
}

export function getMyInstructorDashboard(token) {
  return apiRequest('/api/v1/dashboard/instructor', { token });
}

export function getInstructorDashboardById(token, instructorId) {
  return apiRequest(`/api/v1/dashboard/instructors/${encodeURIComponent(instructorId)}`, { token });
}

export function getInstructorStudentHandover(token, studentId, vehicleCategory) {
  return apiRequest(
    `/api/v1/dashboard/instructor/students/${encodeURIComponent(studentId)}/handover${buildQuery({
      vehicle_category: vehicleCategory,
    })}`,
    { token },
  );
}
