import type { SessionJob, SessionStatus } from '../types';

export interface SessionRailProps {
  jobs: SessionJob[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  onRemove: (id: string) => void;
}

const STATUS_LABEL: Record<SessionStatus, string> = {
  queued: 'Queued',
  processing: 'Processing',
  ready: 'Ready',
  failed: 'Failed',
  expired: 'Expired',
};

function formatTimestamp(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return '';
  }
  return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

export function SessionRail({
  jobs,
  selectedId,
  onSelect,
  onRemove,
}: SessionRailProps) {
  return (
    <aside className="session-rail" aria-label="This session">
      <div className="rail-heading">
        <p className="eyebrow">Temporary workspace</p>
        <h2>This session</h2>
      </div>
      <p className="rail-notice">
        Files are temporary and stay on the server for a short time. Download
        what you need now.
      </p>

      {jobs.length === 0 ? (
        <p className="rail-empty">
          Recordings you split appear here so you can come back to them during
          this browser session.
        </p>
      ) : (
        <ul className="rail-list">
          {jobs.map((job) => {
            const isSelected = job.id === selectedId;
            return (
              <li
                key={job.id}
                className={`rail-item${isSelected ? ' is-selected' : ''}${
                  job.status === 'expired' ? ' is-expired' : ''
                }`}
              >
                <button
                  type="button"
                  className="rail-select"
                  aria-current={isSelected ? 'true' : undefined}
                  onClick={() => onSelect(job.id)}
                >
                  <span className="rail-title">{job.title}</span>
                  <span className="rail-meta">
                    <span className={`status-chip status-${job.status}`}>
                      {STATUS_LABEL[job.status]}
                    </span>
                    <span className="rail-time">{formatTimestamp(job.createdAt)}</span>
                  </span>
                </button>
                <button
                  type="button"
                  className="rail-remove"
                  aria-label={`Remove ${job.title} from session`}
                  title="Remove from session"
                  onClick={() => onRemove(job.id)}
                >
                  ×
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </aside>
  );
}
