/* Send the HTTP-only session cookie with API requests. */
export const baseUrl = (import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000').replace(/\/$/, '');

export class ApiError extends Error {
  constructor(message, status = 0, details, code) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export async function apiRequest(path, { body, headers, timeout = 15000, ...options } = {}) {
  const method = (options.method || 'GET').toUpperCase();
  const attempts = method === 'GET' && !/^\/?api\/v1\/auth(?:\/|\?|$)/.test(path) ? 2 : 1;
  const requestHeaders = new Headers(headers);
  const isForm = body instanceof FormData;
  if (body !== undefined && !isForm) requestHeaders.set('Content-Type', 'application/json');
  for (let attempt = 0; attempt < attempts; attempt++) {
    if (navigator.onLine === false) throw new ApiError('You are offline. Reconnect and try again.', 0, undefined, 'offline');
    const controller = new AbortController();
    const abort = () => controller.abort();
    if (options.signal?.aborted) throw new DOMException('Request cancelled', 'AbortError');
    options.signal?.addEventListener('abort', abort, { once: true });
    let timedOut = false;
    const timer = setTimeout(() => { timedOut = true; controller.abort(); }, timeout);
    try {
      const response = await fetch(`${baseUrl}/${path.replace(/^\//, '')}`, {
        cache: 'no-store', credentials: 'include', ...options, signal: controller.signal, headers: requestHeaders,
        body: body === undefined || isForm ? body : JSON.stringify(body),
      });
      if (!response.ok && attempt + 1 < attempts && [502, 503, 504].includes(response.status)) continue;
      if (response.status === 204) return null;
      const isJson = response.headers.get('content-type')?.includes('application/json');
      let data;
      try { data = isJson ? await response.json() : await response.text(); }
      catch { throw new ApiError('The server returned an invalid response.', response.status); }
      if (!response.ok) {
        // Only trust client-facing errors from the app's structured envelope.
        const error = data?.error;
        const expected = response.status < 500 &&
          [`http_${response.status}`, 'validation_error'].includes(error?.code);
        const message = expected && typeof error.message === 'string' && error.message.trim()
          ? error.message
          : [502, 503, 504].includes(response.status)
            ? 'FirstGear is temporarily unavailable. Wait a moment and try again.'
            : 'The request could not be completed. Please try again.';
        const reference = response.status >= 500 && response.headers.get('X-Request-ID');
        const suffix = reference ? ' Support reference ' + reference : '';
        throw new ApiError(message + suffix, response.status, undefined, error?.code);
      }
      return data;
    } catch (error) {
      if (options.signal?.aborted) throw new DOMException('Request cancelled', 'AbortError');
      if (error instanceof ApiError) throw error;
      if (attempt + 1 < attempts) continue;
      throw new ApiError(timedOut ? 'The request timed out. Check the latest records before trying again.' : 'Unable to connect. Check your connection and try again.', 0, undefined, timedOut ? 'timeout' : 'network');
    } finally {
      clearTimeout(timer);
      options.signal?.removeEventListener('abort', abort);
    }
  }
}
