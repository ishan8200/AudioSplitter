import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { Health, Job } from '../types';
import {
  ApiError,
  apiUrl,
  createJob,
  deleteJob,
  getHealth,
  getJob,
  zipUrl,
} from './api';

const sampleJob: Job = {
  id: 'job-abc123',
  title: 'Biology / Cells',
  status: 'ready',
  error: null,
  chunk_minutes: 10,
  pattern: '{name}_{index:03d}',
  created_at: '2026-12-31T10:00:00+00:00',
  last_accessed_at: '2026-12-31T10:00:05+00:00',
  source: {
    filename: 'lecture.mp3',
    size_bytes: 204800,
    duration_seconds: 601,
  },
  chunks: [
    {
      index: 1,
      filename: 'Biology _ Cells_001.mp3',
      start_seconds: 0,
      end_seconds: 600,
      duration_seconds: 600,
      size_bytes: 100000,
      audio_url: '/api/jobs/job-abc123/chunks/1',
      download_url: '/api/jobs/job-abc123/chunks/1?download=1',
    },
  ],
  zip_url: '/api/jobs/job-abc123/download.zip',
};

const sampleHealth: Health = {
  status: 'ok',
  max_upload_mb: 400,
  supported_extensions: ['.mp3', '.m4a', '.wav', '.ogg', '.aac', '.flac'],
};

type ProgressHandler = ((event: ProgressEvent) => void) | null;

class FakeXMLHttpRequest {
  static last: FakeXMLHttpRequest | null = null;

  method = '';
  url = '';
  status = 0;
  responseText = '';
  timeout = 0;
  sentBody: unknown = null;
  upload: { onprogress: ProgressHandler } = { onprogress: null };
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  ontimeout: (() => void) | null = null;
  onabort: (() => void) | null = null;

  open(method: string, url: string): void {
    this.method = method;
    this.url = url;
  }

  send(body?: unknown): void {
    this.sentBody = body ?? null;
    FakeXMLHttpRequest.last = this;
  }

  emitProgress(loaded: number, total: number): void {
    this.upload.onprogress?.({
      lengthComputable: true,
      loaded,
      total,
    } as ProgressEvent);
  }

  respond(status: number, body: string): void {
    this.status = status;
    this.responseText = body;
    this.onload?.();
  }

  succeed(job: Job): void {
    this.respond(202, JSON.stringify(job));
  }

  fail(status: number, body: string): void {
    this.respond(status, body);
  }

  networkError(): void {
    this.onerror?.();
  }
}

function mockResponse(status: number, body: unknown): Response {
  const text = typeof body === 'string' ? body : JSON.stringify(body);
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    json: async () => JSON.parse(text),
    text: async () => text,
  } as unknown as Response;
}

async function expectApiError(
  promise: Promise<unknown>,
  expected: { status: number; message?: string | RegExp },
): Promise<ApiError> {
  let caught: unknown;
  try {
    await promise;
  } catch (error) {
    caught = error;
  }
  expect(caught).toBeInstanceOf(ApiError);
  const apiError = caught as ApiError;
  expect(apiError.status).toBe(expected.status);
  if (typeof expected.message === 'string') {
    expect(apiError.message).toBe(expected.message);
  } else if (expected.message instanceof RegExp) {
    expect(apiError.message).toMatch(expected.message);
  }
  return apiError;
}

beforeEach(() => {
  FakeXMLHttpRequest.last = null;
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

describe('apiUrl and zipUrl', () => {
  it('joins the default API base URL without double slashes', () => {
    expect(apiUrl('/api/health')).toBe('http://127.0.0.1:8000/api/health');
    expect(apiUrl('api/health')).toBe('http://127.0.0.1:8000/api/health');
  });

  it('uses VITE_API_BASE_URL and strips trailing slashes', () => {
    vi.stubEnv('VITE_API_BASE_URL', 'https://audiosplitter-api.onrender.com///');
    expect(apiUrl('/api/health')).toBe(
      'https://audiosplitter-api.onrender.com/api/health',
    );
  });

  it('builds a ZIP link with optional selected indices', () => {
    expect(zipUrl('abc')).toBe(
      'http://127.0.0.1:8000/api/jobs/abc/download.zip',
    );
    const selected = zipUrl('abc', [1, 3]);
    expect(selected.endsWith('/api/jobs/abc/download.zip?indices=1%2C3')).toBe(
      true,
    );
    expect(new URL(selected).searchParams.get('indices')).toBe('1,3');
    expect(zipUrl('abc', [])).toBe(apiUrl('/api/jobs/abc/download.zip'));
  });
});

describe('createJob', () => {
  it('uploads FormData with progress and resolves the created job', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXMLHttpRequest);
    const file = new File(['audio-bytes'], 'lecture.mp3', {
      type: 'audio/mpeg',
    });
    const progress: number[] = [];

    const pending = createJob(
      {
        file,
        name: 'Biology / Cells',
        chunkMinutes: 10,
        pattern: '{name}_{index:03d}',
      },
      (percent) => progress.push(percent),
    );

    const xhr = FakeXMLHttpRequest.last;
    expect(xhr).not.toBeNull();
    assertXhr(xhr);
    expect(xhr.method).toBe('POST');
    expect(xhr.url).toBe('http://127.0.0.1:8000/api/jobs');
    expect(xhr.sentBody).toBeInstanceOf(FormData);

    const form = xhr.sentBody as FormData;
    expect(form.get('name')).toBe('Biology / Cells');
    expect(form.get('chunk_minutes')).toBe('10');
    expect(form.get('pattern')).toBe('{name}_{index:03d}');
    const sentFile = form.get('file');
    expect(sentFile).toBeInstanceOf(File);
    expect((sentFile as File).name).toBe('lecture.mp3');

    xhr.emitProgress(25, 100);
    xhr.emitProgress(100, 100);
    expect(progress).toEqual([25, 100]);

    xhr.succeed(sampleJob);
    await expect(pending).resolves.toEqual(sampleJob);
  });

  it('rejects with an ApiError carrying the server detail on 413', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXMLHttpRequest);
    const file = new File(['audio-bytes'], 'big.mp3', { type: 'audio/mpeg' });
    const pending = createJob({
      file,
      name: 'Big',
      chunkMinutes: 10,
      pattern: '{name}_{index:03d}',
    });

    const xhr = FakeXMLHttpRequest.last;
    assertXhr(xhr);
    xhr.fail(
      413,
      JSON.stringify({
        detail: 'File is too large. Maximum upload size is 400 MB.',
      }),
    );

    await expectApiError(pending, {
      status: 413,
      message: 'File is too large. Maximum upload size is 400 MB.',
    });
  });

  it('handles non-JSON error bodies and network failures', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXMLHttpRequest);
    const file = new File(['audio-bytes'], 'lecture.mp3', {
      type: 'audio/mpeg',
    });

    const nonJson = createJob({
      file,
      name: 'Lecture',
      chunkMinutes: 6,
      pattern: '{name}_{index:03d}',
    });
    const first = FakeXMLHttpRequest.last;
    assertXhr(first);
    first.fail(502, 'Bad Gateway');
    const gatewayError = await expectApiError(nonJson, {
      status: 502,
      message: /Bad Gateway/,
    });
    expect(gatewayError.name).toBe('ApiError');

    const offline = createJob({
      file,
      name: 'Lecture',
      chunkMinutes: 6,
      pattern: '{name}_{index:03d}',
    });
    const second = FakeXMLHttpRequest.last;
    assertXhr(second);
    second.networkError();
    await expectApiError(offline, { status: 0, message: /reach the server/i });
  });
});

function assertXhr(
  xhr: FakeXMLHttpRequest | null,
): asserts xhr is FakeXMLHttpRequest {
  if (!xhr) {
    throw new Error('XMLHttpRequest was not sent');
  }
}

describe('fetch-based endpoints', () => {
  it('getHealth returns parsed health data and forwards the abort signal', async () => {
    const fetchMock = vi.fn().mockResolvedValue(mockResponse(200, sampleHealth));
    vi.stubGlobal('fetch', fetchMock);
    const controller = new AbortController();

    await expect(getHealth(controller.signal)).resolves.toEqual(sampleHealth);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe('http://127.0.0.1:8000/api/health');
    expect(init.method).toBe('GET');
    expect(init.signal).toBe(controller.signal);
  });

  it('getJob returns the job or rejects with ApiError(404) using detail', async () => {
    const fetchMock = vi.fn().mockResolvedValue(mockResponse(200, sampleJob));
    vi.stubGlobal('fetch', fetchMock);

    await expect(getJob('job-abc123')).resolves.toEqual(sampleJob);
    expect(fetchMock).toHaveBeenCalledWith(
      'http://127.0.0.1:8000/api/jobs/job-abc123',
      expect.objectContaining({ method: 'GET' }),
    );

    fetchMock.mockResolvedValueOnce(
      mockResponse(404, {
        detail: 'Job not found or expired. Please upload the file again.',
      }),
    );
    await expectApiError(getJob('missing'), {
      status: 404,
      message: 'Job not found or expired. Please upload the file again.',
    });
  });

  it('getJob handles non-JSON error bodies', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(mockResponse(502, '<html>Bad Gateway</html>'));
    vi.stubGlobal('fetch', fetchMock);

    await expectApiError(getJob('job-abc123'), {
      status: 502,
      message: /Bad Gateway/,
    });
  });

  it('getHealth wraps network failures in ApiError(0)', async () => {
    const fetchMock = vi.fn().mockRejectedValue(new TypeError('Failed to fetch'));
    vi.stubGlobal('fetch', fetchMock);

    await expectApiError(getHealth(), { status: 0, message: /reach the server/i });
  });

  it('deleteJob resolves only on 204 and rejects otherwise', async () => {
    const fetchMock = vi.fn().mockResolvedValue(mockResponse(204, ''));
    vi.stubGlobal('fetch', fetchMock);

    await expect(deleteJob('job-abc123')).resolves.toBeUndefined();
    expect(fetchMock).toHaveBeenCalledWith(
      'http://127.0.0.1:8000/api/jobs/job-abc123',
      expect.objectContaining({ method: 'DELETE' }),
    );
    expect(fetchMock).toHaveBeenCalledTimes(1);

    fetchMock.mockResolvedValueOnce(
      mockResponse(500, { detail: 'Server exploded.' }),
    );
    await expectApiError(deleteJob('job-abc123'), {
      status: 500,
      message: 'Server exploded.',
    });

    fetchMock.mockResolvedValueOnce(mockResponse(200, {}));
    await expectApiError(deleteJob('job-abc123'), { status: 200 });
  });
});
