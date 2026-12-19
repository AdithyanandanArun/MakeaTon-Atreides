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

export function getStudentJourney(studentId, vehicleCategory) {
  return apiRequest(
    `/api/v1/dashboard/students/${encodeURIComponent(studentId)}/journey${buildQuery({
      vehicle_category: vehicleCategory,
    })}`,
    {},
  );
}

export function getStudentProgressReport(studentId, vehicleCategory) {
  return apiRequest(
    `/api/v1/dashboard/students/${encodeURIComponent(studentId)}/progress-report${buildQuery({
      vehicle_category: vehicleCategory,
    })}`,
    {},
  );
}

export function syncStudentLifecycle(studentId, payload) {
  return apiRequest(`/api/v1/dashboard/students/${encodeURIComponent(studentId)}/lifecycle`, {
    method: 'PUT',
    body: payload,
  });
}

export function getMyStudentDashboard(vehicleCategory) {
  return apiRequest(`/api/v1/dashboard/student${buildQuery({ vehicle_category: vehicleCategory })}`, {
  });
}

export function getStudentDashboardSummary(studentId, vehicleCategory) {
  return apiRequest(
    `/api/v1/dashboard/students/${encodeURIComponent(studentId)}/summary${buildQuery({
      vehicle_category: vehicleCategory,
    })}`,
    {},
  );
}

export function getMyInstructorDashboard() {
  return apiRequest('/api/v1/dashboard/instructor', {});
}

export function getInstructorDashboardById(instructorId) {
  return apiRequest(`/api/v1/dashboard/instructors/${encodeURIComponent(instructorId)}`, {});
}

export function getInstructorStudentHandover(studentId, vehicleCategory) {
  return apiRequest(
    `/api/v1/dashboard/instructor/students/${encodeURIComponent(studentId)}/handover${buildQuery({
      vehicle_category: vehicleCategory,
    })}`,
    {},
  );
}

export function getStudentTimeline(studentId, vehicleCategory) {
  return apiRequest(`/api/v1/dashboard/students/${encodeURIComponent(studentId)}/timeline${buildQuery({ vehicle_category: vehicleCategory })}`, {});
}
