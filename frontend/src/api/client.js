/* Centralize native Fetch calls for feature services. Never store secrets here.
 * API paths include /api/v1 explicitly; health endpoints stay at the origin root.
 * Callers supply tokens when authentication is implemented; storage policy is pending.
 */
const baseUrl = (import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000').replace(/\/$/, '');

export class ApiError extends Error {
  constructor(message, status, details, code) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export async function apiRequest(path, { token, body, headers, ...options } = {}) {
  const requestHeaders = new Headers(headers);
  if (token) requestHeaders.set('Authorization', `Bearer ${token}`);
  const isForm = body instanceof FormData;
  if (body !== undefined && !isForm) requestHeaders.set('Content-Type', 'application/json');
  const response = await fetch(`${baseUrl}/${path.replace(/^\//, '')}`, {
    credentials: 'include', ...options, headers: requestHeaders,
    body: body === undefined || isForm ? body : JSON.stringify(body),
  });
  if (response.status === 204) return null;
  const isJson = response.headers.get('content-type')?.includes('application/json');
  const data = isJson ? await response.json() : await response.text();
  if (!response.ok) {
    throw new ApiError(data?.error?.message || 'The request could not be completed.',
      response.status, data?.error?.details, data?.error?.code);
  }
  return data;
}
