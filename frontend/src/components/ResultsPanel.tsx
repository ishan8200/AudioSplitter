import { apiUrl } from '../lib/api';
import { formatBytes, formatClock, formatDuration } from '../lib/format';
import type { SessionJob } from '../types';

export interface ResultsPanelProps {
  job: SessionJob;
  selected: Set<number>;
  onToggle: (index: number) => void;
  onToggleAll: () => void;
  onDownloadSelected: () => void;
  onDownloadAll: () => void;
  onRemove: () => void;
}

function SourceSummary({ job }: { job: SessionJob }) {
  const source = job.source;
  return (
    <dl className="source-summary">
      {source ? (
        <>
          <div>
            <dt>Source file</dt>
            <dd>{source.filename}</dd>
          </div>
          <div>
            <dt>Duration</dt>
            <dd>
              {source.duration_seconds !== null
                ? formatDuration(source.duration_seconds)
                : 'Unknown'}
            </dd>
          </div>
        </>
      ) : null}
      <div>
        <dt>Chunk length</dt>
        <dd>{job.chunkMinutes} min</dd>
      </div>
      <div>
        <dt>Chunks</dt>
        <dd>{job.chunks.length}</dd>
      </div>
    </dl>
  );
}

export function ResultsPanel({
  job,
  selected,
  onToggle,
  onToggleAll,
  onDownloadSelected,
  onDownloadAll,
  onRemove,
}: ResultsPanelProps) {
  if (job.status === 'expired') {
    return (
      <section className="card results-panel" aria-label="Chunk results">
        <div className="result-header">
          <div>
            <p className="eyebrow">Results</p>
            <h2>{job.title}</h2>
          </div>
          <span className="status-chip status-expired">Expired</span>
        </div>
        <div className="empty-state">
          <p className="empty-title">This job has expired.</p>
          <p>
            The files were temporary and are no longer available on the server.
            Please upload the audio again to split it.
          </p>
          <button type="button" className="button button-secondary" onClick={onRemove}>
            Remove from session
          </button>
        </div>
      </section>
    );
  }

  if (job.status === 'failed') {
    return (
      <section className="card results-panel" aria-label="Chunk results">
        <div className="result-header">
          <div>
            <p className="eyebrow">Results</p>
            <h2>{job.title}</h2>
          </div>
          <span className="status-chip status-failed">Failed</span>
        </div>
        <div className="empty-state empty-failed">
          <p className="empty-title">We could not split this recording.</p>
          <p role="alert">{job.error || 'Something went wrong while splitting the file.'}</p>
          <button type="button" className="button button-secondary" onClick={onRemove}>
            Remove and upload again
          </button>
        </div>
      </section>
    );
  }

  if (job.status === 'queued' || job.status === 'processing') {
    const isQueued = job.status === 'queued';
    return (
      <section className="card results-panel" aria-label="Chunk results">
        <div className="result-header">
          <div>
            <p className="eyebrow">Results</p>
            <h2>{job.title}</h2>
          </div>
          <span className={`status-chip status-${job.status}`}>
            {isQueued ? 'Queued' : 'Processing'}
          </span>
        </div>
        <div className="working-state" role="status">
          <span className="spinner" aria-hidden="true" />
          <div>
            <p className="empty-title">
              {isQueued ? 'Queued for splitting' : 'Processing your recording'}
            </p>
            <p>
              {isQueued
                ? 'Another recording is being split. Yours will start in a moment.'
                : 'Splitting and reading each chunk. This can take a little while for long recordings.'}
            </p>
          </div>
        </div>
      </section>
    );
  }

  const allSelected =
    job.chunks.length > 0 && job.chunks.every((chunk) => selected.has(chunk.index));

  return (
    <section className="card results-panel" aria-label="Chunk results">
      <div className="result-header">
        <div>
          <p className="eyebrow">Results</p>
          <h2>{job.title}</h2>
        </div>
        <span className="status-chip status-ready">Ready</span>
      </div>

      <SourceSummary job={job} />

      <div className="result-actions">
        <button
          type="button"
          className="button button-primary"
          onClick={onDownloadAll}
        >
          Download all (.zip)
        </button>
        <button
          type="button"
          className="button button-secondary"
          onClick={onDownloadSelected}
          disabled={selected.size === 0}
        >
          Download selected (.zip)
        </button>
        <button
          type="button"
          className="button button-quiet result-remove"
          onClick={onRemove}
        >
          Remove from session
        </button>
      </div>

      <p className="result-note">
        Every ZIP includes a manifest.csv listing chunk times and sizes. These
        files are temporary — download what you need now.
      </p>

      <div className="chunk-toolbar">
        <label className="select-all">
          <input
            type="checkbox"
            aria-label="Select all chunks"
            checked={allSelected}
            onChange={onToggleAll}
          />
          <span>
            Select all ({selected.size} of {job.chunks.length} selected)
          </span>
        </label>
      </div>

      <ul className="chunk-list">
        {job.chunks.map((chunk) => (
          <li
            key={chunk.index}
            className={`chunk-row${selected.has(chunk.index) ? ' is-selected' : ''}`}
            role="group"
            aria-label={chunk.filename}
          >
            <div className="chunk-main">
              <input
                type="checkbox"
                className="chunk-checkbox"
                aria-label={`Select ${chunk.filename}`}
                checked={selected.has(chunk.index)}
                onChange={() => onToggle(chunk.index)}
              />
              <span className="chunk-index" aria-hidden="true">
                {String(chunk.index).padStart(2, '0')}
              </span>
              <div className="chunk-info">
                <p className="chunk-filename">{chunk.filename}</p>
                <p className="chunk-meta">
                  <span>
                    {formatClock(chunk.start_seconds)} – {formatClock(chunk.end_seconds)}
                  </span>
                  <span>{formatClock(chunk.duration_seconds)} long</span>
                  <span>{formatBytes(chunk.size_bytes)}</span>
                </p>
              </div>
              <a
                className="button button-secondary button-small chunk-download"
                href={apiUrl(chunk.download_url)}
                aria-label={`Download ${chunk.filename}`}
              >
                Download
              </a>
            </div>
            <audio
              className="chunk-audio"
              controls
              preload="none"
              src={apiUrl(chunk.audio_url)}
            >
              Your browser does not support audio playback.
            </audio>
          </li>
        ))}
      </ul>
    </section>
  );
}
