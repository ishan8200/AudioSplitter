import type { SessionJob, SessionStatus } from '../types';

export const SESSION_KEY = 'audio-chunker-session-v1';

const VALID_STATUSES: SessionStatus[] = [
  'queued',
  'processing',
  'ready',
  'failed',
  'expired',
];

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null;
}

function isSessionJob(value: unknown): value is SessionJob {
  if (!isRecord(value)) {
    return false;
  }
  return (
    typeof value.id === 'string' &&
    typeof value.title === 'string' &&
    typeof value.createdAt === 'string' &&
    typeof value.status === 'string' &&
    (VALID_STATUSES as string[]).includes(value.status) &&
    typeof value.chunkMinutes === 'number' &&
    typeof value.pattern === 'string' &&
    Array.isArray(value.chunks) &&
    typeof value.zipUrl === 'string' &&
    (value.source === null || isRecord(value.source)) &&
    (value.error === null ||
      value.error === undefined ||
      typeof value.error === 'string')
  );
}

function getStorage(): Storage | null {
  try {
    if (typeof window === 'undefined') {
      return null;
    }
    return window.sessionStorage;
  } catch {
    return null;
  }
}

export function loadSessionJobs(): SessionJob[] {
  const storage = getStorage();
  if (!storage) {
    return [];
  }
  try {
    const raw = storage.getItem(SESSION_KEY);
    if (!raw) {
      return [];
    }
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) {
      return [];
    }
    return parsed.filter(isSessionJob);
  } catch {
    return [];
  }
}

export function saveSessionJobs(jobs: SessionJob[]): void {
  const storage = getStorage();
  if (!storage) {
    return;
  }
  try {
    storage.setItem(SESSION_KEY, JSON.stringify(jobs));
  } catch {
    // Storage may be unavailable or full (for example in private mode).
  }
}
