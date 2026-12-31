# Audio Chunker Web App Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build and deploy-ready web app that splits uploaded audio into 6- or 10-minute chunks with custom names, previews, and downloads, hosted as a Vercel React frontend with a Render Free FastAPI backend.

**Architecture:** A React/Vite single-page app talks to a FastAPI API over CORS. The API stores temporary jobs in a per-job directory, processes them through one background worker using ffmpeg, and serves chunks and ZIP downloads; Render's ephemeral filesystem is treated as a session-only cache.

**Tech Stack:** Python 3.12, FastAPI, uvicorn, ffmpeg/ffprobe, pytest/httpx; React 19, TypeScript, Vite, Vitest, Testing Library, plain CSS; Docker; Vercel; Render.

**Spec:** `docs/superpowers/specs/2026-12-31-audio-chunker-webapp-design.md`

## Global Constraints

- Backend runs as a single Render Free Docker web service; no persistent disk, database, or background worker service.
- Frontend is static on Vercel and calls the API via `VITE_API_BASE_URL`; never assume same-origin.
- Uploads are limited by `MAX_UPLOAD_MB` (default 400) and streamed to disk; `DATA_DIR` defaults to `/tmp/audio-chunker`.
- Supported extensions: `.mp3`, `.m4a`, `.wav`, `.ogg`, `.aac`, `.flac`; output keeps the input extension; FLAC uses `-c:a flac`, all others stream-copy.
- `ALLOWED_ORIGINS` is a comma-separated allowlist; no cookies or accounts; job ids are unguessable capability URLs.
- Session-only UX: files are temporary; expired/missing jobs must show an expired state, never broken links.
- Naming tokens: `{name}`, `{index}`, `{index:0Nd}` (width 1–6), `{minutes}`; `{index}` is required. Default pattern is `{name}_{index:03d}`.
- No project files outside this repo are required at runtime; ffmpeg and ffprobe must be on `PATH`.

## Review Focus

1. **Large or malformed uploads:** an oversized or non-audio file must return a clear 413/failed job and leave no orphan files; it must not crash the worker or fill the instance.
2. **Render cold start and mid-job restart:** a sleeping backend must show a waking state, and a reset must turn session jobs into expired states without broken audio links or polling loops.
3. **Hostile filenames and patterns:** names containing `/`, `\`, `%`, quotes, Unicode, long runs, or trailing dots must produce safe unique chunk filenames and never escape the job directory; invalid patterns must be rejected on both client and server.
4. **Downloads and ranged playback:** inline chunk audio must support range requests for seeking, selected-ZIP downloads must contain exactly the selected chunks plus a matching manifest, and temporary ZIP files must be cleaned up.
5. **Runtime/container differences:** uppercase extensions, FLAC header/duration fixes, default paths when env vars are unset, and CORS for the Vercel origin must all behave correctly in a fresh container.

---

### Task 1: Backend foundations — settings, models, naming, job store

**Files:**
- Create: `backend/pyproject.toml`, `backend/app/__init__.py`, `backend/app/config.py`, `backend/app/models.py`, `backend/app/naming.py`, `backend/app/store.py`
- Test: `backend/tests/test_naming.py`, `backend/tests/test_store.py`

**Interfaces:**
- Consumes: existing repo conventions (Python 3.12, stdlib + installed FastAPI stack).
- Produces:
  - `Settings` dataclass with `data_dir: Path`, `allowed_origins: list[str]`, `max_upload_mb: int = 400`, `job_ttl_minutes: int = 30`, `max_queued_jobs: int = 3`, `upload_rate_limit: int = 5`, `upload_rate_window_minutes: int = 10`; `max_upload_bytes` property; `Settings.from_env(env: Mapping[str, str] | None = None) -> Settings`.
  - `JobStatus`, `SourceInfo`, `ChunkInfo`, `Job` Pydantic models in `app.models`.
  - `validate_pattern(pattern: str) -> str | None`, `render_filename(pattern: str, name: str, index: int, minutes: float, extension: str) -> str`, `zip_filename(name: str) -> str` in `app.naming`.
  - `JobStore(settings)` with `create(name, chunk_minutes, pattern, source_filename, source_ext) -> Job`, `get(job_id, touch=True) -> Job | None`, `update(job_id, **changes) -> Job`, `delete(job_id) -> bool`, `cleanup_expired(now=None) -> list[str]`, `job_dir(job_id) -> Path`.

- [ ] **Step 1: Write failing naming and store tests**

`backend/tests/test_naming.py` covers: default pattern renders `Cell Structure_001.mp3`; `{index:02d}` and `{minutes}min`; `/`, `\`, `%`, quotes become `_` or stay safe; Unicode preserved; empty/symbol-only name falls back to `audio`; patterns missing `{index}`, with `{bogus}`, with unmatched brace, or empty return an error; `zip_filename("Biology / Cells")` contains no `/` and ends with `_chunks.zip`.

`backend/tests/test_store.py` covers a temp `Settings`, `create` producing a job directory and `job.json`, `get` touching `last_accessed_at`, `update` persisting atomically (no `.tmp` left), `cleanup_expired(now + 31 minutes)` removing a ready job but not a processing job, and `delete`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && python3 -m pytest tests/test_naming.py tests/test_store.py -q`
Expected: FAIL/ERROR because `app` modules and functions do not exist.

- [ ] **Step 3: Implement the four modules**

Implement token parsing in `naming.py` so only `{name}`, `{minutes}`, bare `{index}`, and `{index:0Nd}` (N=1–6) are valid; validate and render with the same tokenizer. Sanitize components by replacing control characters and `\/:*?"<>|` with `_`, trimming dots/spaces, falling back to `audio`, and limiting the base to 180 characters. Job ids use `secrets.token_urlsafe(18)`. Store writes JSON via a temp file in the same directory followed by `os.replace`; all methods take an `RLock`. Timestamps use UTC ISO strings.

- [ ] **Step 4: Run tests and backend import check**

Run: `cd backend && python3 -m pytest tests/test_naming.py tests/test_store.py -q && python3 -c "import app.naming, app.store"`
Expected: PASS and exit 0.

- [ ] **Step 5: Commit**

```bash
git add backend/pyproject.toml backend/app backend/tests
git commit -m "feat(backend): add settings, naming, and temporary job storage"
```

---

### Task 2: Splitting, probing, rate limiting, and the background worker

**Files:**
- Create: `backend/app/ratelimit.py`, `backend/app/splitter.py`, `backend/app/worker.py`
- Test: `backend/tests/test_ratelimit.py`, `backend/tests/test_splitter.py`, `backend/tests/test_worker.py`

**Interfaces:**
- Consumes: `Settings`, `Job`, `JobStore`, `render_filename` from Task 1.
- Produces:
  - `SlidingWindowLimiter(limit: int, window_seconds: float, clock=time.monotonic)` with `check(key: str) -> tuple[bool, int]` returning `(allowed, retry_after_seconds_rounded_up)`.
  - `split_file(source: Path, output_dir: Path, chunk_seconds: float, pattern: str, name: str) -> list[Path]` and `probe_duration(path: Path) -> float`.
  - `JobWorker(store: JobStore, settings: Settings, splitter=split_file, prober=probe_duration)` with `start() -> None`, `stop() -> None`, `submit(job_id: str) -> bool`, `queued_count -> int`, `max_queue -> int`, `wait_idle(timeout: float = 10) -> bool` (test/support helper).

- [ ] **Step 1: Write failing tests**

`test_ratelimit.py`: with a fake clock, allow the limit, reject the next, report retry-after, and allow again after the window advances.

`test_splitter.py` (real ffmpeg, generated MP3): split a 7-second 64 kbps file into 3-second chunks with pattern `{name}_{index:03d}` and name `My Lecture`; expect 3 files named `My Lecture_001.mp3`… and total duration within 0.5s. Repeat with name `100% / weird: name` and assert all files stay inside `output_dir` and contain no `/`. Generate FLAC from the MP3 and assert copied segments are not used: every FLAC chunk duration is 7s? No — assert the 3 FLAC chunks sum to the source duration within 0.5s and each is about 3s (this catches the copy-header bug). Use `probe_duration`.

`test_worker.py`: with a temp store and real ffmpeg, submit a created job containing a generated source file; wait for `ready`; assert chunks exist, start with 0, are cumulative, source is deleted, and chunk files are present. Invalid audio file ends `failed` with a non-empty error and no source left. Queue cap: use a worker with a blocking splitter event; while one job is processing and `max_queued_jobs` jobs wait, the next `submit` returns `False`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && python3 -m pytest tests/test_ratelimit.py tests/test_splitter.py tests/test_worker.py -q`
Expected: FAIL/ERROR for missing modules.

- [ ] **Step 3: Implement limiter, splitter, and worker**

Splitter runs ffmpeg with `-map 0:a:0 -f segment -segment_time <seconds> -segment_start_number 1 -reset_timestamps 1`, `-c:a flac` for `.flac` and `-c:a copy` otherwise, writing `staging/segment_%03d<ext>` in a temporary directory under `output_dir`; rename segments to `render_filename(...)` in index order. Worker runs in a daemon thread with a bounded queue, processes one job at a time, sets `processing` with `last_accessed_at`, probes source, calls splitter, probes chunks, computes cumulative `start_seconds`/`end_seconds`, updates `source` + `chunks` + `status="ready"`, and on any exception sets `status="failed"` with a short user-facing error. Always remove the source; remove partial chunks on failure. `submit` checks waiting capacity before enqueuing and returns `False` when full.

- [ ] **Step 4: Run tests**

Run: `cd backend && python3 -m pytest -q`
Expected: all backend tests PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app backend/tests
git commit -m "feat(backend): add ffmpeg splitting worker and rate limiter"
```

---

### Task 3: FastAPI endpoints, ZIP archives, CORS, and app lifespan

**Files:**
- Create: `backend/app/archives.py`, `backend/app/main.py`
- Test: `backend/tests/test_api.py`, `backend/tests/conftest.py`

**Interfaces:**
- Consumes: Tasks 1–2 (`Settings`, `JobStore`, `SlidingWindowLimiter`, `JobWorker`, `split_file`, `probe_duration`, `validate_pattern`).
- Produces: `create_app(settings: Settings | None = None, start_background: bool = True) -> FastAPI` and module-level `app = create_app()`. Routes and JSON shapes are exactly those in the spec. `build_zip(job: Job, chunks_dir: Path, destination: Path, indices: list[int] | None = None) -> list[Path]` in `app.archives`.

- [ ] **Step 1: Write failing API tests**

In `conftest.py`, add helpers to build `Settings(data_dir=tmp_path, max_upload_mb=1, ...)`, generate small MP3s with ffmpeg (130 seconds, 32 kbps sine) and a TestClient factory using `with TestClient(create_app(settings))`.

`test_api.py` covers:
- health returns `status`, `max_upload_mb`, and six extensions;
- upload valid MP3 (`name="Biology / Cells"`, `chunk_minutes=1`, default pattern) returns 202, polling reaches `ready`, `chunks` has 3 entries with correct `filename` prefix and URLs;
- inline chunk request returns audio and supports a `Range: bytes=0-99` request with `206`; `?download=1` sets `attachment`;
- ZIP with `indices=1,3` contains those two chunk filenames plus `manifest.csv` whose rows match; ZIP without indices contains all; an invalid index returns 400;
- DELETE returns 204 and later GET returns 404;
- empty name, invalid pattern, unsupported extension, and too-large file return 4xx with JSON `detail`; oversized upload leaves no job directory;
- with `upload_rate_limit=1`, the second upload returns 429 and `Retry-After`;
- CORS allows the configured origin and omits it for an unknown origin;
- `%` in the name/title works end to end.

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && python3 -m pytest tests/test_api.py -q`
Expected: FAIL/ERROR because `app.main` does not exist.

- [ ] **Step 3: Implement archives and the app**

`build_zip` writes chunk files under their rendered filenames plus `manifest.csv` (`index,filename,start_seconds,end_seconds,duration_seconds,size_bytes`) into a fresh zip. In `main.py`, use a lifespan context to create the store/worker/limiter, start the worker and a 60-second cleanup thread, and stop them on exit. Read uploads in 1 MiB blocks, failing with 413 when the cap is exceeded and removing the partial job dir. Resolve client IP from the first `X-Forwarded-For` entry when present, else `request.client.host`. ZIP responses stream a per-request temp file and delete it with a Starlette background task. Validate and normalize all form fields server-side.

- [ ] **Step 4: Run backend suite**

Run: `cd backend && python3 -m pytest -q`
Expected: all backend tests PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app backend/tests
git commit -m "feat(api): expose chunking jobs, downloads, and ZIP archives"
```

---

### Task 4: Backend container and Render configuration

**Files:**
- Create: `backend/requirements.txt`, `backend/requirements-dev.txt`, `backend/Dockerfile`, `backend/.dockerignore`, `backend/.env.example`, `render.yaml`

**Interfaces:**
- Consumes: backend modules and the route `/api/health`.
- Produces: deployable Docker image and Render Blueprint.

- [ ] **Step 1: Add dependency manifests and container files**

Pins from the verified local environment: `fastapi==0.168.3`, `uvicorn==0.58.0`, `python-multipart==0.0.36`, `pydantic==2.14.4`; dev adds `pytest` and `httpx`. Dockerfile uses `python:3.12-slim`, installs `ffmpeg`, copies `requirements.txt` and `app`, runs as a non-root user, and starts `uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1`. `.dockerignore` excludes tests, caches, env files. `render.yaml` defines a free Docker web service with `dockerContext: ./backend`, `dockerfilePath: ./backend/Dockerfile`, `healthCheckPath: /api/health`, and env vars `ALLOWED_ORIGINS` (`sync: false`), `MAX_UPLOAD_MB=400`, `JOB_TTL_MINUTES=30`.

- [ ] **Step 2: Verify configuration**

Run: `python3 -c "import yaml; yaml.safe_load(open('render.yaml')); print('render.yaml ok')"` and `cd backend && python3 -m pytest -q`.
Expected: `render.yaml ok` and all backend tests PASS. Do not attempt a Docker build if no Docker daemon is available; note it as unverified.

- [ ] **Step 3: Commit**

```bash
git add backend/Dockerfile backend/.dockerignore backend/requirements.txt backend/requirements-dev.txt backend/.env.example render.yaml
git commit -m "chore(deploy): add backend Docker image and Render blueprint"
```

---

### Task 5: Frontend scaffold and pure helpers

**Files:**
- Create: `frontend/package.json`, `frontend/package-lock.json`, `frontend/index.html`, `frontend/tsconfig.json`, `frontend/vite.config.ts`, `frontend/src/main.tsx`, `frontend/src/vite-env.d.ts`, `frontend/src/test/setup.ts`, `frontend/src/types.ts`, `frontend/src/lib/naming.ts`, `frontend/src/lib/format.ts`, `frontend/src/lib/session.ts`
- Test: `frontend/src/lib/naming.test.ts`, `frontend/src/lib/format.test.ts`, `frontend/src/lib/session.test.ts`

**Interfaces:**
- Consumes: spec naming rules and API job shapes.
- Produces:
  - TypeScript types `JobStatus`, `SourceInfo`, `ChunkInfo`, `Job`, `Health`, `SessionJob`.
  - `validatePattern(pattern): string | null`, `renderChunkFilename(pattern, name, index, minutes, extension): string`, `zipFilename(name): string`.
  - `formatDuration(seconds)`, `formatClock(seconds)`, `formatBytes(bytes)`, `estimateChunks(durationSeconds, chunkMinutes): { count: number; fullChunks: number; remainderSeconds: number } | null`.
  - `loadSessionJobs()`, `saveSessionJobs(jobs)` using `sessionStorage` key `audio-chunker-session-v1`.

- [ ] **Step 1: Create scaffold and install dependencies**

Write `package.json` with scripts `dev` (`vite`), `build` (`tsc --noEmit && vite build`), `test` (`vitest run`), `preview` (`vite preview`). Run `cd frontend && npm install react react-dom && npm install -D vite @vitejs/plugin-react typescript vitest jsdom @testing-library/react @testing-library/jest-dom @testing-library/user-event @types/react @types/react-dom`. Configure Vite + Vitest (`jsdom`, setup file imports `@testing-library/jest-dom/vitest`).

- [ ] **Step 2: Write failing helper tests**

`naming.test.ts`: same cases as backend naming (default, padding, `{minutes}`, unsafe characters, Unicode, empty name fallback, errors for missing index/unknown token/unmatched brace); plus `zipFilename` ending in `_chunks.zip` and containing no slash.

`format.test.ts`: `formatClock(605)` → `10:05`; `formatDuration(5080.58)` → `1:24:41`; `formatBytes(203 * 1024 * 1024)` → `203 MB`; `estimateChunks(601, 10)` → `{count: 2, fullChunks: 1, remainderSeconds: 1}`; `estimateChunks(null, 10)` → `null`.

`session.test.ts`: empty storage returns `[]`, saving/loading round-trips, malformed JSON returns `[]`.

- [ ] **Step 3: Run tests to verify they fail**

Run: `cd frontend && npm test -- src/lib`
Expected: FAIL because helper modules do not exist.

- [ ] **Step 4: Implement helpers and types, then run tests + build**

Run: `cd frontend && npm test -- src/lib && npm run build`
Expected: helper tests PASS and production build succeeds.

- [ ] **Step 5: Commit**

```bash
git add frontend
git commit -m "feat(frontend): scaffold React app with naming and formatting helpers"
```

---

### Task 6: Frontend API client

**Files:**
- Create: `frontend/src/lib/api.ts`
- Test: `frontend/src/lib/api.test.ts`

**Interfaces:**
- Consumes: `VITE_API_BASE_URL` (default `http://127.0.0.1:8000`), `Health`, `Job` types.
- Produces:
  - `class ApiError extends Error { status: number }`
  - `getHealth(signal?): Promise<Health>`, `createJob(input, onProgress?): Promise<Job>`, `getJob(id): Promise<Job>`, `deleteJob(id): Promise<void>`, `apiUrl(path): string`, `zipUrl(jobId, indices?) : string`.

- [ ] **Step 1: Write failing API client tests**

Mock `XMLHttpRequest` for `createJob`: assert FormData has `file`, `name`, `chunk_minutes`, `pattern`; progress callback receives computed percent; a 413 response rejects with `ApiError` carrying `detail`. Mock `fetch`: `getHealth` returns parsed data; `getJob` 404 becomes `ApiError(404)`; `deleteJob` rejects on non-204; `apiUrl("/api/health")` joins without double slashes; `zipUrl("abc", [1, 3])` ends with `/api/jobs/abc/download.zip?indices=1%2C3` (or assert parsed `indices=1,3` via URLSearchParams).

- [ ] **Step 2: Run test to verify it fails**

Run: `cd frontend && npm test -- src/lib/api.test.ts`
Expected: FAIL because `api.ts` is missing.

- [ ] **Step 3: Implement the client**

Use XHR for uploads to surface progress and `fetch` for JSON endpoints. Parse FastAPI `detail` strings (and handle non-JSON bodies). Never retry mutations automatically.

- [ ] **Step 4: Run tests + build**

Run: `cd frontend && npm test && npm run build`
Expected: PASS and build succeeds.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/lib/api.ts frontend/src/lib/api.test.ts
git commit -m "feat(frontend): add typed API client with upload progress"
```

---

### Task 7: Upload, session rail, results, and visual design

**Files:**
- Create: `frontend/src/App.tsx`, `frontend/src/App.test.tsx`, `frontend/src/components/UploadPanel.tsx`, `frontend/src/components/UploadPanel.test.tsx`, `frontend/src/components/ResultsPanel.tsx`, `frontend/src/components/ResultsPanel.test.tsx`, `frontend/src/components/SessionRail.tsx`, `frontend/src/styles.css`
- Modify: `frontend/src/main.tsx`

**Interfaces:**
- Consumes: helpers (Task 5) and API client (Task 6).
- Produces: the complete single-page UI. `UploadPanel` accepts `{file, name, onFileChange, onNameChange, chunkMinutes, onChunkMinutesChange, pattern, onPatternChange, onClearFile, onSubmit, submitting, disabledReason}`. `ResultsPanel` accepts `{job, selected: Set<number>, onToggle, onToggleAll, onDownloadSelected, onDownloadAll, onRemove}`. `SessionRail` accepts `{jobs, selectedId, onSelect, onRemove}`.

- [ ] **Step 1: Write failing component tests**

`UploadPanel.test.tsx`: name field is required, prefilled by parent and editable; choosing a file calls `onFileChange`; selecting 6 min and 10 min updates the estimate; invalid pattern shows an inline error; submit button is disabled with no file or blank name and enabled otherwise.

`ResultsPanel.test.tsx`: renders ready job rows with filename, time range, size, and download links; checkbox selection calls toggles; **Download selected** is disabled with no selection; expired state shows upload-again copy with no audio elements; failed state shows the error.

`App.test.tsx` (mock `lib/api`): initial health shows waking state then awake; after upload returns a queued job and polling returns ready, results appear and the session entry is saved in `sessionStorage`; a 404 on refresh shows **Expired**; selecting a different session job shows it.

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd frontend && npm test -- src/components src/App.test.tsx`
Expected: FAIL because components/App do not exist.

- [ ] **Step 3: Implement components, state, polling, and styles**

App owns health state, form state (including `nameTouched` prefill behavior), session jobs, selected job, and polling (single interval; stop on ready/failed/expired/unmount). Components emit callbacks. `UploadPanel` supports drag/drop and hidden file input, shows first two filename previews, estimated chunk breakdown once duration is read, upload progress once submitted, and an inline server-wake notice. `ResultsPanel` includes inline `<audio controls preload="none">`, download links (`?download=1`), select-all, ZIP selection, and remove. `SessionRail` shows status chips, timestamps, temporary-session notice, and expired styling. Build the warm editorial CSS described in the spec; responsive at 900px and 600px.

- [ ] **Step 4: Run frontend tests and build**

Run: `cd frontend && npm test && npm run build`
Expected: all tests PASS and the production build succeeds with no TypeScript errors.

- [ ] **Step 5: Commit**

```bash
git add frontend
git commit -m "feat(frontend): build upload session and chunk download interface"
```

---

### Task 8: Deployment docs, frontend config, and end-to-end verification

**Files:**
- Create: `frontend/vercel.json`, `frontend/.env.example`, `README.md`
- Modify: `.gitignore` only if needed

**Interfaces:**
- Consumes: backend and frontend from Tasks 1–7.
- Produces: documented Vercel + Render setup and verified local end-to-end run.

- [ ] **Step 1: Add Vercel config and README**

`frontend/vercel.json` configures framework `vite` (Vercel usually detects it; explicit build/output settings are fine). `frontend/.env.example` has `VITE_API_BASE_URL=http://127.0.0.1:8000`. README covers: project overview, features, repo layout, local CLI tools, backend setup (`python3 -m venv`, pip install, uvicorn, pytest), frontend setup (`npm install`, `.env`, `npm run dev`, `npm test`, `npm run build`), environment variables, deployment steps for Render Blueprint and Vercel (root directory `frontend`, env var, then set `ALLOWED_ORIGINS` on Render), session-only behavior, limitations, and cost notes.

- [ ] **Step 2: Run the full automated suites**

Run:
- `python3 -m pytest -q` (root CLI tests)
- `cd backend && python3 -m pytest -q`
- `cd frontend && npm test && npm run build`

Expected: every suite PASS and the frontend build succeeds.

- [ ] **Step 3: Run a real local end-to-end check**

Start uvicorn on a spare port with a temp `DATA_DIR` and `ALLOWED_ORIGINS=http://127.0.0.1:4173`; serve `frontend/dist` with `vite preview --port 4173`. Using curl, check `/api/health`, upload a generated 130-second MP3 with a custom name and pattern, poll to `ready`, verify chunk filenames, a range request, a selected ZIP and its `manifest.csv`, then delete the job. Confirm the API log has no errors. Stop both servers. If a browser binary is available, smoke the built page in it; otherwise report browser verification as not run.

- [ ] **Step 4: Commit**

```bash
git add README.md frontend/vercel.json frontend/.env.example .gitignore
git commit -m "docs: add deployment guide and Vercel frontend config"
```

---

## Self-review notes

- Spec coverage: hosting, session-only behavior, limits, naming, endpoints, ZIP/manifest, FLAC handling, CORS, wake-up UI, tests, and deployment docs each map to a task.
- Review-focus coverage: oversized/malformed uploads (Tasks 2–3), cold start/restart (Task 7), hostile names/patterns (Tasks 1–3, 5), downloads/ranges/ZIP cleanup (Task 3), runtime/container issues (Tasks 2, 4, 8).
- Names and signatures are consistent across tasks (`JobStore`, `JobWorker`, `split_file`, `create_app`, TS helper names).
