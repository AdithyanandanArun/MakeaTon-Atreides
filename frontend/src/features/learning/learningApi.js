/* API helpers for Issue #21: Learning Centre resources, PDFs, assignments and completions. */
import { apiRequest } from '../../api/client.js';

const baseUrl = (import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000').replace(/\/$/, '');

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

export function listResources(filters = {}) {
  return apiRequest(`/api/v1/learning/resources${buildQuery(filters)}`, {});
}

export function createResource(payload) {
  return apiRequest('/api/v1/learning/resources', { method: 'POST', body: payload });
}

export function updateResource(resourceId, payload) {
  return apiRequest(`/api/v1/learning/resources/${resourceId}`, { method: 'PATCH', body: payload });
}

export function archiveResource(resourceId) {
  return apiRequest(`/api/v1/learning/resources/${resourceId}`, { method: 'DELETE' });
}

export function uploadResourcePdf(resourceId, file) {
  const form = new FormData();
  form.append('file', file);
  return apiRequest(`/api/v1/learning/resources/${resourceId}/pdf`, {
    method: 'POST',
    body: form,
  });
}

export async function downloadResourcePdf(resourceId, filename = 'resource.pdf') {
  const response = await fetch(`${baseUrl}/api/v1/learning/resources/${resourceId}/pdf`, {
    credentials: 'include',
  });
  if (!response.ok) {
    throw new Error('Could not download PDF document.');
  }
  const blob = await response.blob();
  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = objectUrl;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(objectUrl);
}

export function syncEnrolment(payload) {
  return apiRequest('/api/v1/learning/enrolments', { method: 'POST', body: payload });
}

export function listEnrolments(filters = {}) {
  return apiRequest(`/api/v1/learning/enrolments${buildQuery(filters)}`, {});
}

export function listAssignments(filters = {}) {
  return apiRequest(`/api/v1/learning/assignments${buildQuery(filters)}`, {});
}

export function createAssignment(payload) {
  return apiRequest('/api/v1/learning/assignments', { method: 'POST', body: payload });
}

export function deleteAssignment(assignmentId) {
  return apiRequest(`/api/v1/learning/assignments/${assignmentId}`, { method: 'DELETE' });
}

export function listStudentAssignedResources(studentId, filters = {}) {
  return apiRequest(`/api/v1/learning/students/${encodeURIComponent(studentId)}/resources${buildQuery(filters)}`, {
  });
}

export function getStudentLearningSummary(studentId) {
  return apiRequest(`/api/v1/learning/students/${encodeURIComponent(studentId)}/summary`, {});
}

export function updateResourceCompletion(studentId, resourceId, payload) {
  return apiRequest(
    `/api/v1/learning/students/${encodeURIComponent(studentId)}/completions/${resourceId}`,
    { method: 'PUT', body: payload },
  );
}

/* Issue #22: Question bank, timed exams, server grading and theory progress */

export function listQuestions(filters = {}) {
  return apiRequest(`/api/v1/learning/questions${buildQuery(filters)}`, {});
}

export function createQuestion(payload) {
  return apiRequest('/api/v1/learning/questions', { method: 'POST', body: payload });
}

export function listExams(filters = {}) {
  return apiRequest(`/api/v1/learning/exams${buildQuery(filters)}`, {});
}

export function createExam(payload) {
  return apiRequest('/api/v1/learning/exams', { method: 'POST', body: payload });
}

export function startExamAttempt(examId, studentId) {
  return apiRequest(
    `/api/v1/learning/exams/${examId}/attempts${buildQuery({ student_id: studentId })}`,
    { method: 'POST' },
  );
}

export function submitExamAttempt(attemptId, answers) {
  return apiRequest(`/api/v1/learning/attempts/${attemptId}/submit`, {
    method: 'POST',
    body: { answers },
  });
}

export function getExamAttempt(attemptId) {
  return apiRequest(`/api/v1/learning/attempts/${attemptId}`, {});
}

export function listStudentAttempts(studentId, filters = {}) {
  return apiRequest(
    `/api/v1/learning/students/${encodeURIComponent(studentId)}/attempts${buildQuery(filters)}`,
    {},
  );
}

export function getStudentTheoryProgress(studentId) {
  return apiRequest(
    `/api/v1/learning/students/${encodeURIComponent(studentId)}/theory-progress`,
    {},
  );
}

export function getStudentRecommendedResources(studentId, limit = 12) {
  return apiRequest(
    `/api/v1/learning/students/${encodeURIComponent(studentId)}/recommended-resources${buildQuery({ limit })}`,
    {},
  );
}

export function getRoadSignReference(filters = {}) {
  return apiRequest(`/api/v1/learning/road-signs${buildQuery(filters)}`, {});
}
