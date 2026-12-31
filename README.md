# Audio Chunker

Split long recordings into 6- or 10-minute study chunks, preview them in the browser, and download named files with a manifest.

The project includes two original command-line scripts and a temporary web app:

- **Frontend:** React 19 + TypeScript + Vite single-page app, ready for Vercel Hobby.
- **Backend:** FastAPI + ffmpeg worker in Docker, ready for Render Free.
- **Storage model:** temporary converter, not a cloud library. Jobs live briefly on the server and are wiped when Render spins down, restarts, or redeploys.

## Features

- Drag-and-drop or browse for `.mp3`, `.m4a`, `.wav`, `.ogg`, `.aac`, or `.flac` files.
- Required, editable **Name** field. It becomes the job title, the `{name}` token, and the ZIP filename. It is prefilled from the selected filename until you edit it.
- Presets for 6-minute and 10-minute chunks (default 10), plus a custom length from 1 to 120 minutes.
- Naming patterns with live preview for the first two chunks:
  - `{name}` — sanitized recording name
  - `{index}` or `{index:0Nd}` with width 1–6 — 1-based chunk number (required)
  - `{minutes}` — compact chunk length such as `10`, `6`, or `7.5`
  - Default: `{name}_{index:03d}`
- Inline audio previews, individual downloads, **Download all (.zip)**, and **Download selected (.zip)**.
- Every ZIP includes `manifest.csv` (`index,filename,start_seconds,end_seconds,duration_seconds,size_bytes`).
- **This session** rail stored in browser `sessionStorage` with statuses, timestamps, removal, and graceful **Expired** states when the server no longer has a job.
- Cold-start aware UI: checks `/api/health`, shows “Waking the server, up to a minute…”, and retries on request.
- Upload progress, server-side validation, size limit (`413`), upload rate limiting (`429`), and a capped processing queue.

## Repository layout

```text
.
├── split_audio.py            # CLI: split into fixed-length chunks (default 6 minutes)
├── split_audio_10min.py      # CLI: interactive 10-minute splitter
├── tests/                    # CLI tests
├── backend/
│   ├── app/
│   │   ├── main.py           # FastAPI app, routes, CORS, cleanup thread
│   │   ├── archives.py       # ZIP + manifest builder
│   │   ├── splitter.py       # ffprobe/ffmpeg splitting (stream copy, FLAC re-encode)
│   │   ├── worker.py         # Single background job worker
│   │   ├── store.py          # Temporary job store (atomic job.json)
│   │   ├── naming.py         # Pattern validation, rendering, sanitizing
│   │   ├── ratelimit.py      # Sliding-window upload limiter
│   │   ├── config.py         # Environment settings
│   │   └── models.py         # Job and chunk models
│   ├── tests/                # Backend unit and API tests
│   ├── Dockerfile            # python:3.12-slim + ffmpeg, non-root
│   ├── requirements.txt      # Runtime dependencies (pinned)
│   ├── requirements-dev.txt  # Runtime + pytest/httpx
│   └── .env.example
├── frontend/
│   ├── src/                  # React app, components, API client, helpers
│   ├── vercel.json           # Vercel Vite config
│   ├── .env.example
│   └── package.json
├── render.yaml               # Render Blueprint (free Docker web service)
└── docs/superpowers/         # Design specs and implementation plans
```

## Local CLI tools

These scripts use `ffmpeg` and `ffprobe` from your `PATH` and stream-copy audio without re-encoding.

```bash
# Split into 6-minute chunks (default) inside chunks/ next to the input
python3 split_audio.py path/to/recording.mp3

# Choose a chunk length and output directory
python3 split_audio.py path/to/recording.mp3 --minutes 10 --out-dir chunks_10min

# Overwrite existing output files
python3 split_audio.py path/to/recording.mp3 --overwrite

# Interactive 10-minute splitter
python3 split_audio_10min.py
```

Run the CLI tests from the repository root:

```bash
python3 -m pytest -q
```

## Local backend

Requires Python 3.12+ and `ffmpeg`/`ffprobe` on your `PATH`.

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt  # or requirements.txt for runtime only
uvicorn app.main:app --reload --port 8000
```

The API listens on `http://127.0.0.1:8000`. Useful endpoints:

- `GET /api/health`
- `POST /api/jobs` (multipart: `file`, `name`, `chunk_minutes`, `pattern`) → `202`
- `GET /api/jobs/{job_id}`
- `DELETE /api/jobs/{job_id}` → `204`
- `GET /api/jobs/{job_id}/chunks/{index}` (supports `Range`; `?download=1` forces attachment)
- `GET /api/jobs/{job_id}/download.zip?indices=1,3` (`indices` optional)

Run the backend tests:

```bash
cd backend
python3 -m pytest -q
```

### Backend environment variables

See `backend/.env.example`.

| Variable | Default | Purpose |
| --- | --- | --- |
| `DATA_DIR` | `/tmp/audio-chunker` | Temporary job folders and ZIP staging |
| `ALLOWED_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Comma-separated browser origins allowed by CORS |
| `MAX_UPLOAD_MB` | `400` | Maximum upload size in megabytes |
| `JOB_TTL_MINUTES` | `30` | Minutes without access before a job is removed |
| `MAX_QUEUED_JOBS` | `3` | Waiting jobs allowed while one is processing |
| `UPLOAD_RATE_LIMIT` | `5` | Uploads allowed per client IP per window |
| `UPLOAD_RATE_WINDOW_MINUTES` | `10` | Rate-limit window length |

Job IDs are long random URL-safe tokens (`secrets.token_urlsafe(18)`). Anyone with a job link can view or download it until it expires, so treat shared links as capability URLs. There are no accounts.

## Local frontend

Requires Node.js 20+ (developed with Node 22).

```bash
cd frontend
npm install
cp .env.example .env     # VITE_API_BASE_URL=http://127.0.0.1:8000
npm run dev              # http://localhost:5173
```

Make sure `ALLOWED_ORIGINS` on the backend includes the Vite origin (`http://localhost:5173` by default).

```bash
npm test          # Vitest unit and component tests
npm run build     # TypeScript check + production build to dist/
npm run preview   # Preview the production build
```

`VITE_API_BASE_URL` is read at build time. If you change it, rebuild or redeploy the frontend.

## Deploy free (Render + Vercel)

The deployment uses free tiers only. You need a GitHub account plus free Render and Vercel accounts.

### 1. Push the repository

Push the branch or merge it into the default branch (for example `main`) on GitHub. Both services deploy from that repository.

### 2. Deploy the backend on Render

1. In Render, choose **New → Blueprint** and select the repository. Render reads `render.yaml` from the repository root.
2. The Blueprint creates a free Docker web service `audiosplitter-api`:
   - Docker context `./backend`, Dockerfile `./backend/Dockerfile`
   - Health check `/api/health`
   - One uvicorn worker on `$PORT` (`--workers 1`, as the in-memory queue and rate limiter require a single process)
   - `MAX_UPLOAD_MB=400` and `JOB_TTL_MINUTES=30` preset
3. When prompted for `ALLOWED_ORIGINS`, enter a placeholder such as `http://localhost:5173` for now. You will update it after deploying the frontend.
4. Wait for the first build and confirm `https://<your-service>.onrender.com/api/health` returns `{"status":"ok", ...}`.

If you prefer a manual web service instead of the Blueprint: create a **Web Service**, runtime **Docker**, root directory `backend` (or Docker context `./backend` and Dockerfile `./backend/Dockerfile`), plan **Free**, health check path `/api/health`, and set the same environment variables.

### 3. Deploy the frontend on Vercel

1. In Vercel, choose **Add New → Project** and import the same repository.
2. Set **Root Directory** to `frontend`. Vercel detects Vite using `frontend/vercel.json` and `frontend/package.json`.
3. Add the environment variable `VITE_API_BASE_URL` for Production (and Preview if desired):
   ```text
   VITE_API_BASE_URL=https://<your-service>.onrender.com
   ```
   Do not include a trailing slash. No secret keys are needed.
4. Deploy. Vercel produces a URL such as `https://your-project.vercel.app`.

### 4. Connect CORS

1. In Render, open the `audiosplitter-api` service → **Environment**.
2. Set `ALLOWED_ORIGINS` to your Vercel production origin (add preview or custom domains if needed, comma-separated, no trailing slash):
   ```text
   https://your-project.vercel.app
   ```
3. Save and let Render redeploy (or trigger a manual deploy), then open the Vercel URL and confirm the status shows **Server ready**.

Updates pushed to the deployed branch redeploy automatically (`autoDeploy: true` in `render.yaml` and Vercel's Git integration).

## Session-only behavior and limitations

- **Temporary files:** Render Free has an ephemeral filesystem. Spinning down after 15 minutes of inactivity, restarting, or redeploying wipes uploads and chunks. Jobs also expire after 30 minutes without access (and are cleaned periodically).
- **Expired jobs:** If the browser still lists a job after the server loses it, the app marks it **Expired** and asks you to upload again instead of showing broken audio or download links.
- **Session list:** The rail lives in `sessionStorage`, so it is tied to the current browser tab and disappears when the tab closes.
- **Cold starts:** Render Free services spin down when idle and can take about a minute to wake. The UI waits for `/api/health` and explains the wait.
- **Single worker:** Jobs are processed one at a time by one uvicorn process; up to 3 additional uploads can wait before the API returns `429`. Do not increase `--workers` without moving the queue/limiter into shared storage.
- **Upload limits:** Default maximum is 400 MB per file. Uploads are streamed to disk, but very long files still take time to split; FLAC is re-encoded losslessly chunk by chunk while other formats use stream copy.
- **No accounts or long-term library:** Anyone with a job ID can access that job until it expires. Do not use it for sensitive recordings.
- **Formats:** Output keeps the input extension. Supported inputs are MP3, M4A, WAV, OGG, AAC, and FLAC.
- **Not included:** transcription, waveform editing, merging, overlapping or pitched cuts, and lossy re-encoding.

## Cost notes

- **Vercel Hobby (free):** serves the static Vite frontend from Vercel's CDN. No serverless functions are used, so the function body limit does not apply.
- **Render Free (free):** 512 MB RAM, 0.1 CPU, 750 instance hours per month, no persistent disk. Spins down after 15 minutes of inactivity. The service must be a Docker web service so `ffmpeg`/`ffprobe` are installed.
- No database, object storage, or paid add-ons are required.

## Verification

```bash
python3 -m pytest -q                 # CLI tests
cd backend && python3 -m pytest -q   # Backend tests
cd frontend && npm test && npm run build
```

For a local production-style check, run the backend with `ALLOWED_ORIGINS=http://127.0.0.1:4173`, build the frontend with `VITE_API_BASE_URL=http://127.0.0.1:8000`, and serve `frontend/dist` with `npm run preview -- --port 4173`.
