/* Provide shared bearer token and decoded actor state for authenticated feature pages. */
import { createContext, useContext, useMemo, useState } from 'react';

const STORAGE_KEY = 'firstgear_access_token';
const AuthContext = createContext(null);

function decodeJwtPayload(token) {
  if (!token) return null;
  try {
    const parts = token.split('.');
    if (parts.length !== 3) return null;
    const base64 = parts[1].replace(/-/g, '+').replace(/_/g, '/');
    const padded = base64.padEnd(base64.length + ((4 - (base64.length % 4)) % 4), '=');
    const json = atob(padded);
    const payload = JSON.parse(json);
    if (!payload || !payload.sub || !payload.role) return null;
    return {
      userId: String(payload.sub),
      role: String(payload.role),
      studentId: payload.student_id ? String(payload.student_id) : payload.role === 'student' ? String(payload.sub) : null,
      fullName: payload.full_name ? String(payload.full_name) : String(payload.sub),
      email: payload.email ? String(payload.email) : null,
    };
  } catch {
    return null;
  }
}

export function AuthProvider({ children }) {
  const [token, setTokenState] = useState(() => {
    try {
      return window.sessionStorage.getItem(STORAGE_KEY) || '';
    } catch {
      return '';
    }
  });

  const setToken = (nextToken) => {
    const trimmed = (nextToken || '').trim();
    setTokenState(trimmed);
    try {
      if (trimmed) window.sessionStorage.setItem(STORAGE_KEY, trimmed);
      else window.sessionStorage.removeItem(STORAGE_KEY);
    } catch {
      // Ignore storage errors in restricted environments.
    }
  };

  const clearToken = () => setToken('');

  const value = useMemo(() => {
    const user = decodeJwtPayload(token);
    return { token, user, setToken, clearToken };
  }, [token]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider.');
  return ctx;
}
