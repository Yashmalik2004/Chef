import type {
  AdminUserDetail, AdminUserRow, AgentAnalytics, ApiKeyView, AuditEventView, ChefErrorInfo, Granularity, Me, MyUsage,
  Overview, PlatformSettings, ProjectCard, ProjectDetail, PublicConfig, Range, Registrations, Role, UsageAnalytics, User,
} from './types';

// Same-origin only: the session lives in an HttpOnly cookie the page can't read,
// and the CSRF token lives in memory (never in localStorage).
export const WS_URL = `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws`;

let csrfToken = '';
export const setCsrfToken = (token: string) => { csrfToken = token; };

/** Fired when the server says the session is gone, so the app can return to sign-in. */
export const UNAUTHENTICATED_EVENT = 'chef:unauthenticated';

export class ApiError extends Error {
  code: string;
  status: number;
  constructor(info: ChefErrorInfo, status: number) {
    super(info.message);
    this.code = info.code;
    this.status = status;
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const method = (init.method ?? 'GET').toUpperCase();
  const headers = new Headers(init.headers);
  if (method !== 'GET' && csrfToken) headers.set('X-CSRF-Token', csrfToken);
  if (init.body && typeof init.body === 'string') headers.set('Content-Type', 'application/json');
  let res: Response;
  try {
    res = await fetch(path, { ...init, headers, credentials: 'same-origin' });
  } catch {
    throw new ApiError({ code: 'offline', message: 'Chef’s server is not reachable. Check your connection and try again.', retryable: true }, 0);
  }
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    const info: ChefErrorInfo = body?.error ?? { code: 'http_error', message: `Request failed (${res.status}).`, retryable: false };
    if (res.status === 401 && info.code === 'unauthenticated') window.dispatchEvent(new Event(UNAUTHENTICATED_EVENT));
    throw new ApiError(info, res.status);
  }
  return res.headers.get('content-type')?.includes('application/json') ? res.json() : (res as unknown as T);
}

const enc = encodeURIComponent;
const json = (method: string, body?: unknown): RequestInit => ({ method, body: body === undefined ? undefined : JSON.stringify(body) });
const qs = (params: Record<string, string | number | undefined | null>) => {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== '') q.set(k, String(v));
  const s = q.toString();
  return s ? `?${s}` : '';
};

export const api = {
  config: () => request<PublicConfig>('/api/config'),

  // ── auth ─────────────────────────────────────────────────────────────────
  me: () => request<Me>('/api/auth/me'),
  login: (email: string, password: string) => request<Me>('/api/auth/login', json('POST', { email, password })),
  register: (body: { full_name: string; email: string; password: string; confirm_password: string }) =>
    request<Me>('/api/auth/register', json('POST', body)),
  logout: () => request<{ ok: boolean }>('/api/auth/logout', json('POST')),
  verifyEmail: (token: string) => request<{ ok: boolean }>('/api/auth/verify-email', json('POST', { token })),
  resendVerification: () => request<{ sent: boolean; reason?: string }>('/api/auth/resend-verification', json('POST')),

  // ── account ──────────────────────────────────────────────────────────────
  updateProfile: (full_name: string) => request<{ user: User }>('/api/account/profile', json('PATCH', { full_name })),
  changePassword: (current_password: string, new_password: string, confirm_password: string) =>
    request<{ user: User }>('/api/account/password', json('POST', { current_password, new_password, confirm_password })),
  apiKey: () => request<ApiKeyView>('/api/account/api-key'),
  saveApiKey: (api_key: string) => request<ApiKeyView>('/api/account/api-key', json('PUT', { api_key })),
  validateApiKey: () => request<ApiKeyView>('/api/account/api-key/validate', json('POST')),
  removeApiKey: () => request<ApiKeyView>('/api/account/api-key', json('DELETE')),
  myUsage: () => request<MyUsage>('/api/account/usage'),
  deleteAccount: (password: string) => request<{ deleted: boolean }>('/api/account/delete', json('POST', { password })),

  // ── projects ─────────────────────────────────────────────────────────────
  projects: (q = '') => request<{ projects: ProjectCard[] }>(`/api/projects${qs({ q })}`).then((r) => r.projects),
  project: (id: string) => request<ProjectDetail>(`/api/projects/${enc(id)}`),
  file: (id: string, path: string) =>
    request<{ path: string; content: string; summary: string }>(`/api/projects/${enc(id)}/file?path=${enc(path)}`),
  deleteProject: (id: string) => request<{ deleted: string }>(`/api/projects/${enc(id)}`, json('DELETE')),
  reveal: (id: string) => request<{ opened: boolean }>(`/api/projects/${enc(id)}/reveal`, json('POST')),
  downloadUrl: (id: string) => `/api/projects/${enc(id)}/download`,

  // ── voice ────────────────────────────────────────────────────────────────
  async transcribe(blob: Blob): Promise<string> {
    const ext = blob.type.includes('ogg') ? 'ogg' : blob.type.includes('mp4') ? 'mp4' : blob.type.includes('wav') ? 'wav' : 'webm';
    const form = new FormData();
    form.append('audio', blob, `recording.${ext}`);
    const { text } = await request<{ text: string }>('/api/voice/transcribe', { method: 'POST', body: form });
    return text;
  },

  async speak(text: string, voice?: string): Promise<Blob> {
    const res = await request<Response>('/api/voice/speak', json('POST', { text, voice }));
    return res.blob();
  },

  // ── admin ────────────────────────────────────────────────────────────────
  admin: {
    overview: () => request<Overview>('/api/admin/overview'),
    registrations: (range: Range, granularity?: Granularity) =>
      request<Registrations>(`/api/admin/analytics/registrations${qs({ range, granularity })}`),
    usage: (range: Range, granularity?: Granularity) =>
      request<UsageAnalytics>(`/api/admin/analytics/usage${qs({ range, granularity })}`),
    agents: (range: Range) => request<AgentAnalytics>(`/api/admin/analytics/agents${qs({ range })}`),
    users: (p: { q?: string; role?: string; status?: string; key?: string; sort?: string; page?: number; page_size?: number }) =>
      request<{ total: number; page: number; page_size: number; users: AdminUserRow[] }>(`/api/admin/users${qs(p)}`),
    user: (id: string) => request<AdminUserDetail>(`/api/admin/users/${enc(id)}`),
    setStatus: (id: string, is_active: boolean) => request<{ user: User }>(`/api/admin/users/${enc(id)}/status`, json('PATCH', { is_active })),
    setRole: (id: string, role: Role, confirm_email: string) =>
      request<{ user: User }>(`/api/admin/users/${enc(id)}/role`, json('PATCH', { role, confirm_email })),
    unlock: (id: string) => request<{ user: User }>(`/api/admin/users/${enc(id)}/unlock`, json('POST')),
    activity: (p: { category?: string; severity?: string; range?: Range; page?: number }) =>
      request<{ total: number; page: number; page_size: number; events: AuditEventView[];
        recent_runs: { id: string; status: string; started_at: string; duration_s: number | null; error_code: string | null; credential_source: string; user: string }[] }>(
        `/api/admin/activity${qs(p)}`),
    settings: () => request<PlatformSettings>('/api/admin/settings'),
    updateSettings: (body: { registration_open?: boolean }) => request<PlatformSettings>('/api/admin/settings', json('PATCH', body)),
  },
};
