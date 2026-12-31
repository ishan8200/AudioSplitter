from __future__ import annotations

import logging
import math
import shutil
import threading
from collections import deque
from pathlib import Path

from app.config import Settings
from app.models import ChunkInfo, SourceInfo
from app.splitter import (
    ProbeError,
    SplitError,
    probe_duration,
    source_path,
    split_file,
)
from app.store import JobStore

logger = logging.getLogger(__name__)

GENERIC_ERROR = "Could not process this audio file. Please try again."
MISSING_SOURCE_ERROR = (
    "The uploaded audio file is no longer available. Please upload it again."
)


class JobWorker:
    """Single background thread that processes chunking jobs one at a time."""

    def __init__(
        self,
        store: JobStore,
        settings: Settings,
        splitter=split_file,
        prober=probe_duration,
    ):
        self.store = store
        self.settings = settings
        self._splitter = splitter
        self._prober = prober
        self._condition = threading.Condition()
        self._pending: deque[str] = deque()
        self._busy = False
        self._stopping = False
        self._idle = threading.Event()
        self._idle.set()
        self._thread: threading.Thread | None = None

    @property
    def max_queue(self) -> int:
        return max(0, int(self.settings.max_queued_jobs))

    @property
    def queued_count(self) -> int:
        with self._condition:
            return len(self._pending)

    def start(self) -> None:
        with self._condition:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stopping = False
            self._thread = threading.Thread(
                target=self._run,
                name="audio-chunker-worker",
                daemon=True,
            )
            self._thread.start()

    def stop(self) -> None:
        with self._condition:
            self._stopping = True
            self._pending.clear()
            self._condition.notify_all()
            thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=5)

    def submit(self, job_id: str) -> bool:
        with self._condition:
            if self._stopping:
                return False
            capacity = self.max_queue
            # With capacity 0, a job may only run when the worker is free.
            idle_slot = capacity == 0 and not self._busy and not self._pending
            if len(self._pending) >= capacity and not idle_slot:
                return False
            self._pending.append(job_id)
            self._idle.clear()
            self._condition.notify()
            return True

    def wait_idle(self, timeout: float = 10) -> bool:
        return self._idle.wait(timeout)

    def _run(self) -> None:
        while True:
            with self._condition:
                while not self._pending and not self._stopping:
                    self._condition.wait()
                if self._stopping:
                    self._idle.set()
                    break
                job_id = self._pending.popleft()
                self._busy = True
                self._idle.clear()
            try:
                self._process(job_id)
            finally:
                with self._condition:
                    self._busy = False
                    if not self._pending or self._stopping:
                        self._idle.set()
                    self._condition.notify_all()

    def _process(self, job_id: str) -> None:
        job = self.store.get(job_id, touch=False)
        if job is None:
            return
        try:
            job = self.store.update(job_id, status="processing", error=None)
        except KeyError:
            return

        job_dir = self.store.job_dir(job_id)
        chunks_dir = job_dir / "chunks"
        original_name = job.source.filename if job.source else "audio"
        source_file = source_path(job_dir, original_name)
        try:
            if not source_file.is_file():
                raise SplitError(MISSING_SOURCE_ERROR)
            size_bytes = source_file.stat().st_size
            source_duration = float(self._prober(source_file))
            if not math.isfinite(source_duration) or source_duration <= 0:
                raise ProbeError("Could not read this audio file's duration.")

            chunk_seconds = job.chunk_minutes * 60.0
            paths = list(
                self._splitter(
                    source_file,
                    chunks_dir,
                    chunk_seconds,
                    job.pattern,
                    job.title,
                )
            )
            if not paths:
                raise SplitError("No audio chunks were produced from this file.")

            chunks: list[ChunkInfo] = []
            cursor = 0.0
            for index, path in enumerate(paths, start=1):
                path = Path(path)
                chunk_duration = float(self._prober(path))
                if not math.isfinite(chunk_duration) or chunk_duration <= 0:
                    raise ProbeError("Could not read a generated chunk's duration.")
                start = cursor
                end = start + chunk_duration
                cursor = end
                chunks.append(
                    ChunkInfo(
                        index=index,
                        filename=path.name,
                        start_seconds=start,
                        end_seconds=end,
                        duration_seconds=chunk_duration,
                        size_bytes=path.stat().st_size,
                        audio_url=f"/api/jobs/{job_id}/chunks/{index}",
                        download_url=(
                            f"/api/jobs/{job_id}/chunks/{index}?download=1"
                        ),
                    )
                )

            source_info = SourceInfo(
                filename=original_name,
                size_bytes=size_bytes,
                duration_seconds=source_duration,
            )
            try:
                self.store.update(
                    job_id,
                    status="ready",
                    error=None,
                    source=source_info,
                    chunks=chunks,
                )
            except KeyError:
                # The job was removed while processing; drop our leftovers.
                shutil.rmtree(chunks_dir, ignore_errors=True)
        except Exception as exc:
            logger.warning("Job %s failed: %s", job_id, exc)
            shutil.rmtree(chunks_dir, ignore_errors=True)
            if isinstance(exc, (ProbeError, SplitError)) and str(exc):
                message = str(exc)
            else:
                message = GENERIC_ERROR
            try:
                self.store.update(job_id, status="failed", error=message, chunks=[])
            except KeyError:
                pass
        finally:
            try:
                source_file.unlink(missing_ok=True)
            except OSError:
                logger.warning("Could not remove source file for job %s", job_id)
