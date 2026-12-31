from __future__ import annotations

import csv
import io
import zipfile
from urllib.parse import quote

import pytest

from conftest import (
    DEFAULT_PATTERN,
    make_client,
    make_settings,
    upload_and_wait,
    upload_audio,
    wait_for_job,
    zip_temp_files,
)

MANIFEST_HEADER = [
    "index",
    "filename",
    "start_seconds",
    "end_seconds",
    "duration_seconds",
    "size_bytes",
]


@pytest.fixture(scope="module")
def shared_job(tmp_path_factory, mp3_bytes):
    settings = make_settings(tmp_path_factory.mktemp("shared"))
    with make_client(settings) as client:
        response = upload_audio(
            client,
            mp3_bytes,
            name="Biology / Cells",
            chunk_minutes="1",
            pattern=DEFAULT_PATTERN,
        )
        assert response.status_code == 202, response.text
        upload_body = response.json()
        job = wait_for_job(client, upload_body["id"])
        assert job["status"] == "ready", job
        yield settings, client, job, upload_body


def read_zip(payload: bytes) -> tuple[zipfile.ZipFile, list[str]]:
    archive = zipfile.ZipFile(io.BytesIO(payload))
    assert archive.testzip() is None
    return archive, archive.namelist()


def parse_manifest(archive: zipfile.ZipFile) -> tuple[list[str], list[dict[str, str]]]:
    text = archive.read("manifest.csv").decode("utf-8")
    reader = csv.DictReader(io.StringIO(text))
    rows = list(reader)
    return list(reader.fieldnames or []), rows


def test_health_returns_status_limits_and_extensions(tmp_path):
    settings = make_settings(tmp_path, max_upload_mb=25)
    with make_client(settings) as client:
        response = client.get("/api/health")
        assert response.status_code == 200
        assert response.json() == {
            "status": "ok",
            "max_upload_mb": 25,
            "supported_extensions": [
                ".mp3",
                ".m4a",
                ".wav",
                ".ogg",
                ".aac",
                ".flac",
            ],
        }


def test_upload_valid_mp3_reaches_ready(shared_job):
    settings, client, job, upload_body = shared_job
    del client
    job_id = job["id"]

    assert upload_body["id"] == job_id
    assert upload_body["status"] in {"queued", "processing", "ready"}
    assert upload_body["zip_url"] == f"/api/jobs/{job_id}/download.zip"
    assert len(job_id) >= 20

    assert job["title"] == "Biology / Cells"
    assert job["status"] == "ready"
    assert job["error"] is None
    assert job["chunk_minutes"] == 1.0
    assert job["pattern"] == DEFAULT_PATTERN
    assert job["zip_url"] == f"/api/jobs/{job_id}/download.zip"
    assert job["source"]["filename"] == "lecture.mp3"
    assert job["source"]["size_bytes"] > 0
    assert job["source"]["duration_seconds"] == pytest.approx(130.0, abs=0.5)

    chunks = job["chunks"]
    assert len(chunks) == 3
    for index, chunk in enumerate(chunks, start=1):
        assert chunk["index"] == index
        assert chunk["filename"] == f"Biology _ Cells_{index:03d}.mp3"
        assert chunk["audio_url"] == f"/api/jobs/{job_id}/chunks/{index}"
        assert chunk["download_url"] == f"/api/jobs/{job_id}/chunks/{index}?download=1"
        assert chunk["size_bytes"] > 0
        assert chunk["duration_seconds"] > 0
    assert chunks[0]["start_seconds"] == 0
    assert chunks[1]["start_seconds"] == pytest.approx(chunks[0]["end_seconds"])
    assert chunks[2]["start_seconds"] == pytest.approx(chunks[1]["end_seconds"])
    assert chunks[-1]["end_seconds"] == pytest.approx(
        job["source"]["duration_seconds"], abs=0.5
    )

    job_dir = settings.data_dir / "jobs" / job_id
    assert not (job_dir / "source.mp3").exists()
    for chunk in chunks:
        assert (job_dir / "chunks" / chunk["filename"]).is_file()


def test_chunk_serving_supports_ranges_and_attachment(shared_job):
    _, client, job, _ = shared_job
    first = job["chunks"][0]
    url = first["audio_url"]

    full = client.get(url)
    assert full.status_code == 200
    assert full.headers["content-type"].startswith("audio/")
    assert full.headers.get("accept-ranges") == "bytes"
    assert full.headers.get("content-disposition", "").startswith("inline")
    assert len(full.content) == first["size_bytes"]

    ranged = client.get(url, headers={"Range": "bytes=0-99"})
    assert ranged.status_code == 206
    assert len(ranged.content) == 100
    assert ranged.content == full.content[:100]
    assert ranged.headers["content-range"] == f"bytes 0-99/{len(full.content)}"
    assert ranged.headers["content-length"] == "100"

    download = client.get(first["download_url"])
    assert download.status_code == 200
    assert download.content == full.content
    disposition = download.headers.get("content-disposition", "")
    assert disposition.startswith("attachment")
    assert quote(first["filename"]) in disposition or first["filename"] in disposition

    other = client.get(job["chunks"][1]["audio_url"])
    assert other.status_code == 200
    assert other.content != full.content


def test_zip_with_selected_indices_contains_chunks_and_manifest(shared_job):
    settings, client, job, _ = shared_job
    job_id = job["id"]

    response = client.get(
        f"/api/jobs/{job_id}/download.zip", params={"indices": "1,3"}
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/zip")
    disposition = response.headers.get("content-disposition", "")
    assert disposition.startswith("attachment")
    assert "_chunks.zip" in disposition

    archive, names = read_zip(response.content)
    expected = [job["chunks"][0]["filename"], job["chunks"][2]["filename"]]
    assert names == [*expected, "manifest.csv"]
    assert job["chunks"][1]["filename"] not in names

    selected = [job["chunks"][0], job["chunks"][2]]
    for chunk in selected:
        assert len(archive.read(chunk["filename"])) == chunk["size_bytes"]

    header, rows = parse_manifest(archive)
    assert header == MANIFEST_HEADER
    assert [row["index"] for row in rows] == ["1", "3"]
    assert [row["filename"] for row in rows] == expected
    for row, chunk in zip(rows, selected):
        assert int(row["size_bytes"]) == chunk["size_bytes"]
        assert float(row["start_seconds"]) == pytest.approx(chunk["start_seconds"])
        assert float(row["end_seconds"]) == pytest.approx(chunk["end_seconds"])
        assert float(row["duration_seconds"]) == pytest.approx(
            chunk["duration_seconds"]
        )
    assert zip_temp_files(settings) == []


def test_zip_without_indices_contains_all_chunks(shared_job):
    settings, client, job, _ = shared_job
    job_id = job["id"]

    response = client.get(f"/api/jobs/{job_id}/download.zip")
    assert response.status_code == 200

    archive, names = read_zip(response.content)
    expected = [chunk["filename"] for chunk in job["chunks"]]
    assert set(names) == {*expected, "manifest.csv"}
    assert len(names) == len(expected) + 1

    header, rows = parse_manifest(archive)
    assert header == MANIFEST_HEADER
    assert [row["index"] for row in rows] == ["1", "2", "3"]
    assert [row["filename"] for row in rows] == expected
    for chunk in job["chunks"]:
        assert len(archive.read(chunk["filename"])) == chunk["size_bytes"]
    assert zip_temp_files(settings) == []


@pytest.mark.parametrize("indices", ["1,9", "abc", "0", "1,,2", "", "1.5", "-1"])
def test_zip_rejects_invalid_indices(shared_job, indices):
    settings, client, job, _ = shared_job
    response = client.get(
        f"/api/jobs/{job['id']}/download.zip", params={"indices": indices}
    )
    assert response.status_code == 400
    assert "detail" in response.json()
    assert zip_temp_files(settings) == []


def test_zip_deduplicates_repeated_indices(shared_job):
    settings, client, job, _ = shared_job
    response = client.get(
        f"/api/jobs/{job['id']}/download.zip", params={"indices": "3,1,3"}
    )
    assert response.status_code == 200
    archive, names = read_zip(response.content)
    expected = [job["chunks"][2]["filename"], job["chunks"][0]["filename"]]
    assert names == [*expected, "manifest.csv"]
    _, rows = parse_manifest(archive)
    assert [row["index"] for row in rows] == ["3", "1"]
    assert zip_temp_files(settings) == []


def test_delete_removes_job_and_later_requests_404(tmp_path, mp3_bytes):
    settings = make_settings(tmp_path)
    with make_client(settings) as client:
        job = upload_and_wait(client, mp3_bytes)
        assert job["status"] == "ready", job
        job_id = job["id"]
        job_dir = settings.data_dir / "jobs" / job_id
        assert job_dir.is_dir()

        response = client.delete(f"/api/jobs/{job_id}")
        assert response.status_code == 204
        assert response.content == b""
        assert not job_dir.exists()

        later = client.get(f"/api/jobs/{job_id}")
        assert later.status_code == 404
        assert "detail" in later.json()
        assert client.get(f"/api/jobs/{job_id}/chunks/1").status_code == 404
        assert client.get(f"/api/jobs/{job_id}/download.zip").status_code == 404
        assert client.delete(f"/api/jobs/{job_id}").status_code == 404


def test_upload_defaults_to_ten_minutes_and_default_pattern(tmp_path, mp3_bytes):
    settings = make_settings(tmp_path)
    with make_client(settings) as client:
        response = client.post(
            "/api/jobs",
            data={"name": "Default Lecture"},
            files={"file": ("lecture.mp3", mp3_bytes, "audio/mpeg")},
        )
        assert response.status_code == 202, response.text
        job = wait_for_job(client, response.json()["id"])
        assert job["status"] == "ready", job
        assert job["chunk_minutes"] == 10.0
        assert job["pattern"] == "{name}_{index:03d}"
        assert [chunk["filename"] for chunk in job["chunks"]] == [
            "Default Lecture_001.mp3"
        ]


def test_upload_validation_errors_return_detail_and_create_no_jobs(
    tmp_path, mp3_bytes
):
    settings = make_settings(tmp_path, upload_rate_limit=100)
    with make_client(settings) as client:
        cases = [
            (upload_audio(client, mp3_bytes, name="   "), "name"),
            (upload_audio(client, mp3_bytes, name="Lecture", pattern="{name}"), "index"),
            (
                upload_audio(client, mp3_bytes, name="Lecture", pattern="{name}_{bogus}"),
                "unknown token",
            ),
            (
                upload_audio(client, mp3_bytes, name="Lecture", filename="notes.txt"),
                "unsupported",
            ),
            (
                upload_audio(client, mp3_bytes, name="Lecture", chunk_minutes="abc"),
                "chunk",
            ),
            (
                upload_audio(client, mp3_bytes, name="Lecture", chunk_minutes="0.5"),
                "chunk",
            ),
            (
                upload_audio(client, mp3_bytes, name="Lecture", chunk_minutes="121"),
                "chunk",
            ),
            (upload_audio(client, None, name="Lecture"), "file"),
            (
                upload_audio(client, mp3_bytes, name="x" * 201),
                "name",
            ),
        ]
        for response, fragment in cases:
            assert response.status_code == 400, response.text
            body = response.json()
            assert isinstance(body.get("detail"), str)
            assert fragment in body["detail"].lower(), body["detail"]

        jobs_dir = settings.data_dir / "jobs"
        assert list(jobs_dir.iterdir()) == []


def test_oversized_upload_returns_413_and_leaves_no_job(tmp_path):
    settings = make_settings(tmp_path, max_upload_mb=1)
    with make_client(settings) as client:
        oversized = b"\x00" * (settings.max_upload_bytes + 1024)
        response = upload_audio(
            client, oversized, filename="big.mp3", name="Big Lecture"
        )
        assert response.status_code == 413, response.text
        assert "detail" in response.json()
        assert "400" in response.json()["detail"] or "1 MB" in response.json()["detail"]
        jobs_dir = settings.data_dir / "jobs"
        assert list(jobs_dir.iterdir()) == []


def test_upload_rate_limit_returns_429_with_retry_after(tmp_path, mp3_bytes):
    settings = make_settings(tmp_path, upload_rate_limit=1)
    with make_client(settings) as client:
        first = upload_audio(client, mp3_bytes, name="First Lecture")
        assert first.status_code == 202, first.text
        job = wait_for_job(client, first.json()["id"])
        assert job["status"] == "ready", job

        second = upload_audio(client, mp3_bytes, name="Second Lecture")
        assert second.status_code == 429, second.text
        assert "detail" in second.json()
        retry_after = second.headers.get("retry-after")
        assert retry_after is not None
        assert int(retry_after) >= 1
        assert len(list((settings.data_dir / "jobs").iterdir())) == 1


def test_rate_limit_uses_forwarded_client_ip(tmp_path, mp3_bytes):
    settings = make_settings(tmp_path, upload_rate_limit=1)
    with make_client(settings) as client:
        first = upload_audio(client, mp3_bytes, name="First")
        assert first.status_code == 202, first.text
        blocked = upload_audio(client, mp3_bytes, name="Blocked")
        assert blocked.status_code == 429
        other_ip = client.post(
            "/api/jobs",
            data={"name": "Other IP", "chunk_minutes": "10"},
            files={"file": ("lecture.mp3", mp3_bytes, "audio/mpeg")},
            headers={"X-Forwarded-For": "203.0.113.9, 10.0.0.1"},
        )
        assert other_ip.status_code == 202, other_ip.text
        wait_for_job(client, first.json()["id"])
        wait_for_job(client, other_ip.json()["id"])


def test_cors_allows_configured_origin_only(tmp_path):
    settings = make_settings(tmp_path, allowed_origins=["https://app.vercel.app"])
    with make_client(settings) as client:
        preflight = client.options(
            "/api/jobs",
            headers={
                "Origin": "https://app.vercel.app",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        assert preflight.status_code == 200
        assert preflight.headers["access-control-allow-origin"] == "https://app.vercel.app"
        assert "POST" in preflight.headers["access-control-allow-methods"]
        assert "DELETE" in preflight.headers["access-control-allow-methods"]

        simple = client.get("/api/health", headers={"Origin": "https://app.vercel.app"})
        assert simple.status_code == 200
        assert simple.headers.get("access-control-allow-origin") == "https://app.vercel.app"

        unknown = client.get("/api/health", headers={"Origin": "https://evil.example"})
        assert unknown.status_code == 200
        assert "access-control-allow-origin" not in unknown.headers

        unknown_preflight = client.options(
            "/api/jobs",
            headers={
                "Origin": "https://evil.example",
                "Access-Control-Request-Method": "POST",
            },
        )
        assert unknown_preflight.status_code == 400
        assert "access-control-allow-origin" not in unknown_preflight.headers


def test_percent_and_slash_in_name_work_end_to_end(tmp_path, mp3_bytes):
    settings = make_settings(tmp_path)
    with make_client(settings) as client:
        job = upload_and_wait(
            client,
            mp3_bytes,
            name="100% / weird: name",
            chunk_minutes="1",
            pattern=DEFAULT_PATTERN,
        )
        assert job["status"] == "ready", job
        assert job["title"] == "100% / weird: name"
        assert len(job["chunks"]) == 3
        for chunk in job["chunks"]:
            filename = chunk["filename"]
            assert "%" in filename
            assert "/" not in filename
            assert ":" not in filename
            assert filename.endswith(f"_{chunk['index']:03d}.mp3")

        chunk_response = client.get(job["chunks"][0]["audio_url"])
        assert chunk_response.status_code == 200
        assert chunk_response.headers["content-type"].startswith("audio/")
        assert len(chunk_response.content) == job["chunks"][0]["size_bytes"]

        archive_response = client.get(f"/api/jobs/{job['id']}/download.zip")
        assert archive_response.status_code == 200
        archive, names = read_zip(archive_response.content)
        assert set(names) == {*(c["filename"] for c in job["chunks"]), "manifest.csv"}
        assert len(archive.read(job["chunks"][0]["filename"])) == job["chunks"][0]["size_bytes"]
        assert zip_temp_files(settings) == []


def test_upload_filename_cannot_escape_job_directory(tmp_path, mp3_bytes):
    settings = make_settings(tmp_path)
    with make_client(settings) as client:
        job = upload_and_wait(
            client, mp3_bytes, filename="../../evil.mp3", name="Path Test"
        )
        assert job["status"] == "ready", job
        assert job["source"]["filename"] == "evil.mp3"
        job_dir = (settings.data_dir / "jobs" / job["id"]).resolve()
        for path in job_dir.rglob("*"):
            assert job_dir in path.resolve().parents
        assert (job_dir / "chunks" / job["chunks"][0]["filename"]).is_file()
        assert not (job_dir / "source.mp3").exists()


def test_missing_chunk_files_return_404_without_broken_links(tmp_path, mp3_bytes):
    settings = make_settings(tmp_path)
    with make_client(settings) as client:
        job = upload_and_wait(client, mp3_bytes)
        assert job["status"] == "ready", job
        first = job["chunks"][0]
        path = settings.data_dir / "jobs" / job["id"] / "chunks" / first["filename"]
        path.unlink()

        inline = client.get(first["audio_url"])
        assert inline.status_code == 404
        assert "detail" in inline.json()

        archive = client.get(f"/api/jobs/{job['id']}/download.zip")
        assert archive.status_code == 404
        assert "detail" in archive.json()
        assert zip_temp_files(settings) == []

        others = client.get(
            f"/api/jobs/{job['id']}/download.zip", params={"indices": "2"}
        )
        assert others.status_code == 200
        _, names = read_zip(others.content)
        assert names == [job["chunks"][1]["filename"], "manifest.csv"]
        assert zip_temp_files(settings) == []
