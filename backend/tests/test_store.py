from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.config import Settings
from app.store import JobStore


def make_settings(tmp_path: Path, **overrides) -> Settings:
    values = dict(
        data_dir=tmp_path / "data",
        allowed_origins=["http://localhost:5173"],
        max_upload_mb=1,
        job_ttl_minutes=30,
    )
    values.update(overrides)
    return Settings(**values)


def test_settings_from_env_defaults_and_overrides(tmp_path, monkeypatch):
    defaults = Settings.from_env({})
    assert defaults.max_upload_mb == 400
    assert defaults.job_ttl_minutes == 30
    assert defaults.max_queued_jobs == 3
    assert defaults.upload_rate_limit == 5
    assert defaults.upload_rate_window_minutes == 10
    assert "http://localhost:5173" in defaults.allowed_origins
    assert str(defaults.data_dir).endswith("audio-chunker")
    assert defaults.max_upload_bytes == 400 * 1024 * 1024

    custom = Settings.from_env(
        {
            "DATA_DIR": str(tmp_path / "custom"),
            "ALLOWED_ORIGINS": "https://app.vercel.app, https://preview.vercel.app",
            "MAX_UPLOAD_MB": "25",
            "JOB_TTL_MINUTES": "5",
            "MAX_QUEUED_JOBS": "1",
            "UPLOAD_RATE_LIMIT": "2",
            "UPLOAD_RATE_WINDOW_MINUTES": "3",
        }
    )
    assert custom.data_dir == tmp_path / "custom"
    assert custom.allowed_origins == [
        "https://app.vercel.app",
        "https://preview.vercel.app",
    ]
    assert custom.max_upload_mb == 25
    assert custom.max_upload_bytes == 25 * 1024 * 1024
    assert custom.job_ttl_minutes == 5
    assert custom.max_queued_jobs == 1
    assert custom.upload_rate_limit == 2
    assert custom.upload_rate_window_minutes == 3


def test_create_get_and_touch(tmp_path):
    store = JobStore(make_settings(tmp_path))

    job = store.create(
        name="Biology / Cells",
        chunk_minutes=10,
        pattern="{name}_{index:03d}",
        source_filename="lecture.mp3",
        source_ext=".mp3",
    )

    job_dir = store.job_dir(job.id)
    assert job_dir.is_dir()
    assert (job_dir / "job.json").is_file()
    assert job.status == "queued"
    assert job.title == "Biology / Cells"
    assert job.zip_url == f"/api/jobs/{job.id}/download.zip"
    assert len(job.id) >= 20

    first = store.get(job.id)
    assert first is not None
    assert first.id == job.id

    later = job.last_accessed_at
    updated = store.update(job.id, status="ready", last_accessed_at="2000-01-01T00:00:00+00:00")
    assert updated.status == "ready"
    assert updated.last_accessed_at == "2000-01-01T00:00:00+00:00"
    assert updated.last_accessed_at != later

    reloaded = store.get(job.id, touch=False)
    assert reloaded is not None
    assert reloaded.status == "ready"
    assert not list(job_dir.glob("*.tmp"))


def test_get_rejects_unknown_and_traversal_ids(tmp_path):
    store = JobStore(make_settings(tmp_path))
    assert store.get("does-not-exist") is None
    assert store.get("../escape") is None
    assert store.get("") is None


def test_cleanup_expired_removes_ready_but_skips_processing(tmp_path):
    store = JobStore(make_settings(tmp_path))
    ready = store.create("Ready", 10, "{name}_{index:03d}", "a.mp3", ".mp3")
    processing = store.create("Processing", 10, "{name}_{index:03d}", "b.mp3", ".mp3")
    store.update(ready.id, status="ready", last_accessed_at="2026-01-01T00:00:00+00:00")
    store.update(
        processing.id,
        status="processing",
        last_accessed_at="2026-01-01T00:00:00+00:00",
    )

    now = datetime(2026, 1, 1, 0, 31, tzinfo=timezone.utc)
    removed = store.cleanup_expired(now=now)

    assert removed == [ready.id]
    assert store.get(ready.id, touch=False) is None
    assert store.get(processing.id, touch=False) is not None
    assert not store.job_dir(ready.id).exists()


def test_cleanup_keeps_fresh_jobs_and_removes_orphans(tmp_path):
    store = JobStore(make_settings(tmp_path))
    fresh = store.create("Fresh", 10, "{name}_{index:03d}", "a.mp3", ".mp3")
    orphan = store.jobs_dir / "orphan-dir"
    orphan.mkdir()

    now = datetime.now(timezone.utc) + timedelta(minutes=1)
    removed = store.cleanup_expired(now=now)

    assert fresh.id not in removed
    assert store.get(fresh.id, touch=False) is not None
    assert not orphan.exists()


def test_delete(tmp_path):
    store = JobStore(make_settings(tmp_path))
    job = store.create("Temp", 10, "{name}_{index:03d}", "a.mp3", ".mp3")
    assert store.delete(job.id) is True
    assert store.get(job.id, touch=False) is None
    assert store.delete(job.id) is False
    assert store.delete("../nope") is False
