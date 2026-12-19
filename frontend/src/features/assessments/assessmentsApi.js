/* API helpers for Issue #23: 2W/4W practical skill rubrics, lesson assessments, mastery and readiness. */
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

export function listSkillRubrics(vehicleCategory) {
  return apiRequest(`/api/v1/assessments/rubrics${buildQuery({ vehicle_category: vehicleCategory })}`, {
  });
}

export function createLessonAssessment(payload) {
  return apiRequest('/api/v1/assessments/lessons', {
    method: 'POST',
    body: payload,
  });
}

export function listStudentLessonAssessments(studentId, filters = {}) {
  return apiRequest(
    `/api/v1/assessments/students/${encodeURIComponent(studentId)}/lessons${buildQuery(filters)}`,
    {},
  );
}

export function getStudentPracticalMastery(studentId, vehicleCategory) {
  return apiRequest(
    `/api/v1/assessments/students/${encodeURIComponent(studentId)}/mastery${buildQuery({
      vehicle_category: vehicleCategory,
    })}`,
    {},
  );
}

export function getStudentDrivingReadiness(studentId, vehicleCategory) {
  return apiRequest(
    `/api/v1/assessments/students/${encodeURIComponent(studentId)}/readiness${buildQuery({
      vehicle_category: vehicleCategory,
    })}`,
    {},
  );
}

export function recordDrivingReadinessDecision(studentId, payload) {
  return apiRequest(`/api/v1/assessments/students/${encodeURIComponent(studentId)}/readiness`, {
    method: 'POST',
    body: payload,
  });
}
