import { act, fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { Health, Job, SessionJob } from './types';
import { SESSION_KEY } from './lib/session';
import App from './App';
import {
  ApiError,
  createJob,
  deleteJob,
  getHealth,
  getJob,
} from './lib/api';

vi.mock('./lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./lib/api')>();
  return {
    ...actual,
    getHealth: vi.fn(),
    createJob: vi.fn(),
    getJob: vi.fn(),
    deleteJob: vi.fn(),
  };
});

const mockGetHealth = vi.mocked(getHealth);
const mockCreateJob = vi.mocked(createJob);
const mockGetJob = vi.mocked(getJob);
const mockDeleteJob = vi.mocked(deleteJob);

const health: Health = {
  status: 'ok',
  max_upload_mb: 400,
  supported_extensions: ['.mp3', '.m4a', '.wav', '.ogg', '.aac', '.flac'],
};

function makeJob(overrides: Partial<Job> = {}): Job {
  return {
    id: 'job-abc123',
    title: 'Biology Cells',
    status: 'ready',
    error: null,
    chunk_minutes: 10,
    pattern: '{name}_{index:03d}',
    created_at: '2026-12-31T10:00:00.000Z',
    last_accessed_at: '2026-12-31T10:00:05.000Z',
    source: {
      filename: 'lecture.mp3',
      size_bytes: 204800,
      duration_seconds: 130,
    },
    chunks: [
      {
        index: 1,
        filename: 'Biology Cells_001.mp3',
        start_seconds: 0,
        end_seconds: 120,
        duration_seconds: 120,
        size_bytes: 100000,
        audio_url: '/api/jobs/job-abc123/chunks/1',
        download_url: '/api/jobs/job-abc123/chunks/1?download=1',
      },
      {
        index: 2,
        filename: 'Biology Cells_002.mp3',
        start_seconds: 120,
        end_seconds: 130,
        duration_seconds: 10,
        size_bytes: 2000,
        audio_url: '/api/jobs/job-abc123/chunks/2',
        download_url: '/api/jobs/job-abc123/chunks/2?download=1',
      },
    ],
    zip_url: '/api/jobs/job-abc123/download.zip',
    ...overrides,
  };
}

function toSessionJob(job: Job, status: SessionJob['status'] = job.status): SessionJob {
  return {
    id: job.id,
    title: job.title,
    createdAt: job.created_at,
    status,
    chunkMinutes: job.chunk_minutes,
    pattern: job.pattern,
    source: job.source,
    chunks: job.chunks,
    zipUrl: job.zip_url,
    error: job.error,
  };
}

async function flushPromises(rounds = 4): Promise<void> {
  for (let index = 0; index < rounds; index += 1) {
    await act(async () => {
      await Promise.resolve();
    });
  }
}

beforeEach(() => {
  window.sessionStorage.clear();
  vi.clearAllMocks();
  Object.defineProperty(URL, 'createObjectURL', {
    configurable: true,
    writable: true,
    value: vi.fn(() => 'blob:test-audio'),
  });
  Object.defineProperty(URL, 'revokeObjectURL', {
    configurable: true,
    writable: true,
    value: vi.fn(),
  });
  mockGetHealth.mockResolvedValue(health);
  mockDeleteJob.mockResolvedValue(undefined);
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe('App', () => {
  it('shows the waking notice while health is pending, then ready', async () => {
    let resolveHealth!: (value: Health) => void;
    mockGetHealth.mockReturnValue(
      new Promise<Health>((resolve) => {
        resolveHealth = resolve;
      }),
    );

    render(<App />);
    expect(screen.getByText(/waking the server, up to a minute/i)).toBeInTheDocument();

    await act(async () => {
      resolveHealth(health);
      await Promise.resolve();
    });

    expect(screen.getByText(/server ready/i)).toBeInTheDocument();
  });

  it('uploads a named file, polls until ready, shows results, and saves the session', async () => {
    vi.useFakeTimers();
    const queuedJob = makeJob({ status: 'queued', chunks: [], error: null });
    const readyJob = makeJob();
    mockCreateJob.mockResolvedValue(queuedJob);
    mockGetJob.mockResolvedValue(readyJob);

    const { container } = render(<App />);
    await flushPromises();

    const file = new File(['audio-bytes'], 'lecture.mp3', { type: 'audio/mpeg' });
    const fileInput = screen.getByLabelText(/choose audio file/i);
    fireEvent.change(fileInput, { target: { files: [file] } });

    const nameInput = screen.getByLabelText(/^name$/i);
    expect(nameInput).toHaveValue('lecture');

    fireEvent.click(screen.getByRole('button', { name: /split audio/i }));
    await flushPromises();

    expect(mockCreateJob).toHaveBeenCalledTimes(1);
    const input = mockCreateJob.mock.calls[0]?.[0];
    expect(input?.file).toBe(file);
    expect(input?.name).toBe('lecture');
    expect(input?.chunkMinutes).toBe(10);
    expect(input?.pattern).toBe('{name}_{index:03d}');
    expect(screen.getByRole('status')).toHaveTextContent(/queued/i);
    expect(container.querySelectorAll('audio')).toHaveLength(0);

    const savedAfterUpload = JSON.parse(
      window.sessionStorage.getItem(SESSION_KEY) ?? '[]',
    ) as SessionJob[];
    expect(savedAfterUpload).toHaveLength(1);
    expect(savedAfterUpload[0]?.status).toBe('queued');

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000);
    });
    await flushPromises();

    expect(mockGetJob).toHaveBeenCalledWith('job-abc123');
    expect(screen.getByText('Biology Cells_001.mp3')).toBeInTheDocument();
    expect(screen.getByText('Biology Cells_002.mp3')).toBeInTheDocument();
    expect(container.querySelectorAll('audio')).toHaveLength(2);

    const savedAfterReady = JSON.parse(
      window.sessionStorage.getItem(SESSION_KEY) ?? '[]',
    ) as SessionJob[];
    expect(savedAfterReady[0]?.status).toBe('ready');
  });

  it('marks a stored job as expired when the refresh returns 404', async () => {
    const stored = toSessionJob(makeJob());
    window.sessionStorage.setItem(SESSION_KEY, JSON.stringify([stored]));
    mockGetJob.mockRejectedValue(new ApiError('Job not found or expired.', 404));

    const { container } = render(<App />);
    await flushPromises();

    expect(screen.getAllByText(/expired/i).length).toBeGreaterThan(0);
    expect(screen.getByText(/upload.*again/i)).toBeInTheDocument();
    expect(container.querySelectorAll('audio')).toHaveLength(0);

    const saved = JSON.parse(
      window.sessionStorage.getItem(SESSION_KEY) ?? '[]',
    ) as SessionJob[];
    expect(saved[0]?.status).toBe('expired');
  });

  it('shows a different job when selected from the session rail', async () => {
    const user = userEvent.setup();
    const jobA = makeJob({
      id: 'job-a',
      title: 'Job A',
      chunks: [
        {
          index: 1,
          filename: 'Job A_001.mp3',
          start_seconds: 0,
          end_seconds: 10,
          duration_seconds: 10,
          size_bytes: 1000,
          audio_url: '/api/jobs/job-a/chunks/1',
          download_url: '/api/jobs/job-a/chunks/1?download=1',
        },
      ],
    });
    const jobB = makeJob({
      id: 'job-b',
      title: 'Job B',
      chunks: [
        {
          index: 1,
          filename: 'Job B_001.mp3',
          start_seconds: 0,
          end_seconds: 20,
          duration_seconds: 20,
          size_bytes: 2000,
          audio_url: '/api/jobs/job-b/chunks/1',
          download_url: '/api/jobs/job-b/chunks/1?download=1',
        },
      ],
    });
    window.sessionStorage.setItem(
      SESSION_KEY,
      JSON.stringify([toSessionJob(jobA), toSessionJob(jobB)]),
    );
    mockGetJob.mockImplementation(async (id: string) => (id === 'job-a' ? jobA : jobB));

    render(<App />);
    await flushPromises();

    expect(screen.getByText('Job A_001.mp3')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /^Job B/ }));
    await flushPromises();

    expect(mockGetJob).toHaveBeenCalledWith('job-b');
    expect(screen.getByText('Job B_001.mp3')).toBeInTheDocument();
    expect(screen.queryByText('Job A_001.mp3')).not.toBeInTheDocument();
  });
});
