import type { Health, Job } from '../types';

const DEFAULT_API_BASE_URL = 'http://127.0.0.1:8000';
const NETWORK_ERROR_MESSAGE =
  'Could not reach the server. Check your connection and try again.';

export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

export interface CreateJobInput {
  file: File;
  name: string;
  chunkMinutes: number;
  pattern: string;
}

export type UploadProgressHandler = (percent: number) => void;

function apiBaseUrl(): string {
  const configured = (import.meta.env.VITE_API_BASE_URL ?? '').trim();
  return (configured || DEFAULT_API_BASE_URL).replace(/\/+$/, '');
}

export function apiUrl(path: string): string {
  const suffix = path.startsWith('/') ? path : `/${path}`;
  return `${apiBaseUrl()}${suffix}`;
}

export function zipUrl(jobId: string, indices?: number[]): string {
  const base = apiUrl(`/api/jobs/${encodeURIComponent(jobId)}/download.zip`);
  const unique = indices ? Array.from(new Set(indices)) : [];
  if (unique.length === 0) {
    return base;
  }
  const params = new URLSearchParams({ indices: unique.join(',') });
  return `${base}?${params.toString()}`;
}

function extractDetail(data: unknown): string | null {
  if (!data || typeof data !== 'object' || !('detail' in data)) {
    return null;
  }
  const detail = (data as { detail?: unknown }).detail;
  if (typeof detail === 'string') {
    return detail;
  }
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => {
        if (item && typeof item === 'object' && 'msg' in item) {
          return String((item as { msg?: unknown }).msg ?? '');
        }
        return String(item ?? '');
      })
      .filter(Boolean);
    return messages.length > 0 ? messages.join(' ') : null;
  }
  if (detail !== null && detail !== undefined) {
    return String(detail);
  }
  return null;
}

function errorFromBody(status: number, bodyText: string): ApiError {
  const fallback = `Request failed (${status}).`;
  const trimmed = bodyText.trim();
  if (!trimmed) {
    return new ApiError(fallback, status);
  }
  try {
    const parsed: unknown = JSON.parse(trimmed);
    const detail = extractDetail(parsed);
    return new ApiError(detail || fallback, status);
  } catch {
    // Non-JSON error bodies (for example a proxy error page).
    return new ApiError(trimmed.slice(0, 200) || fallback, status);
  }
}

function isAbortError(error: unknown): boolean {
  return (
    typeof error === 'object' &&
    error !== null &&
    'name' in error &&
    (error as { name?: unknown }).name === 'AbortError'
  );
}

async function readError(response: Response): Promise<ApiError> {
  let text = '';
  try {
    text = await response.text();
  } catch {
    // Fall back to the status code when the body cannot be read.
  }
  return errorFromBody(response.status, text);
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(apiUrl(path), init);
  } catch (error) {
    if (isAbortError(error)) {
      throw error;
    }
    throw new ApiError(NETWORK_ERROR_MESSAGE, 0);
  }
  if (!response.ok) {
    throw await readError(response);
  }
  try {
    return (await response.json()) as T;
  } catch {
    throw new ApiError(
      'The server returned an unreadable response.',
      response.status,
    );
  }
}

export function getHealth(signal?: AbortSignal): Promise<Health> {
  return requestJson<Health>('/api/health', {
    method: 'GET',
    cache: 'no-store',
    signal,
  });
}

export function getJob(id: string): Promise<Job> {
  return requestJson<Job>(`/api/jobs/${encodeURIComponent(id)}`, {
    method: 'GET',
    cache: 'no-store',
  });
}

export async function deleteJob(id: string): Promise<void> {
  let response: Response;
  try {
    response = await fetch(apiUrl(`/api/jobs/${encodeURIComponent(id)}`), {
      method: 'DELETE',
    });
  } catch (error) {
    if (isAbortError(error)) {
      throw error;
    }
    throw new ApiError(NETWORK_ERROR_MESSAGE, 0);
  }
  if (response.status === 204) {
    return;
  }
  throw await readError(response);
}

export function createJob(
  input: CreateJobInput,
  onProgress?: UploadProgressHandler,
): Promise<Job> {
  return new Promise<Job>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', apiUrl('/api/jobs'));

    if (onProgress) {
      xhr.upload.onprogress = (event: ProgressEvent) => {
        if (event.lengthComputable && event.total > 0) {
          const percent = Math.min(
            100,
            Math.round((event.loaded / event.total) * 100),
          );
          onProgress(percent);
        }
      };
    }

    xhr.onload = () => {
      const status = xhr.status;
      if (status >= 200 && status < 300) {
        try {
          const job = JSON.parse(xhr.responseText) as Job;
          resolve(job);
        } catch {
          reject(
            new ApiError('The server returned an unreadable response.', status),
          );
        }
        return;
      }
      reject(errorFromBody(status, xhr.responseText || ''));
    };
    xhr.onerror = () =>
      reject(new ApiError(NETWORK_ERROR_MESSAGE, 0));
    xhr.ontimeout = () =>
      reject(new ApiError('The upload timed out. Please try again.', 0));
    xhr.onabort = () =>
      reject(new DOMException('Upload cancelled.', 'AbortError'));

    const form = new FormData();
    form.append('file', input.file, input.file.name);
    form.append('name', input.name);
    form.append('chunk_minutes', String(input.chunkMinutes));
    form.append('pattern', input.pattern);
    xhr.send(form);
  });
}
