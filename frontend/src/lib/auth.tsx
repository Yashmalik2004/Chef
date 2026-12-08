import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import { api, ApiError, setCsrfToken, UNAUTHENTICATED_EVENT } from './api';
import type { ApiKeyView, Me, User } from './types';

type Status = 'loading' | 'anonymous' | 'authenticated';

interface AuthValue {
  status: Status;
  me: Me | null;
  user: User | null;
  /** Server unreachable on first load (distinct from "signed out"). */
  offline: boolean;
  refresh: () => Promise<void>;
  accept: (me: Me) => void;
  setUser: (user: User) => void;
  setApiKey: (key: ApiKeyView) => void;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [status, setStatus] = useState<Status>('loading');
  const [offline, setOffline] = useState(false);

  const accept = useCallback((m: Me) => {
    setCsrfToken(m.csrf_token);
    setMe(m);
    setStatus('authenticated');
    setOffline(false);
  }, []);

  const clear = useCallback(() => {
    setCsrfToken('');
    setMe(null);
    setStatus('anonymous');
  }, []);

  const refresh = useCallback(async () => {
    try {
      accept(await api.me());
    } catch (e) {
      if (e instanceof ApiError && e.code === 'offline') setOffline(true);
      clear();
    }
  }, [accept, clear]);

  useEffect(() => { refresh(); }, [refresh]);

  useEffect(() => {
    const onLost = () => clear();
    window.addEventListener(UNAUTHENTICATED_EVENT, onLost);
    return () => window.removeEventListener(UNAUTHENTICATED_EVENT, onLost);
  }, [clear]);

  const logout = useCallback(async () => {
    try { await api.logout(); } catch { /* already signed out */ }
    clear();
  }, [clear]);

  const value = useMemo<AuthValue>(() => ({
    status, me, user: me?.user ?? null, offline, refresh, accept, logout,
    setUser: (user) => setMe((m) => (m ? { ...m, user } : m)),
    setApiKey: (api_key) => setMe((m) => (m ? { ...m, api_key } : m)),
  }), [status, me, offline, refresh, accept, logout]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider');
  return ctx;
}

/** Whether a signed-in user still has a required setup step. Order matters. */
export function pendingStep(me: Me): '/account/password' | '/verify-email' | '/settings/api-key' | null {
  if (me.user.must_change_password) return '/account/password';
  if (me.email_verification.required && !me.user.email_verified) return '/verify-email';
  if (me.user.role !== 'admin' && (!me.api_key.configured || me.api_key.status === 'invalid')) return '/settings/api-key';
  return null;
}

export function FullScreenLoader() {
  return (
    <div className="ambient flex h-full items-center justify-center" role="status" aria-live="polite">
      <span className="h-2 w-2 animate-pulse rounded-full bg-ion shadow-[0_0_18px_#3be8ff]" />
      <span className="sr-only">Loading Chef…</span>
    </div>
  );
}

/**
 * Gate for signed-in pages. `setup` lists the setup routes this page itself
 * serves, so the API-key page isn't redirected to itself.
 */
export function RequireAuth({ children, admin = false, allowPending = false }: { children: ReactNode; admin?: boolean; allowPending?: boolean }) {
  const { status, me } = useAuth();
  const location = useLocation();
  if (status === 'loading') return <FullScreenLoader />;
  if (status === 'anonymous' || !me) return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />;
  const step = pendingStep(me);
  if (step && !allowPending && location.pathname !== step) return <Navigate to={step} replace />;
  // UI gate only — every admin endpoint is enforced by the server independently.
  if (admin && me.user.role !== 'admin') return <Navigate to="/app" replace />;
  return <>{children}</>;
}

export function RedirectIfAuthed({ children }: { children: ReactNode }) {
  const { status } = useAuth();
  if (status === 'loading') return <FullScreenLoader />;
  if (status === 'authenticated') return <Navigate to="/app" replace />;
  return <>{children}</>;
}
