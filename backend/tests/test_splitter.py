from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from app.splitter import ProbeError, SplitError, probe_duration, source_path, split_file


def _ffmpeg(*args: str) -> None:
    result = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise AssertionError(f"ffmpeg failed: {result.stderr}")


def make_mp3(path: Path, seconds: float = 7, bitrate: str = "64k") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    _ffmpeg(
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency=440:duration={seconds}",
        "-ar",
        "44100",
        "-ac",
        "1",
        "-b:a",
        bitrate,
        str(path),
    )
    return path


def make_flac(path: Path, seconds: float = 7) -> Path:
    mp3 = path.with_suffix(".tmp.mp3")
    make_mp3(mp3, seconds=seconds)
    _ffmpeg("-i", str(mp3), "-c:a", "flac", str(path))
    mp3.unlink()
    return path


def test_split_mp3_into_named_three_second_chunks(tmp_path):
    source = make_mp3(tmp_path / "source.mp3")
    output_dir = tmp_path / "chunks"

    chunks = split_file(source, output_dir, 3.0, "{name}_{index:03d}", "My Lecture")

    assert [path.name for path in chunks] == [
        "My Lecture_001.mp3",
        "My Lecture_002.mp3",
        "My Lecture_003.mp3",
    ]
    assert all(path.parent == output_dir and path.is_file() for path in chunks)
    assert not list(output_dir.glob(".staging-*"))
    total = sum(probe_duration(path) for path in chunks)
    assert total == pytest.approx(probe_duration(source), abs=0.5)


def test_percent_and_slash_in_name_stay_inside_output_dir(tmp_path):
    source = make_mp3(tmp_path / "source.mp3")
    output_dir = tmp_path / "chunks"

    chunks = split_file(
        source, output_dir, 3.0, "{name}_{index:03d}", "100% / weird: name"
    )

    assert len(chunks) == 3
    for path in chunks:
        assert path.parent == output_dir
        assert path.is_file()
        assert "/" not in path.name
        assert "\\" not in path.name
        assert ":" not in path.name
    assert any("%" in path.name for path in chunks)
    assert sum(probe_duration(path) for path in chunks) == pytest.approx(7.0, abs=0.5)


def test_split_flac_reencodes_so_each_chunk_has_real_duration(tmp_path):
    source = make_flac(tmp_path / "source.flac")
    output_dir = tmp_path / "chunks"

    chunks = split_file(source, output_dir, 3.0, "{name}_{index:03d}", "Lecture")

    assert [path.name for path in chunks] == [
        "Lecture_001.flac",
        "Lecture_002.flac",
        "Lecture_003.flac",
    ]
    durations = [probe_duration(path) for path in chunks]
    assert len(durations) == 3
    assert durations[0] == pytest.approx(3.0, abs=0.25)
    assert durations[1] == pytest.approx(3.0, abs=0.25)
    assert durations[2] == pytest.approx(1.0, abs=0.25)
    assert sum(durations) == pytest.approx(probe_duration(source), abs=0.5)


def test_split_rejects_invalid_pattern_without_running_ffmpeg(tmp_path):
    source = make_mp3(tmp_path / "source.mp3")
    output_dir = tmp_path / "chunks"

    with pytest.raises(ValueError, match="must include"):
        split_file(source, output_dir, 3.0, "{name}", "Lecture")

    assert not output_dir.exists() or not list(output_dir.iterdir())


def test_invalid_audio_raises_probe_error(tmp_path):
    bad = tmp_path / "bad.mp3"
    bad.write_bytes(b"this is not audio")

    with pytest.raises(ProbeError):
        probe_duration(bad)


def test_split_file_cleans_up_when_ffmpeg_fails(tmp_path):
    bad = tmp_path / "bad.mp3"
    bad.write_bytes(b"this is not audio")
    output_dir = tmp_path / "chunks"

    with pytest.raises(SplitError):
        split_file(bad, output_dir, 3.0, "{name}_{index:03d}", "Bad")

    assert not list(output_dir.glob("*.mp3"))
    assert not list(output_dir.glob(".staging-*"))


def test_source_path_uses_lowercase_extension(tmp_path):
    assert source_path(tmp_path, "My Lecture.MP3") == tmp_path / "source.mp3"
    assert source_path(tmp_path, "record.FLAC") == tmp_path / "source.flac"
