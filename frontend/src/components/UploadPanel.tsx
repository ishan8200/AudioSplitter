import { useRef, useState, type ChangeEvent, type DragEvent, type FormEvent } from 'react';

import { estimateChunks, formatBytes, formatClock } from '../lib/format';
import { renderChunkFilename, validatePattern } from '../lib/naming';

type Preset = '6' | '10' | 'custom';

export interface UploadPanelProps {
  file: File | null;
  name: string;
  onFileChange: (file: File | null) => void;
  onNameChange: (name: string) => void;
  chunkMinutes: number;
  onChunkMinutesChange: (minutes: number) => void;
  pattern: string;
  onPatternChange: (pattern: string) => void;
  onClearFile: () => void;
  onSubmit: () => void;
  submitting: boolean;
  disabledReason: string | null;
  durationSeconds?: number | null;
  uploadPercent?: number | null;
}

const MAX_NAME_LENGTH = 200;
const DEFAULT_MINUTES = 10;

function extensionOf(filename: string): string {
  const dot = filename.lastIndexOf('.');
  if (dot <= 0) {
    return '.mp3';
  }
  return filename.slice(dot).toLowerCase();
}

function formatMinutes(minutes: number): string {
  return String(Number(minutes.toFixed(2)));
}

function initialPreset(minutes: number): Preset {
  if (minutes === 6) {
    return '6';
  }
  if (minutes === 10) {
    return '10';
  }
  return 'custom';
}

export function UploadPanel({
  file,
  name,
  onFileChange,
  onNameChange,
  chunkMinutes,
  onChunkMinutesChange,
  pattern,
  onPatternChange,
  onClearFile,
  onSubmit,
  submitting,
  disabledReason,
  durationSeconds = null,
  uploadPercent = null,
}: UploadPanelProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [preset, setPreset] = useState<Preset>(() => initialPreset(chunkMinutes));
  const [dragging, setDragging] = useState(false);

  const patternError = validatePattern(pattern);
  const chunkValid =
    Number.isFinite(chunkMinutes) && chunkMinutes >= 1 && chunkMinutes <= 120;
  const nameValid = name.trim().length > 0 && name.trim().length <= MAX_NAME_LENGTH;
  const canSubmit =
    Boolean(file) &&
    nameValid &&
    chunkValid &&
    !patternError &&
    !submitting &&
    !disabledReason;

  const extension = file ? extensionOf(file.name) : '.mp3';
  const previewNames: string[] = [];
  if (!patternError) {
    try {
      const previewName = name.trim() ? name : 'audio';
      const previewMinutes = chunkValid ? chunkMinutes : DEFAULT_MINUTES;
      for (const index of [1, 2]) {
        previewNames.push(
          renderChunkFilename(pattern, previewName, index, previewMinutes, extension),
        );
      }
    } catch {
      // Validation already surfaced the error; skip previews if rendering fails.
    }
  }

  const estimate =
    durationSeconds !== null && durationSeconds > 0 && chunkValid
      ? estimateChunks(durationSeconds, chunkMinutes)
      : null;

  const progress = Math.max(0, Math.min(100, Math.round(uploadPercent ?? 0)));

  function handleFileInput(event: ChangeEvent<HTMLInputElement>) {
    const next = event.target.files?.[0] ?? null;
    if (next) {
      onFileChange(next);
    }
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragging(false);
    const next = event.dataTransfer.files?.[0] ?? null;
    if (next) {
      onFileChange(next);
    }
  }

  function handlePreset(next: Preset) {
    setPreset(next);
    if (next === '6') {
      onChunkMinutesChange(6);
    } else if (next === '10') {
      onChunkMinutesChange(10);
    }
  }

  function handleCustomChange(value: string) {
    if (value.trim() === '') {
      onChunkMinutesChange(Number.NaN);
      return;
    }
    const parsed = Number(value);
    onChunkMinutesChange(Number.isNaN(parsed) ? Number.NaN : parsed);
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canSubmit) {
      return;
    }
    onSubmit();
  }

  return (
    <form className="card upload-panel" onSubmit={handleSubmit} noValidate>
      <div className="card-heading">
        <p className="eyebrow">Step one</p>
        <h2>Upload a recording</h2>
        <p className="card-subtitle">
          Pick a lecture, meeting, or voice memo. It is split into evenly sized
          chunks you can preview and download.
        </p>
      </div>

      <div className="upload-grid">
        <div
          className={`drop-zone${dragging ? ' is-dragging' : ''}${file ? ' has-file' : ''}`}
          data-testid="drop-zone"
          onDragEnter={(event) => {
            event.preventDefault();
            setDragging(true);
          }}
          onDragOver={(event) => event.preventDefault()}
          onDragLeave={() => setDragging(false)}
          onDrop={handleDrop}
        >
          <input
            ref={inputRef}
            id="audio-file"
            className="sr-only"
            type="file"
            aria-label="Choose audio file"
            accept=".mp3,.m4a,.wav,.ogg,.aac,.flac,audio/*"
            onChange={handleFileInput}
          />
          {file ? (
            <div className="file-summary">
              <span className="file-badge" aria-hidden="true">
                ♪
              </span>
              <span className="file-meta">
                <strong>{file.name}</strong>
                <span>
                  {formatBytes(file.size)} · {extension.slice(1).toUpperCase()}
                </span>
              </span>
              <button
                type="button"
                className="button button-quiet button-small"
                onClick={() => {
                  onClearFile();
                  if (inputRef.current) {
                    inputRef.current.value = '';
                  }
                }}
              >
                Clear file
              </button>
            </div>
          ) : (
            <div className="drop-copy">
              <span className="drop-icon" aria-hidden="true">
                ⇪
              </span>
              <p>Drag and drop an audio file here</p>
              <p className="drop-hint">MP3, M4A, WAV, OGG, AAC, or FLAC</p>
              <button
                type="button"
                className="button button-secondary"
                onClick={() => inputRef.current?.click()}
              >
                Browse files
              </button>
            </div>
          )}
        </div>

        <div className="field name-field">
          <label htmlFor="recording-name">Name</label>
          <input
            id="recording-name"
            name="name"
            type="text"
            required
            maxLength={MAX_NAME_LENGTH}
            placeholder="e.g. Biology — Cell Structure"
            value={name}
            onChange={(event) => onNameChange(event.target.value)}
            aria-describedby="recording-name-hint"
          />
          <p id="recording-name-hint" className="field-hint">
            Required. Used as the job title, the {'{name}'} token in chunk
            filenames, and the ZIP archive name.
          </p>
        </div>
      </div>

      {file ? (
        <div className="file-duration">
          {durationSeconds !== null && durationSeconds > 0 ? (
            <span>Duration read: {formatClock(durationSeconds)}</span>
          ) : (
            <span>Reading file duration in your browser…</span>
          )}
        </div>
      ) : null}

      <fieldset className="field chunk-field">
        <legend>Chunk length</legend>
        <div className="preset-row" role="group" aria-label="Chunk length presets">
          {(['6', '10', 'custom'] as Preset[]).map((option) => (
            <button
              key={option}
              type="button"
              className={`preset-button${preset === option ? ' is-active' : ''}`}
              aria-pressed={preset === option}
              onClick={() => handlePreset(option)}
            >
              {option === '6' ? '6 min' : option === '10' ? '10 min' : 'Custom'}
            </button>
          ))}
          {preset === 'custom' ? (
            <span className="custom-minutes">
              <input
                type="number"
                aria-label="Custom chunk length in minutes"
                min={1}
                max={120}
                step={0.5}
                value={Number.isFinite(chunkMinutes) ? chunkMinutes : ''}
                onChange={(event) => handleCustomChange(event.target.value)}
                aria-invalid={!chunkValid}
              />
              <span className="custom-unit">min</span>
            </span>
          ) : null}
        </div>
        {!chunkValid ? (
          <p className="field-error" role="alert">
            Chunk length must be between 1 and 120 minutes.
          </p>
        ) : (
          <p className="field-hint">
            Choose 6 or 10 minutes, or a custom length from 1 to 120 minutes.
          </p>
        )}
      </fieldset>

      <div className="field pattern-field">
        <label htmlFor="naming-pattern">Naming pattern</label>
        <input
          id="naming-pattern"
          name="pattern"
          type="text"
          spellCheck={false}
          value={pattern}
          onChange={(event) => onPatternChange(event.target.value)}
          aria-invalid={Boolean(patternError)}
          aria-describedby={patternError ? 'pattern-error pattern-tokens' : 'pattern-tokens'}
        />
        {patternError ? (
          <p id="pattern-error" className="field-error" role="alert">
            {patternError}
          </p>
        ) : null}
        <p id="pattern-tokens" className="field-hint">
          Tokens: {'{name}'}, {'{index}'} or {'{index:03d}'} (width 1–6), and{' '}
          {'{minutes}'}. {'{index}'} is required.
        </p>
      </div>

      {previewNames.length > 0 ? (
        <div className="preview-block" aria-label="Filename preview">
          <p className="preview-label">Filename preview</p>
          <ul className="preview-list">
            {previewNames.map((preview) => (
              <li key={preview}>
                <code>{preview}</code>
              </li>
            ))}
          </ul>
          {estimate ? (
            <p className="chunk-estimate" data-testid="chunk-estimate">
              <strong>
                {estimate.count} chunk{estimate.count === 1 ? '' : 's'}
              </strong>{' '}
              · {estimate.fullChunks} × {formatMinutes(chunkMinutes)} min
              {estimate.remainderSeconds > 0
                ? ` + ${formatClock(estimate.remainderSeconds)}`
                : ''}
            </p>
          ) : null}
        </div>
      ) : null}

      {disabledReason ? (
        <p className="notice notice-wake" role="note">
          {disabledReason}
        </p>
      ) : null}

      {submitting ? (
        <div className="upload-progress">
          <div className="progress-copy">
            <span>Uploading your recording…</span>
            <span>{progress}%</span>
          </div>
          <div
            className="progress-track"
            role="progressbar"
            aria-label="Upload progress"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={progress}
          >
            <div className="progress-fill" style={{ width: `${progress}%` }} />
          </div>
        </div>
      ) : null}

      <div className="form-actions">
        <button
          type="submit"
          className="button button-primary button-large"
          disabled={!canSubmit}
        >
          {submitting ? 'Uploading…' : 'Split audio'}
        </button>
        <p className="form-footnote">
          Files stay on the server for a short time. Download your chunks in this
          session.
        </p>
      </div>
    </form>
  );
}
