import { createContext, useContext, useEffect, useState } from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import { apiRequest } from '../api/client.js';

import { observeSessionChange } from '../api/session.js';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const { pathname, search } = useLocation();
  const [account, setAccount] = useState(null);
  const [error, setError] = useState('');
  const isPublic = ['/activate', '/change-password', '/forgot-password', '/project', '/reset-password',
    '/setup-owner', '/sign-in', '/sign-up'].includes(pathname);

  useEffect(() => {
    if (!isPublic) return observeSessionChange(() => window.location.replace('/home'));
  }, [isPublic]);

  useEffect(() => {
    if (isPublic) {
      setAccount(null);
      setError('');
      return;
    }
    const controller = new AbortController();
    apiRequest('/api/v1/auth/me', { signal: controller.signal })
      .then(data => {
        setError('');
        setAccount({
          userId: String(data.operations_id),
          studentId: data.role === 'student' ? String(data.operations_id) : null,
          role: data.role === 'administrator' ? 'admin' : data.role,
          fullName: data.display_name,
          email: data.email,
          mustChangePassword: data.must_change_password,
        });
      })
      .catch(failure => {
        if (!controller.signal.aborted) {
          setAccount(null);
          setError(failure.status === 401 ? 'signed-out' : failure.message);
        }
      });
    return () => controller.abort();
  }, [isPublic, pathname]);

  if (!isPublic && error === 'signed-out') return <Navigate to="/sign-in" replace state={{next: pathname + search}} />;
  if (!isPublic && error) return <p role="alert">{error}</p>;
  if (!isPublic && account?.mustChangePassword) return <Navigate to="/change-password" replace />;
  if (!isPublic && !account) return <p role="status" className="p-8">Loading your account…</p>;
  return <AuthContext.Provider value={{ user: account, authenticated: Boolean(account) }}>
    {children}
  </AuthContext.Provider>;
}

export function useAuth() {
  return useContext(AuthContext);
}
