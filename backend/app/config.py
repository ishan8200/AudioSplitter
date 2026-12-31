from __future__ import annotations

import os
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_ALLOWED_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
]


@dataclass
class Settings:
    data_dir: Path
    allowed_origins: list[str] = field(default_factory=lambda: list(DEFAULT_ALLOWED_ORIGINS))
    max_upload_mb: int = 400
    job_ttl_minutes: int = 30
    max_queued_jobs: int = 3
    upload_rate_limit: int = 5
    upload_rate_window_minutes: int = 10

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        source = os.environ if env is None else env
        data_dir = source.get("DATA_DIR", "").strip()
        origins_raw = source.get("ALLOWED_ORIGINS", "").strip()
        origins = (
            [item.strip() for item in origins_raw.split(",") if item.strip()]
            if origins_raw
            else list(DEFAULT_ALLOWED_ORIGINS)
        )
        return cls(
            data_dir=Path(data_dir) if data_dir else Path(tempfile.gettempdir()) / "audio-chunker",
            allowed_origins=origins,
            max_upload_mb=int(source.get("MAX_UPLOAD_MB", "400")),
            job_ttl_minutes=int(source.get("JOB_TTL_MINUTES", "30")),
            max_queued_jobs=int(source.get("MAX_QUEUED_JOBS", "3")),
            upload_rate_limit=int(source.get("UPLOAD_RATE_LIMIT", "5")),
            upload_rate_window_minutes=int(source.get("UPLOAD_RATE_WINDOW_MINUTES", "10")),
        )
