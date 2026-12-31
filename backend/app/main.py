from __future__ import annotations

import logging
import math
import os
import tempfile
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from starlette.background import BackgroundTask
from starlette.datastructures import UploadFile

from app.archives import build_zip
from app.config import Settings
from app.models import Job, SourceInfo
from app.naming import validate_pattern, zip_filename
from app.ratelimit import SlidingWindowLimiter
from app.splitter import source_path
from app.store import JobStore
from app.worker import JobWorker

logger = logging.getLogger(__name__)

SUPPORTED_EXTENSIONS = (".mp3", ".m4a", ".wav", ".ogg", ".aac", ".flac")
DEFAULT_CHUNK_MINUTES = 10.0
MIN_CHUNK_MINUTES = 1.0
MAX_CHUNK_MINUTES = 120.0
MAX_NAME_LENGTH = 200
DEFAULT_PATTERN = "{name}_{index:03d}"
UPLOAD_BLOCK_BYTES = 1024 * 1024
# Allowance for multipart boundaries and the small text fields next to the file.
MULTIPART_OVERHEAD_BYTES = 1024 * 1024
ZIP_TMP_DIR_NAME = "zip-tmp"
CLEANUP_INTERVAL_SECONDS = 60.0

MEDIA_TYPES = {
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".aac": "audio/aac",
    ".flac": "audio/flac",
}

UPLOAD_BUSY_DETAIL = (
    "The server is busy with other uploads. Please try again in a minute."
)
EXPIRED_CHUNKS_DETAIL = (
    "These chunk files are no longer available. Please upload the audio again."
)
JOB_NOT_FOUND_DETAIL = (
    "Job not found or expired. Please upload the file again."
)


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    first = forwarded.split(",")[0].strip()
    if first:
        return first
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _error(
    status_code: int,
    detail: str,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"detail": detail},
        headers=headers,
    )


def _too_large(settings: Settings) -> JSONResponse:
    return _error(
        413,
        f"File is too large. Maximum upload size is {settings.max_upload_mb} MB.",
    )


def _safe_unlink(path: Path) -> None:
    try:
        Path(path).unlink(missing_ok=True)
    except OSError:
        logger.warning("Could not remove temporary file %s", path)


def _job_not_found() -> HTTPException:
    return HTTPException(status_code=404, detail=JOB_NOT_FOUND_DETAIL)


def _require_ready(job: Job) -> None:
    if job.status == "ready":
        return
    if job.status == "failed":
        raise HTTPException(
            status_code=409,
            detail=job.error or "This job failed. Please upload the file again.",
        )
    raise HTTPException(
        status_code=409,
        detail="This job is still processing. Please wait a moment.",
    )


def _parse_indices(raw: str | None) -> list[int] | None:
    if raw is None:
        return None
    if not raw.strip():
        raise ValueError("Indices must be a comma-separated list of chunk numbers.")
    values: list[int] = []
    for token in raw.split(","):
        token = token.strip()
        if not token.isdigit():
            raise ValueError("Indices must be a comma-separated list of chunk numbers.")
        values.append(int(token))
    return list(dict.fromkeys(values))


def _parse_chunk_minutes(raw: object) -> float:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return DEFAULT_CHUNK_MINUTES
    if not isinstance(raw, str):
        raise ValueError("Chunk length must be a number of minutes between 1 and 120.")
    try:
        value = float(raw.strip())
    except ValueError as exc:
        raise ValueError(
            "Chunk length must be a number of minutes between 1 and 120."
        ) from exc
    if not math.isfinite(value) or not (
        MIN_CHUNK_MINUTES <= value <= MAX_CHUNK_MINUTES
    ):
        raise ValueError("Chunk length must be between 1 and 120 minutes.")
    return value


def create_app(
    settings: Settings | None = None,
    start_background: bool = True,
) -> FastAPI:
    resolved = settings or Settings.from_env()
    resolved.data_dir.mkdir(parents=True, exist_ok=True)
    store = JobStore(resolved)
    worker = JobWorker(store, resolved)
    limiter = SlidingWindowLimiter(
        limit=resolved.upload_rate_limit,
        window_seconds=resolved.upload_rate_window_minutes * 60.0,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        stop_event = threading.Event()
        cleanup_thread: threading.Thread | None = None
        if start_background:
            try:
                store.cleanup_expired()
            except Exception:
                logger.exception("Startup cleanup failed")
            worker.start()

            def cleanup_loop() -> None:
                while not stop_event.wait(CLEANUP_INTERVAL_SECONDS):
                    try:
                        store.cleanup_expired()
                    except Exception:
                        logger.exception("Periodic cleanup failed")

            cleanup_thread = threading.Thread(
                target=cleanup_loop,
                name="audio-chunker-cleanup",
                daemon=True,
            )
            cleanup_thread.start()
        try:
            yield
        finally:
            if start_background:
                stop_event.set()
                worker.stop()
                if cleanup_thread is not None:
                    cleanup_thread.join(timeout=2)

    app = FastAPI(title="Audio Chunker API", version="1.0.0", lifespan=lifespan)
    app.state.settings = resolved
    app.state.store = store
    app.state.worker = worker
    app.state.limiter = limiter
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(resolved.allowed_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["*"],
        expose_headers=[
            "Content-Disposition",
            "Content-Range",
            "Accept-Ranges",
            "Content-Length",
        ],
    )

    @app.get("/api/health")
    def health(request: Request) -> dict:
        app_settings: Settings = request.app.state.settings
        return {
            "status": "ok",
            "max_upload_mb": app_settings.max_upload_mb,
            "supported_extensions": list(SUPPORTED_EXTENSIONS),
        }

    @app.post("/api/jobs", status_code=202, response_model=Job)
    async def create_job(request: Request):
        app_settings: Settings = request.app.state.settings
        app_store: JobStore = request.app.state.store
        app_worker: JobWorker = request.app.state.worker
        app_limiter: SlidingWindowLimiter = request.app.state.limiter

        allowed, retry_after = app_limiter.check(_client_ip(request))
        if not allowed:
            return _error(
                429,
                f"Too many uploads. Please wait {retry_after} seconds and try again.",
                {"Retry-After": str(retry_after)},
            )

        content_length = request.headers.get("content-length")
        if content_length:
            try:
                declared = int(content_length)
            except ValueError:
                declared = 0
            if declared > app_settings.max_upload_bytes + MULTIPART_OVERHEAD_BYTES:
                return _too_large(app_settings)

        try:
            form = await request.form()
        except Exception:
            return _error(400, "Could not read the upload form. Please try again.")

        try:
            raw_file = form.get("file")
            raw_name = form.get("name")
            raw_chunk_minutes = form.get("chunk_minutes")
            raw_pattern = form.get("pattern")

            if not isinstance(raw_name, str):
                return _error(400, "Name is required.")
            name = raw_name.strip()
            if not name:
                return _error(400, "Name is required.")
            if len(name) > MAX_NAME_LENGTH:
                return _error(
                    400, f"Name is too long (max {MAX_NAME_LENGTH} characters)."
                )

            try:
                chunk_minutes = _parse_chunk_minutes(raw_chunk_minutes)
            except ValueError as exc:
                return _error(400, str(exc))

            if raw_pattern is None:
                pattern = DEFAULT_PATTERN
            elif isinstance(raw_pattern, str):
                pattern = raw_pattern
                pattern_error = validate_pattern(pattern)
                if pattern_error:
                    return _error(400, pattern_error)
            else:
                return _error(400, "Pattern must be a string.")

            if not isinstance(raw_file, UploadFile) or not raw_file.filename:
                return _error(400, "Choose an audio file to upload.")
            original_name = (
                raw_file.filename.replace("\\", "/").rsplit("/", 1)[-1].strip()
            )
            extension = Path(original_name).suffix.lower()
            if not original_name or extension not in SUPPORTED_EXTENSIONS:
                return _error(
                    400,
                    "Unsupported file type. Upload an MP3, M4A, WAV, OGG, AAC, or FLAC audio file.",
                )

            job = app_store.create(
                name=name,
                chunk_minutes=chunk_minutes,
                pattern=pattern,
                source_filename=original_name,
                source_ext=extension,
            )
            destination = source_path(app_store.job_dir(job.id), original_name)
            written = 0
            too_large = False
            try:
                with destination.open("wb") as output:
                    while True:
                        block = await raw_file.read(UPLOAD_BLOCK_BYTES)
                        if not block:
                            break
                        written += len(block)
                        if written > app_settings.max_upload_bytes:
                            too_large = True
                            break
                        output.write(block)
            except Exception:
                logger.exception("Failed while saving upload for job %s", job.id)
                app_store.delete(job.id)
                return _error(
                    400,
                    "Could not save the uploaded file. Please try again.",
                )
            if too_large:
                app_store.delete(job.id)
                return _too_large(app_settings)
            if written == 0:
                app_store.delete(job.id)
                return _error(400, "The uploaded file is empty.")

            try:
                app_store.update(
                    job.id,
                    source=SourceInfo(
                        filename=original_name,
                        size_bytes=written,
                        duration_seconds=None,
                    ),
                )
            except KeyError:
                return _job_not_found()

            if not app_worker.submit(job.id):
                app_store.delete(job.id)
                return _error(429, UPLOAD_BUSY_DETAIL)

            latest = app_store.get(job.id, touch=False)
            return latest or job
        finally:
            try:
                await form.close()
            except Exception:
                logger.debug("Could not close upload form", exc_info=True)

    @app.get("/api/jobs/{job_id}", response_model=Job)
    def get_job(job_id: str, request: Request) -> Job:
        app_store: JobStore = request.app.state.store
        job = app_store.get(job_id)
        if job is None:
            raise _job_not_found()
        return job

    @app.delete("/api/jobs/{job_id}", status_code=204)
    def delete_job(job_id: str, request: Request) -> Response:
        app_store: JobStore = request.app.state.store
        if not app_store.delete(job_id):
            raise _job_not_found()
        return Response(status_code=204)

    @app.get("/api/jobs/{job_id}/chunks/{index}")
    def get_chunk(
        job_id: str,
        index: int,
        request: Request,
        download: bool = False,
    ):
        app_store: JobStore = request.app.state.store
        job = app_store.get(job_id)
        if job is None:
            raise _job_not_found()
        _require_ready(job)
        chunk = next((item for item in job.chunks if item.index == index), None)
        if chunk is None:
            raise HTTPException(status_code=404, detail="Chunk not found.")
        path = app_store.job_dir(job_id) / "chunks" / chunk.filename
        if not path.is_file():
            raise HTTPException(status_code=404, detail=EXPIRED_CHUNKS_DETAIL)
        return FileResponse(
            path,
            media_type=MEDIA_TYPES.get(
                path.suffix.lower(), "application/octet-stream"
            ),
            filename=chunk.filename,
            content_disposition_type="attachment" if download else "inline",
        )

    @app.get("/api/jobs/{job_id}/download.zip")
    def download_zip(job_id: str, request: Request):
        app_settings: Settings = request.app.state.settings
        app_store: JobStore = request.app.state.store
        job = app_store.get(job_id)
        if job is None:
            raise _job_not_found()
        _require_ready(job)

        raw_indices = (
            request.query_params.get("indices")
            if "indices" in request.query_params
            else None
        )
        try:
            selected_indices = _parse_indices(raw_indices)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

        zip_dir = app_settings.data_dir / ZIP_TMP_DIR_NAME
        zip_dir.mkdir(parents=True, exist_ok=True)
        file_descriptor, temp_name = tempfile.mkstemp(
            prefix="chunks-", suffix=".zip", dir=zip_dir
        )
        os.close(file_descriptor)
        temp_path = Path(temp_name)
        try:
            build_zip(
                job,
                app_store.job_dir(job_id) / "chunks",
                temp_path,
                selected_indices,
            )
        except ValueError as exc:
            _safe_unlink(temp_path)
            raise HTTPException(status_code=400, detail=str(exc))
        except FileNotFoundError:
            _safe_unlink(temp_path)
            raise HTTPException(status_code=404, detail=EXPIRED_CHUNKS_DETAIL)
        except Exception:
            _safe_unlink(temp_path)
            logger.exception("Failed to build ZIP for job %s", job_id)
            raise HTTPException(
                status_code=500,
                detail="Could not create the ZIP archive. Please try again.",
            )
        return FileResponse(
            temp_path,
            media_type="application/zip",
            filename=zip_filename(job.title),
            background=BackgroundTask(_safe_unlink, temp_path),
        )

    return app


app = create_app()
