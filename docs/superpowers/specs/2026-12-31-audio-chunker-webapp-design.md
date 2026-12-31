# Audio Chunker Web App Design

**Date:** 2026-12-31
**Status:** Approved for implementation
**Deployment:** Vercel (React frontend) + Render Free (FastAPI backend)

## Goal

A local-first-feeling web tool that turns a long audio recording into 6- or 10-minute study chunks. The user picks a file, gives it a name, chooses a chunk length and filename pattern, then previews and downloads individual chunks or a ZIP.

## Hosting constraints

- The React + TypeScript + Vite frontend is deployed on Vercel and calls the backend through `VITE_API_BASE_URL`.
- The FastAPI backend runs on Render Free as a single Docker web service with ffmpeg and ffprobe installed.
- Render Free provides 512 MB RAM, 0.1 CPU, no persistent disk, and spins down after 15 minutes without inbound traffic. Its filesystem is wiped on spin-down, restart, and deploy.
- Because of this, the app is a **temporary converter**, not a permanent library.

## User experience

### Upload / browse panel

- Drag-and-drop audio onto the drop zone or click **Browse files**.
- A required **Name** field is shown beside the upload area. It is prefilled from the selected filename's stem but remains editable. If the user has not edited the name, choosing a different file updates the prefill.
- Name is used as the job title, the `{name}` naming token, and the ZIP archive name.
- Chunk length: **6 min**, **10 min** (default), or **Custom** from 1 to 120 minutes.
- Naming pattern: default `{name}_{index:03d}`. Supported tokens:
  - `{name}` — sanitized recording name
  - `{index}` or `{index:03d}` (zero-padded width 1–6) — 1-based chunk number
  - `{minutes}` — chunk length as a compact number (`10`, `6`, `7.5`)
  - `{index}` in some form is required. Unknown tokens, unmatched braces, and empty patterns are rejected.
- A live preview shows the first two chunk filenames and, when the browser has read the file duration, an estimated chunk breakdown.

### Session rail

- A **This session** list stores job ids, titles, timestamps, and last known status in browser `sessionStorage`.
- The rail includes a notice that files are temporary and should be downloaded now.
- Selecting a job shows it; expired jobs stay visible with an **Expired** state and a prompt to upload again rather than broken links.
- Jobs can be removed from the session; removing a live job also asks the backend to delete it.

### Results

- Header with recording name, source filename, source duration, chunk length, and chunk count.
- **Download all (.zip)** and per-row selection with **Download selected (.zip)**. Every ZIP contains `manifest.csv`.
- Each chunk row shows filename, index, time range, duration, size, inline audio player, and an individual download button.
- A queue/processing state shows a spinner and friendly status. A failed job shows the error and a retry/upload-again path.

### Server wake-up

- The page checks `/api/health` on load. Render cold starts can take about a minute, so the UI shows **“Waking the server, up to a minute…”** and enables splitting once healthy. A retry action is shown if the check fails.
- All API calls use the configured API base URL; the frontend never assumes same-origin.

## Backend

### Endpoints

- `GET /api/health` → `{ "status": "ok", "max_upload_mb": 400, "supported_extensions": [".mp3", ...] }`
- `POST /api/jobs` (multipart: `file`, `name`, `chunk_minutes`, `pattern`) → `202` with a job payload.
- `GET /api/jobs/{job_id}` → job payload or `404`.
- `DELETE /api/jobs/{job_id}` → `204` or `404`.
- `GET /api/jobs/{job_id}/chunks/{index}` → inline audio (`Range` supported for seeking); `?download=1` → attachment.
- `GET /api/jobs/{job_id}/download.zip?indices=1,3` → ZIP of selected chunks, or all chunks when `indices` is absent. Includes `manifest.csv`.

Job payload fields: `id`, `title`, `status` (`queued`, `processing`, `ready`, `failed`), `error`, `chunk_minutes`, `pattern`, `created_at`, `source` (`filename`, `size_bytes`, `duration_seconds`), `chunks` (each with `index`, `filename`, `start_seconds`, `end_seconds`, `duration_seconds`, `size_bytes`, `audio_url`, `download_url`), and `zip_url`.

### Storage and lifecycle

- Jobs live under `DATA_DIR/jobs/<job_id>/` with a `job.json`, source upload, and generated chunks. `DATA_DIR` defaults to `/tmp/audio-chunker`.
- The job id is a long random URL-safe token (`secrets.token_urlsafe(18)`), which is also the capability to view and download its files.
- After a successful split, the uploaded source is deleted so only chunks remain. Failed jobs remove partial chunks and the source.
- Jobs are removed after `JOB_TTL_MINUTES` (default 30) without access. A periodic cleanup task plus cleanup on startup handles this. Processing jobs are not removed mid-flight.
- Render spin-down/restart remains an unavoidable wipe; the UI handles missing jobs as expired.

### Processing

- A single background worker processes one job at a time. The waiting queue is capped (`MAX_QUEUED_JOBS`, default 3); submissions beyond the cap get `429`.
- Supported extensions (case-insensitive): `.mp3`, `.m4a`, `.wav`, `.ogg`, `.aac`, `.flac`. Output keeps the input extension. FLAC is re-encoded losslessly (`-c:a flac`) to fix copied duration headers; all other formats use stream copy (`-c:a copy`).
- The splitter writes to a staging directory using a placeholder `segment_%03d<ext>` pattern independent of the user's filename, then renames chunks to the rendered pattern. This makes `%` and unusual characters in recording names safe.
- The worker probes the source and each chunk with ffprobe. Chunk start/end times are cumulative from actual chunk durations, and all metadata is written atomically to `job.json`.

### Naming and safety

- Filename components replace control characters and `/ \ : * ? " < > |` with `_`, trim trailing dots/spaces, fall back to `audio` if empty, preserve Unicode, and cap the base name at 180 characters.
- The original upload filename is display metadata only; files are saved under a fixed safe name inside the job directory.
- `ALLOWED_ORIGINS` is a comma-separated allowlist, defaulting to the local Vite origins. CORS allows `GET`, `POST`, `DELETE`, and `OPTIONS`.
- Uploads are streamed to disk in bounded chunks and rejected with `413` when they exceed `MAX_UPLOAD_MB` (default 400). Partial job directories are removed on failure.
- A sliding-window limiter allows 5 uploads per 10 minutes per client IP by default (`UPLOAD_RATE_LIMIT`, `UPLOAD_RATE_WINDOW_MINUTES`), returning `429` with `Retry-After`.

## Frontend implementation

- React 19 + TypeScript + Vite; plain CSS with a warm editorial “field notes” visual style (cream paper background, forest-green ink, amber accent, serif display headings, system sans body).
- No router or state library: one page plus a session rail and results panel.
- Pure helpers for naming, formatting, chunk estimation, and session storage are unit tested with Vitest.
- Component tests cover: required name, prefill behavior, pattern preview/errors, upload form submit, results rendering and selection, expired-job state.
- API calls live in one client module; job polling stops on terminal/expired states and does not create overlapping timers.

## Non-goals

Accounts, a permanent cloud library, transcription, waveform editing, merging, overlapping/pitched cuts, and lossy re-encoding are out of scope.

## Deployment shape

- `backend/Dockerfile` installs ffmpeg/ffprobe and runs one uvicorn worker on `$PORT`.
- Root `render.yaml` defines a free Render Docker web service with a `/api/health` health check and environment variables.
- `frontend/` is the Vercel root directory; `VITE_API_BASE_URL` points at the Render URL.
- After first deploy, set Render's `ALLOWED_ORIGINS` to the Vercel production origin.
- Deployment requires the GitHub repo and free Vercel/Render accounts connected to it.
