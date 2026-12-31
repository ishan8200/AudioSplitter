from __future__ import annotations

import subprocess
import threading
import time
from pathlib import Path

import pytest

from app.config import Settings
from app.splitter import source_path
from app.store import JobStore
from app.worker import JobWorker

PATTERN = "{name}_{index:03d}"


def make_settings(tmp_path: Path, **overrides) -> Settings:
    values = dict(
        data_dir=tmp_path / "data",
        allowed_origins=["http://localhost:5173"],
        max_upload_mb=10,
        job_ttl_minutes=30,
        max_queued_jobs=3,
    )
    values.update(overrides)
    return Settings(**values)


def make_mp3(path: Path, seconds: float = 7) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:duration={seconds}",
            "-ar",
            "44100",
            "-ac",
            "1",
            "-b:a",
            "64k",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise AssertionError(f"ffmpeg failed: {result.stderr}")
    return path


def wait_for_terminal(store: JobStore, job_id: str, timeout: float = 20.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = store.get(job_id, touch=False)
        assert job is not None
        if job.status in {"ready", "failed"}:
            return job
        time.sleep(0.02)
    raise AssertionError(f"job {job_id} did not finish in {timeout}s")


def test_worker_splits_job_into_cumulative_chunks_and_removes_source(tmp_path):
    settings = make_settings(tmp_path)
    store = JobStore(settings)
    job = store.create("My Lecture", 0.05, PATTERN, "lecture.mp3", ".mp3")
    source = source_path(store.job_dir(job.id), "lecture.mp3")
    make_mp3(source, seconds=7)
    worker = JobWorker(store, settings)
    worker.start()
    try:
        assert worker.submit(job.id) is True
        final = wait_for_terminal(store, job.id)
        assert worker.wait_idle(10) is True
    finally:
        worker.stop()

    assert final.status == "ready", final.error
    assert final.error is None
    assert final.source is not None
    assert final.source.filename == "lecture.mp3"
    assert final.source.size_bytes > 0
    assert final.source.duration_seconds == pytest.approx(7.0, abs=0.3)
    assert len(final.chunks) == 3
    assert [chunk.index for chunk in final.chunks] == [1, 2, 3]
    assert [chunk.filename for chunk in final.chunks] == [
        "My Lecture_001.mp3",
        "My Lecture_002.mp3",
        "My Lecture_003.mp3",
    ]
    assert final.chunks[0].start_seconds == 0
    for previous, following in zip(final.chunks, final.chunks[1:]):
        assert following.start_seconds == pytest.approx(previous.end_seconds, abs=1e-6)
    chunks_dir = store.job_dir(job.id) / "chunks"
    for chunk in final.chunks:
        assert chunk.end_seconds - chunk.start_seconds == pytest.approx(
            chunk.duration_seconds, abs=1e-6
        )
        path = chunks_dir / chunk.filename
        assert path.is_file()
        assert chunk.size_bytes == path.stat().st_size
        assert chunk.audio_url == f"/api/jobs/{job.id}/chunks/{chunk.index}"
        assert (
            chunk.download_url
            == f"/api/jobs/{job.id}/chunks/{chunk.index}?download=1"
        )
    assert final.chunks[-1].end_seconds == pytest.approx(
        final.source.duration_seconds, abs=0.5
    )
    assert not source.exists()
    assert not list(chunks_dir.glob(".staging-*"))


def test_worker_marks_invalid_audio_failed_and_removes_source(tmp_path):
    settings = make_settings(tmp_path)
    store = JobStore(settings)
    job = store.create("Bad File", 0.05, PATTERN, "bad.mp3", ".mp3")
    source = source_path(store.job_dir(job.id), "bad.mp3")
    source.write_bytes(b"definitely not audio")
    worker = JobWorker(store, settings)
    worker.start()
    try:
        assert worker.submit(job.id) is True
        final = wait_for_terminal(store, job.id)
        assert worker.wait_idle(10) is True
    finally:
        worker.stop()

    assert final.status == "failed"
    assert final.error
    assert len(final.error) <= 200
    assert final.chunks == []
    assert not source.exists()
    chunks_dir = store.job_dir(job.id) / "chunks"
    assert not chunks_dir.exists() or not list(chunks_dir.iterdir())


def test_worker_queue_cap_counts_only_waiting_jobs(tmp_path):
    settings = make_settings(tmp_path, max_queued_jobs=2)
    store = JobStore(settings)
    started = threading.Event()
    release = threading.Event()

    def blocking_splitter(source, output_dir, chunk_seconds, pattern, name):
        started.set()
        assert release.wait(10)
        target = Path(output_dir)
        target.mkdir(parents=True, exist_ok=True)
        chunk = target / "fake_chunk.mp3"
        chunk.write_bytes(b"fake")
        return [chunk]

    worker = JobWorker(
        store,
        settings,
        splitter=blocking_splitter,
        prober=lambda path: 7.0,
    )
    worker.start()
    try:
        jobs = [
            store.create(f"Job {i}", 0.05, PATTERN, f"j{i}.mp3", ".mp3")
            for i in range(4)
        ]
        for job in jobs:
            source_path(store.job_dir(job.id), f"j.mp3").write_bytes(b"placeholder")

        assert worker.max_queue == 2
        assert worker.submit(jobs[0].id) is True
        assert started.wait(5)
        assert worker.submit(jobs[1].id) is True
        assert worker.submit(jobs[2].id) is True
        assert worker.queued_count == 2
        assert worker.submit(jobs[3].id) is False

        release.set()
        assert worker.wait_idle(10) is True
    finally:
        release.set()
        worker.stop()


def test_worker_processes_queue_in_order_and_records_progress(tmp_path):
    settings = make_settings(tmp_path, max_queued_jobs=2)
    store = JobStore(settings)
    seen: list[Path] = []

    def recording_splitter(source, output_dir, chunk_seconds, pattern, name):
        seen.append(source)
        target = Path(output_dir)
        target.mkdir(parents=True, exist_ok=True)
        chunk = target / f"chunk_{len(seen):03d}.mp3"
        chunk.write_bytes(b"fake")
        return [chunk]

    worker = JobWorker(
        store,
        settings,
        splitter=recording_splitter,
        prober=lambda path: 7.0,
    )
    worker.start()
    try:
        jobs = [
            store.create(f"Job {i}", 0.05, PATTERN, f"j{i}.mp3", ".mp3")
            for i in range(3)
        ]
        for job in jobs:
            source_path(store.job_dir(job.id), f"j.mp3").write_bytes(b"placeholder")
            assert worker.submit(job.id) is True
        assert worker.wait_idle(10) is True
    finally:
        worker.stop()

    assert [path.name for path in seen] == ["source.mp3", "source.mp3", "source.mp3"]
    for job in jobs:
        final = store.get(job.id, touch=False)
        assert final is not None
        assert final.status == "ready"
        assert not source_path(store.job_dir(job.id), "j.mp3").exists()
