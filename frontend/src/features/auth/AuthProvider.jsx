import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { requestApi } from '../../lib/api.js';

const storageKey = 'resolveiq.session';
const anonymous = { status: 'anonymous', session: null, user: null };
const AuthContext = createContext(null);

function readSession() {
  try {
    const session = JSON.parse(sessionStorage.getItem(storageKey));
    if (typeof session?.token === 'string' && Date.parse(session.expiresAt) > Date.now()) return session;
    sessionStorage.removeItem(storageKey);
  } catch {
    return null;
  }
  return null;
}

function storeSession(session) {
  try {
    if (session) sessionStorage.setItem(storageKey, JSON.stringify(session));
    else sessionStorage.removeItem(storageKey);
  } catch {
    // The session remains usable in memory if browser storage is disabled.
  }
}

export function AuthProvider({ children }) {
  const [auth, setAuth] = useState(() => {
    const session = readSession();
    return session ? { status: 'checking', session, user: null } : anonymous;
  });
  const token = auth.session?.token;
  const expiresAt = auth.session?.expiresAt;
  const activeToken = useRef(token);

  const clearSession = useCallback((expectedToken) => {
    if (activeToken.current !== expectedToken) return;
    activeToken.current = undefined;
    storeSession(null);
    setAuth(anonymous);
  }, []);

  useEffect(() => {
    if (auth.status !== 'checking') return undefined;
    const controller = new AbortController();
    requestApi('/auth/me', { token, signal: controller.signal }).then((user) => {
      if (!controller.signal.aborted && activeToken.current === token) {
        setAuth((current) => ({ ...current, status: 'authenticated', user }));
      }
    }).catch((error) => {
      if (controller.signal.aborted || activeToken.current !== token) return;
      if (error.status === 401) clearSession(token);
      else setAuth((current) => ({ ...current, status: 'error', error }));
    });
    return () => controller.abort();
  }, [auth.status, token, clearSession]);

  useEffect(() => {
    if (!token) return undefined;
    const timer = setTimeout(() => clearSession(token), Math.max(0, Date.parse(expiresAt) - Date.now()));
    return () => clearTimeout(timer);
  }, [token, expiresAt, clearSession]);

  async function signIn(credentials) {
    const { token: newToken, expiresAt: expiry, user } = await requestApi('/auth/login', { method: 'POST', body: credentials });
    const session = { token: newToken, expiresAt: expiry };
    activeToken.current = newToken;
    storeSession(session);
    setAuth({ status: 'authenticated', session, user });
  }

  const request = useCallback(async (path, options) => {
    try {
      return await requestApi(path, { ...options, token });
    } catch (error) {
      if (error.status === 401) clearSession(token);
      throw error;
    }
  }, [token, clearSession]);

  async function signOut() {
    try {
      await request('/auth/logout', { method: 'POST' });
    } catch (error) {
      if (error.status !== 401) throw error;
    }
    clearSession(token);
  }

  return (
    <AuthContext.Provider value={{ status: auth.status, user: auth.user, error: auth.error,
      request, signIn, signOut, retrySession: () => setAuth((current) => ({ ...current, status: 'checking' })),
      abandonSession: () => clearSession(token) }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  return useContext(AuthContext);
}
