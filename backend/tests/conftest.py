from __future__ import annotations

import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

DEFAULT_PATTERN = "{name}_{index:03d}"


@pytest.fixture(scope="session")
def mp3_bytes(tmp_path_factory) -> bytes:
    """A 130-second, 32 kbps MP3 (~520 KB), small enough for a 1 MB test cap."""
    path = tmp_path_factory.mktemp("media") / "lecture-130s.mp3"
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
            "sine=frequency=440:duration=130",
            "-ar",
            "44100",
            "-ac",
            "1",
            "-b:a",
            "32k",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise AssertionError(f"ffmpeg failed: {result.stderr}")
    data = path.read_bytes()
    assert len(data) < 1024 * 1024, "test MP3 must fit in the 1 MB test upload cap"
    return data


def make_settings(tmp_path: Path, **overrides) -> Settings:
    values = dict(
        data_dir=tmp_path / "data",
        allowed_origins=["https://app.vercel.app"],
        max_upload_mb=1,
        job_ttl_minutes=30,
        max_queued_jobs=3,
        upload_rate_limit=5,
        upload_rate_window_minutes=10,
    )
    values.update(overrides)
    return Settings(**values)


def make_client(settings: Settings) -> TestClient:
    return TestClient(create_app(settings))


def upload_audio(
    client: TestClient,
    audio: bytes | None,
    *,
    filename: str = "lecture.mp3",
    name: str | None = "Biology / Cells",
    chunk_minutes: str | None = "1",
    pattern: str | None = DEFAULT_PATTERN,
):
    data: dict[str, str] = {}
    if name is not None:
        data["name"] = name
    if chunk_minutes is not None:
        data["chunk_minutes"] = str(chunk_minutes)
    if pattern is not None:
        data["pattern"] = pattern
    files = {"file": (filename, audio, "audio/mpeg")} if audio is not None else None
    return client.post("/api/jobs", data=data, files=files)


def wait_for_job(
    client: TestClient,
    job_id: str,
    statuses: tuple[str, ...] = ("ready", "failed"),
    timeout: float = 30.0,
) -> dict:
    deadline = time.monotonic() + timeout
    last: dict | None = None
    while time.monotonic() < deadline:
        response = client.get(f"/api/jobs/{job_id}")
        assert response.status_code == 200, response.text
        last = response.json()
        if last["status"] in statuses:
            return last
        time.sleep(0.05)
    raise AssertionError(f"job {job_id} did not reach {statuses}; last={last}")


def upload_and_wait(client: TestClient, audio: bytes, **kwargs) -> dict:
    response = upload_audio(client, audio, **kwargs)
    assert response.status_code == 202, response.text
    return wait_for_job(client, response.json()["id"])


def zip_temp_files(settings: Settings) -> list[Path]:
    directory = settings.data_dir / "zip-tmp"
    return list(directory.glob("*.zip")) if directory.is_dir() else []
