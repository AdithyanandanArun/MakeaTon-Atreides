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

export function listResources(token, filters = {}) {
  return apiRequest(`/api/v1/learning/resources${buildQuery(filters)}`, { token });
}

export function createResource(token, payload) {
  return apiRequest('/api/v1/learning/resources', { method: 'POST', token, body: payload });
}

export function updateResource(token, resourceId, payload) {
  return apiRequest(`/api/v1/learning/resources/${resourceId}`, { method: 'PATCH', token, body: payload });
}

export function archiveResource(token, resourceId) {
  return apiRequest(`/api/v1/learning/resources/${resourceId}`, { method: 'DELETE', token });
}

export function uploadResourcePdf(token, resourceId, file) {
  const form = new FormData();
  form.append('file', file);
  return apiRequest(`/api/v1/learning/resources/${resourceId}/pdf`, {
    method: 'POST',
    token,
    body: form,
  });
}

export async function downloadResourcePdf(token, resourceId, filename = 'resource.pdf') {
  const response = await fetch(`${baseUrl}/api/v1/learning/resources/${resourceId}/pdf`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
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

export function syncEnrolment(token, payload) {
  return apiRequest('/api/v1/learning/enrolments', { method: 'POST', token, body: payload });
}

export function listEnrolments(token, filters = {}) {
  return apiRequest(`/api/v1/learning/enrolments${buildQuery(filters)}`, { token });
}

export function listAssignments(token, filters = {}) {
  return apiRequest(`/api/v1/learning/assignments${buildQuery(filters)}`, { token });
}

export function createAssignment(token, payload) {
  return apiRequest('/api/v1/learning/assignments', { method: 'POST', token, body: payload });
}

export function deleteAssignment(token, assignmentId) {
  return apiRequest(`/api/v1/learning/assignments/${assignmentId}`, { method: 'DELETE', token });
}

export function listStudentAssignedResources(token, studentId, filters = {}) {
  return apiRequest(`/api/v1/learning/students/${encodeURIComponent(studentId)}/resources${buildQuery(filters)}`, {
    token,
  });
}

export function getStudentLearningSummary(token, studentId) {
  return apiRequest(`/api/v1/learning/students/${encodeURIComponent(studentId)}/summary`, { token });
}

export function updateResourceCompletion(token, studentId, resourceId, payload) {
  return apiRequest(
    `/api/v1/learning/students/${encodeURIComponent(studentId)}/completions/${resourceId}`,
    { method: 'PUT', token, body: payload },
  );
}

/* Issue #22: Question bank, timed exams, server grading and theory progress */

export function listQuestions(token, filters = {}) {
  return apiRequest(`/api/v1/learning/questions${buildQuery(filters)}`, { token });
}

export function createQuestion(token, payload) {
  return apiRequest('/api/v1/learning/questions', { method: 'POST', token, body: payload });
}

export function listExams(token, filters = {}) {
  return apiRequest(`/api/v1/learning/exams${buildQuery(filters)}`, { token });
}

export function createExam(token, payload) {
  return apiRequest('/api/v1/learning/exams', { method: 'POST', token, body: payload });
}

export function startExamAttempt(token, examId, studentId) {
  return apiRequest(
    `/api/v1/learning/exams/${examId}/attempts${buildQuery({ student_id: studentId })}`,
    { method: 'POST', token },
  );
}

export function submitExamAttempt(token, attemptId, answers) {
  return apiRequest(`/api/v1/learning/attempts/${attemptId}/submit`, {
    method: 'POST',
    token,
    body: { answers },
  });
}

export function getExamAttempt(token, attemptId) {
  return apiRequest(`/api/v1/learning/attempts/${attemptId}`, { token });
}

export function listStudentAttempts(token, studentId, filters = {}) {
  return apiRequest(
    `/api/v1/learning/students/${encodeURIComponent(studentId)}/attempts${buildQuery(filters)}`,
    { token },
  );
}

export function getStudentTheoryProgress(token, studentId) {
  return apiRequest(
    `/api/v1/learning/students/${encodeURIComponent(studentId)}/theory-progress`,
    { token },
  );
}
