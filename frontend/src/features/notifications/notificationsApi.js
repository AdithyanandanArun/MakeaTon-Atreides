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

export function listMyNotifications(filters = {}) {
  return apiRequest(`/api/v1/notifications${buildQuery(filters)}`, {});
}

export function getUnreadCount() {
  return apiRequest('/api/v1/notifications/unread-count', {});
}

export function markNotificationRead(notificationId) {
  return apiRequest(`/api/v1/notifications/${notificationId}/read`, { method: 'PATCH' });
}

export function markAllNotificationsRead() {
  return apiRequest('/api/v1/notifications/read-all', { method: 'POST' });
}

export function emitNotificationEvent(payload) {
  return apiRequest('/api/v1/notifications/events', { method: 'POST', body: payload });
}

export function listNotificationAdapters() {
  return apiRequest('/api/v1/notifications/adapters', {});
}
