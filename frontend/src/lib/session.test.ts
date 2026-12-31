import { beforeEach, describe, expect, it } from 'vitest';

import type { SessionJob } from '../types';
import { loadSessionJobs, saveSessionJobs, SESSION_KEY } from './session';

const sampleJob: SessionJob = {
  id: 'job-abc123',
  title: 'Biology / Cells',
  createdAt: '2026-12-31T10:00:00.000Z',
  status: 'ready',
  chunkMinutes: 10,
  pattern: '{name}_{index:03d}',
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
  zipUrl: '/api/jobs/job-abc123/download.zip',
  error: null,
};

describe('session job storage', () => {
  beforeEach(() => {
    window.sessionStorage.clear();
  });

  it('returns an empty list when nothing is stored', () => {
    expect(loadSessionJobs()).toEqual([]);
  });

  it('saves and loads jobs round-trip under the versioned key', () => {
    saveSessionJobs([sampleJob]);
    expect(window.sessionStorage.getItem(SESSION_KEY)).toBeTruthy();
    expect(SESSION_KEY).toBe('audio-chunker-session-v1');
    expect(loadSessionJobs()).toEqual([sampleJob]);
  });

  it('returns an empty list for malformed JSON', () => {
    window.sessionStorage.setItem(SESSION_KEY, '{not valid json');
    expect(loadSessionJobs()).toEqual([]);
  });

  it('returns an empty list when stored data is not an array', () => {
    window.sessionStorage.setItem(SESSION_KEY, JSON.stringify({ id: 'x' }));
    expect(loadSessionJobs()).toEqual([]);
  });

  it('drops entries that are missing required fields', () => {
    window.sessionStorage.setItem(
      SESSION_KEY,
      JSON.stringify([sampleJob, { id: 'broken' }, null, 'nope']),
    );
    expect(loadSessionJobs()).toEqual([sampleJob]);
  });

  it('does not throw when saving fails', () => {
    const original = Storage.prototype.setItem;
    Storage.prototype.setItem = () => {
      throw new Error('quota exceeded');
    };
    try {
      expect(() => saveSessionJobs([sampleJob])).not.toThrow();
    } finally {
      Storage.prototype.setItem = original;
    }
  });
});
