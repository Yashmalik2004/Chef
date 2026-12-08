import type { RunStatus } from './types';

export function timeAgo(iso: string): string {
  const diff = (Date.now() - new Date(iso).getTime()) / 1000;
  if (diff < 45) return 'just now';
  if (diff < 3600) return `${Math.round(diff / 60)} min ago`;
  if (diff < 86400) return `${Math.round(diff / 3600)} h ago`;
  if (diff < 86400 * 7) return `${Math.round(diff / 86400)} d ago`;
  return new Date(iso).toLocaleDateString();
}

export const STATUS_META: Record<RunStatus, { label: string; color: string }> = {
  running: { label: 'Building', color: '#3be8ff' },
  completed: { label: 'Validated', color: '#4ade9b' },
  completed_with_issues: { label: 'Needs attention', color: '#ffb547' },
  failed: { label: 'Failed', color: '#ff5c7a' },
  cancelled: { label: 'Stopped', color: '#8fa0c2' },
};

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  return `${(n / 1024).toFixed(n < 10240 ? 1 : 0)} KB`;
}

export function formatMs(ms: number): string {
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}
