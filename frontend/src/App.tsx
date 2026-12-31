import { useEffect, useRef, useState } from 'react';

import { ResultsPanel } from './components/ResultsPanel';
import { SessionRail } from './components/SessionRail';
import { UploadPanel } from './components/UploadPanel';
import {
  ApiError,
  createJob,
  deleteJob,
  getHealth,
  getJob,
  zipUrl,
} from './lib/api';
import { validatePattern } from './lib/naming';
import { loadSessionJobs, saveSessionJobs } from './lib/session';
import type { Health, Job, SessionJob } from './types';

export const POLL_INTERVAL_MS = 2000;

type HealthState = 'checking' | 'awake' | 'error';

interface InitialSession {
  jobs: SessionJob[];
  selectedId: string | null;
}

function readInitialSession(): InitialSession {
  const jobs = loadSessionJobs();
  return { jobs, selectedId: jobs[0]?.id ?? null };
}

function sessionFromJob(job: Job): SessionJob {
  return {
    id: job.id,
    title: job.title,
    createdAt: job.created_at,
    status: job.status,
    chunkMinutes: job.chunk_minutes,
    pattern: job.pattern,
    source: job.source,
    chunks: job.chunks,
    zipUrl: job.zip_url,
    error: job.error,
  };
}

function fileStem(filename: string): string {
  const base = filename.replace(/\\/g, '/').split('/').pop() ?? filename;
  const dot = base.lastIndexOf('.');
  return (dot > 0 ? base.slice(0, dot) : base).trim();
}

function isAbort(error: unknown): boolean {
  return (
    typeof error === 'object' &&
    error !== null &&
    'name' in error &&
    (error as { name?: unknown }).name === 'AbortError'
  );
}

function triggerDownload(url: string): void {
  const link = document.createElement('a');
  link.href = url;
  link.rel = 'noopener';
  document.body.appendChild(link);
  link.click();
  link.remove();
}

export default function App() {
  const [initial] = useState<InitialSession>(readInitialSession);
  const [healthState, setHealthState] = useState<HealthState>('checking');
  const [health, setHealth] = useState<Health | null>(null);
  const [healthAttempt, setHealthAttempt] = useState(0);

  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState('');
  const [nameTouched, setNameTouched] = useState(false);
  const [chunkMinutes, setChunkMinutes] = useState(10);
  const [pattern, setPattern] = useState('{name}_{index:03d}');
  const [durationSeconds, setDurationSeconds] = useState<number | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [uploadPercent, setUploadPercent] = useState<number | null>(null);
  const [formError, setFormError] = useState<string | null>(null);

  const [jobs, setJobs] = useState<SessionJob[]>(initial.jobs);
  const [selectedId, setSelectedId] = useState<string | null>(initial.selectedId);
  const [selectedChunks, setSelectedChunks] = useState<Set<number>>(new Set());

  const freshIdsRef = useRef<Set<string>>(new Set());

  const selectedJob = jobs.find((job) => job.id === selectedId) ?? null;
  const selectedStatus = selectedJob?.status;

  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();
    setHealthState('checking');
    getHealth(controller.signal)
      .then((result) => {
        if (cancelled) {
          return;
        }
        setHealth(result);
        setHealthState('awake');
      })
      .catch((error: unknown) => {
        if (cancelled || isAbort(error)) {
          return;
        }
        setHealthState('error');
      });
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [healthAttempt]);

  useEffect(() => {
    saveSessionJobs(jobs);
  }, [jobs]);

  useEffect(() => {
    setDurationSeconds(null);
    if (!file || typeof URL.createObjectURL !== 'function') {
      return;
    }
    const objectUrl = URL.createObjectURL(file);
    const audio = document.createElement('audio');
    let cancelled = false;
    const handleLoaded = () => {
      if (!cancelled && Number.isFinite(audio.duration) && audio.duration > 0) {
        setDurationSeconds(audio.duration);
      }
    };
    audio.preload = 'metadata';
    audio.addEventListener('loadedmetadata', handleLoaded);
    audio.src = objectUrl;
    return () => {
      cancelled = true;
      audio.removeEventListener('loadedmetadata', handleLoaded);
      audio.removeAttribute('src');
      URL.revokeObjectURL(objectUrl);
    };
  }, [file]);

  function applyJobToSession(job: Job) {
    const updated = sessionFromJob(job);
    setJobs((previous) =>
      previous.map((item) => (item.id === job.id ? updated : item)),
    );
  }

  function markExpired(id: string) {
    setJobs((previous) =>
      previous.map((item) =>
        item.id === id ? { ...item, status: 'expired', chunks: [] } : item,
      ),
    );
  }

  // Refresh a selected job from the session (mount, reload, or switching jobs)
  // so missing/expired jobs are detected. Newly uploaded jobs are polled below.
  useEffect(() => {
    if (!selectedId) {
      return;
    }
    if (freshIdsRef.current.has(selectedId)) {
      freshIdsRef.current.delete(selectedId);
      return;
    }
    let cancelled = false;
    getJob(selectedId)
      .then((updated) => {
        if (!cancelled) {
          applyJobToSession(updated);
        }
      })
      .catch((error: unknown) => {
        if (cancelled) {
          return;
        }
        if (error instanceof ApiError && error.status === 404) {
          markExpired(selectedId);
        }
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedId]);

  // Poll the selected job while it is queued or processing. One interval,
  // guarded against overlapping requests, cleared on terminal/expired states.
  useEffect(() => {
    if (
      !selectedId ||
      (selectedStatus !== 'queued' && selectedStatus !== 'processing')
    ) {
      return;
    }
    const id = selectedId;
    let cancelled = false;
    let inFlight = false;

    const timer = window.setInterval(() => {
      if (cancelled || inFlight) {
        return;
      }
      inFlight = true;
      getJob(id)
        .then((updated) => {
          if (!cancelled) {
            applyJobToSession(updated);
          }
        })
        .catch((error: unknown) => {
          if (cancelled) {
            return;
          }
          if (error instanceof ApiError && error.status === 404) {
            markExpired(id);
          }
        })
        .finally(() => {
          inFlight = false;
        });
    }, POLL_INTERVAL_MS);

    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedId, selectedStatus]);

  useEffect(() => {
    setSelectedChunks(new Set());
  }, [selectedId]);

  function handleFileChange(next: File | null) {
    setFile(next);
    setFormError(null);
    if (next && !nameTouched) {
      setName(fileStem(next.name));
    }
  }

  function handleNameChange(value: string) {
    setName(value);
    setNameTouched(true);
  }

  async function handleSubmit() {
    if (submitting) {
      return;
    }
    if (!file) {
      setFormError('Choose an audio file to upload.');
      return;
    }
    const trimmedName = name.trim();
    if (!trimmedName) {
      setFormError('Enter a name for this recording.');
      return;
    }
    if (!Number.isFinite(chunkMinutes) || chunkMinutes < 1 || chunkMinutes > 120) {
      setFormError('Chunk length must be between 1 and 120 minutes.');
      return;
    }
    const patternError = validatePattern(pattern);
    if (patternError) {
      setFormError(patternError);
      return;
    }
    if (healthState !== 'awake') {
      setFormError('The server is not ready yet. Please wait a moment.');
      return;
    }

    setSubmitting(true);
    setUploadPercent(0);
    setFormError(null);
    try {
      const created = await createJob(
        {
          file,
          name: trimmedName,
          chunkMinutes,
          pattern,
        },
        (percent) => setUploadPercent(percent),
      );
      freshIdsRef.current.add(created.id);
      const sessionJob = sessionFromJob(created);
      setJobs((previous) => [
        sessionJob,
        ...previous.filter((item) => item.id !== created.id),
      ]);
      setSelectedId(created.id);
      setFile(null);
      setFormError(null);
    } catch (error: unknown) {
      if (error instanceof ApiError) {
        setFormError(error.message);
      } else {
        setFormError('Could not upload the recording. Please try again.');
      }
    } finally {
      setSubmitting(false);
      setUploadPercent(null);
    }
  }

  function handleSelect(id: string) {
    setSelectedId(id);
  }

  function handleRemove(id: string) {
    const target = jobs.find((job) => job.id === id);
    const remaining = jobs.filter((job) => job.id !== id);
    setJobs(remaining);
    if (selectedId === id) {
      setSelectedId(remaining[0]?.id ?? null);
    }
    if (target && target.status !== 'expired') {
      deleteJob(id).catch(() => {
        // The job may already be gone (for example after a server restart).
      });
    }
  }

  function handleToggle(index: number) {
    setSelectedChunks((previous) => {
      const next = new Set(previous);
      if (next.has(index)) {
        next.delete(index);
      } else {
        next.add(index);
      }
      return next;
    });
  }

  function handleToggleAll() {
    if (!selectedJob) {
      return;
    }
    setSelectedChunks((previous) => {
      const allSelected =
        selectedJob.chunks.length > 0 &&
        selectedJob.chunks.every((chunk) => previous.has(chunk.index));
      if (allSelected) {
        return new Set();
      }
      return new Set(selectedJob.chunks.map((chunk) => chunk.index));
    });
  }

  function handleDownloadAll() {
    if (!selectedJob) {
      return;
    }
    triggerDownload(zipUrl(selectedJob.id));
  }

  function handleDownloadSelected() {
    if (!selectedJob || selectedChunks.size === 0) {
      return;
    }
    triggerDownload(zipUrl(selectedJob.id, Array.from(selectedChunks)));
  }

  let uploadDisabledReason: string | null = null;
  if (healthState === 'checking') {
    uploadDisabledReason = 'Waking the server, up to a minute…';
  } else if (healthState === 'error') {
    uploadDisabledReason =
      'The server could not be reached. Retry above before splitting.';
  }

  return (
    <div className="app-shell">
      <header className="masthead">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true">
            ✂
          </span>
          <div>
            <p className="eyebrow">Field notes for long recordings</p>
            <h1>Audio Chunker</h1>
            <p className="tagline">
              Split a recording into 6- or 10-minute study chunks, preview them
              in place, and download named files with a manifest.
            </p>
          </div>
        </div>
        <div className={`server-status server-${healthState}`} aria-live="polite">
          <span className="status-dot" aria-hidden="true" />
          {healthState === 'checking' ? (
            <span>Waking the server…</span>
          ) : null}
          {healthState === 'awake' ? (
            <span>
              Server ready
              {health ? ` · uploads up to ${health.max_upload_mb} MB` : ''}
            </span>
          ) : null}
          {healthState === 'error' ? (
            <>
              <span>Couldn’t reach the server</span>
              <button
                type="button"
                className="button button-secondary button-small"
                onClick={() => setHealthAttempt((attempt) => attempt + 1)}
              >
                Retry
              </button>
            </>
          ) : null}
        </div>
      </header>

      <main className="workspace">
        <div className="primary-column">
          <UploadPanel
            file={file}
            name={name}
            onFileChange={handleFileChange}
            onNameChange={handleNameChange}
            chunkMinutes={chunkMinutes}
            onChunkMinutesChange={setChunkMinutes}
            pattern={pattern}
            onPatternChange={setPattern}
            onClearFile={() => handleFileChange(null)}
            onSubmit={() => {
              void handleSubmit();
            }}
            submitting={submitting}
            disabledReason={uploadDisabledReason}
            durationSeconds={durationSeconds}
            uploadPercent={uploadPercent}
          />

          {formError ? (
            <p className="notice notice-error" role="alert">
              {formError}
            </p>
          ) : null}

          {selectedJob ? (
            <ResultsPanel
              job={selectedJob}
              selected={selectedChunks}
              onToggle={handleToggle}
              onToggleAll={handleToggleAll}
              onDownloadSelected={handleDownloadSelected}
              onDownloadAll={handleDownloadAll}
              onRemove={() => handleRemove(selectedJob.id)}
            />
          ) : (
            <section className="card empty-results" aria-label="Chunk results">
              <p className="eyebrow">Results</p>
              <h2>Your chunks will appear here</h2>
              <p>
                Upload a recording above, choose a chunk length, and split it.
                You can preview each chunk before downloading.
              </p>
            </section>
          )}
        </div>

        <SessionRail
          jobs={jobs}
          selectedId={selectedId}
          onSelect={handleSelect}
          onRemove={handleRemove}
        />
      </main>

      <footer className="footer">
        <p>
          A temporary converter: files are kept only for a short time and may be
          cleared when the server sleeps or restarts. No account is needed.
        </p>
      </footer>
    </div>
  );
}
