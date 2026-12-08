import type { ChefErrorInfo, ProjectCard, ProjectDetail, PublicConfig } from './types';

export const API_URL = (import.meta.env.VITE_API_URL ?? 'http://localhost:8000').replace(/\/$/, '');
export const WS_URL = `${(import.meta.env.VITE_WS_URL ?? API_URL.replace(/^http/, 'ws')).replace(/\/$/, '')}/ws`;

export class ApiError extends Error {
  code: string;
  status: number;
  constructor(info: ChefErrorInfo, status: number) {
    super(info.message);
    this.code = info.code;
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, init);
  } catch {
    throw new ApiError({ code: 'offline', message: 'Chef’s server is not reachable. Start the backend on port 8000.', retryable: true }, 0);
  }
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    throw new ApiError(body?.error ?? { code: 'http_error', message: `Request failed (${res.status}).`, retryable: false }, res.status);
  }
  return res.headers.get('content-type')?.includes('application/json') ? res.json() : (res as unknown as T);
}

const enc = encodeURIComponent;

export const api = {
  config: () => request<PublicConfig>('/api/config'),
  projects: () => request<{ projects: ProjectCard[] }>('/api/projects').then((r) => r.projects),
  project: (id: string) => request<ProjectDetail>(`/api/projects/${enc(id)}`),
  file: (id: string, path: string) =>
    request<{ path: string; content: string; summary: string }>(`/api/projects/${enc(id)}/file?path=${enc(path)}`),
  deleteProject: (id: string) => request<{ deleted: string }>(`/api/projects/${enc(id)}`, { method: 'DELETE' }),
  reveal: (id: string) => request<{ opened: boolean; path: string }>(`/api/projects/${enc(id)}/reveal`, { method: 'POST' }),
  downloadUrl: (id: string) => `${API_URL}/api/projects/${enc(id)}/download`,

  async transcribe(blob: Blob): Promise<string> {
    const ext = blob.type.includes('ogg') ? 'ogg' : blob.type.includes('mp4') ? 'mp4' : blob.type.includes('wav') ? 'wav' : 'webm';
    const form = new FormData();
    form.append('audio', blob, `recording.${ext}`);
    const { text } = await request<{ text: string }>('/api/voice/transcribe', { method: 'POST', body: form });
    return text;
  },

  async speak(text: string, voice?: string): Promise<Blob> {
    const res = await request<Response>('/api/voice/speak', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text, voice }),
    });
    return res.blob();
  },
};
