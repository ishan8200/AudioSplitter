from __future__ import annotations

import re
import secrets
import shutil
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app.config import Settings
from app.models import Job

_JOB_ID = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_now() -> str:
    return utc_now().isoformat()


def parse_timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


class JobStore:
    """Filesystem-backed temporary job store, safe for one process and threads."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.jobs_dir = settings.data_dir / "jobs"
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    def job_dir(self, job_id: str) -> Path:
        if not _JOB_ID.match(job_id):
            raise ValueError("invalid job id")
        return self.jobs_dir / job_id

    def _meta_path(self, job_id: str) -> Path:
        return self.job_dir(job_id) / "job.json"

    def _load(self, job_id: str) -> Job | None:
        try:
            path = self._meta_path(job_id)
        except ValueError:
            return None
        if not path.is_file():
            return None
        try:
            return Job.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValidationError, ValueError):
            return None

    def _write(self, job: Job) -> None:
        directory = self.job_dir(job.id)
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / "job.json"
        temp = directory / f".job-{secrets.token_hex(6)}.tmp"
        try:
            temp.write_text(job.model_dump_json(indent=2), encoding="utf-8")
            temp.replace(target)
        finally:
            if temp.exists():
                temp.unlink()

    def create(
        self,
        name: str,
        chunk_minutes: float,
        pattern: str,
        source_filename: str,
        source_ext: str,
    ) -> Job:
        del source_ext  # the upload route saves source<ext>; metadata does not need it
        with self._lock:
            while True:
                job_id = secrets.token_urlsafe(18)
                if not (self.jobs_dir / job_id).exists():
                    break
            now = iso_now()
            job = Job(
                id=job_id,
                title=name.strip(),
                chunk_minutes=chunk_minutes,
                pattern=pattern,
                created_at=now,
                last_accessed_at=now,
                source={"filename": source_filename, "size_bytes": 0, "duration_seconds": None},
                zip_url=f"/api/jobs/{job_id}/download.zip",
            )
            self.job_dir(job_id).mkdir(parents=True, exist_ok=False)
            self._write(job)
            return job

    def get(self, job_id: str, touch: bool = True) -> Job | None:
        with self._lock:
            job = self._load(job_id)
            if job is None:
                return None
            if touch:
                job = job.model_copy(update={"last_accessed_at": iso_now()})
                self._write(job)
            return job

    def update(self, job_id: str, **changes: Any) -> Job:
        with self._lock:
            job = self._load(job_id)
            if job is None:
                raise KeyError(job_id)
            data = job.model_dump()
            data.update(changes)
            if "last_accessed_at" not in changes:
                data["last_accessed_at"] = iso_now()
            updated = Job.model_validate(data)
            self._write(updated)
            return updated

    def delete(self, job_id: str) -> bool:
        with self._lock:
            try:
                directory = self.job_dir(job_id)
            except ValueError:
                return False
            if not directory.exists():
                return False
            shutil.rmtree(directory, ignore_errors=True)
            return not directory.exists()

    def cleanup_expired(self, now: datetime | None = None) -> list[str]:
        current = now or utc_now()
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        ttl = timedelta(minutes=self.settings.job_ttl_minutes)
        removed: list[str] = []
        with self._lock:
            if not self.jobs_dir.is_dir():
                return removed
            for directory in sorted(self.jobs_dir.iterdir()):
                if not directory.is_dir():
                    continue
                job = self._load(directory.name)
                if job is None:
                    shutil.rmtree(directory, ignore_errors=True)
                    continue
                if job.status == "processing":
                    continue
                try:
                    last_access = parse_timestamp(job.last_accessed_at)
                except ValueError:
                    last_access = current - ttl - timedelta(seconds=1)
                if current - last_access > ttl:
                    shutil.rmtree(directory, ignore_errors=True)
                    if not directory.exists():
                        removed.append(job.id)
        return removed
