/* API helpers for Issue #26: in-app notification centre, reminders and optional external adapters. */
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

export function listMyNotifications(token, filters = {}) {
  return apiRequest(`/api/v1/notifications${buildQuery(filters)}`, { token });
}

export function getUnreadCount(token) {
  return apiRequest('/api/v1/notifications/unread-count', { token });
}

export function markNotificationRead(token, notificationId) {
  return apiRequest(`/api/v1/notifications/${notificationId}/read`, { method: 'PATCH', token });
}

export function markAllNotificationsRead(token) {
  return apiRequest('/api/v1/notifications/read-all', { method: 'POST', token });
}

export function emitNotificationEvent(token, payload) {
  return apiRequest('/api/v1/notifications/events', { method: 'POST', token, body: payload });
}

export function listNotificationAdapters(token) {
  return apiRequest('/api/v1/notifications/adapters', { token });
}
