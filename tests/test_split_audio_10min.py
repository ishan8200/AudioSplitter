from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

import split_audio_10min


def make_mp3(path: Path, seconds: float) -> None:
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg, "ffmpeg must be installed"
    subprocess.run(
        [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=44100:duration={seconds}",
            "-c:a", "libmp3lame", "-b:a", "64k", str(path),
        ],
        check=True,
    )


def probe_duration(path: Path) -> float:
    ffprobe = shutil.which("ffprobe")
    assert ffprobe, "ffprobe must be installed"
    output = subprocess.check_output(
        [
            ffprobe, "-v", "error", "-show_entries", "format=duration",
            "-of", "default=nw=1:nk=1", str(path),
        ],
        text=True,
    )
    return float(output.strip())


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("/tmp/audio.mp3", Path("/tmp/audio.mp3")),
        ('  "/tmp/My Audio.mp3"  ', Path("/tmp/My Audio.mp3")),
        (r"C:\Users\Me\My Audio.mp3", Path("/mnt/c/Users/Me/My Audio.mp3")),
        ('"C:\\Users\\Me\\My Audio.mp3"', Path("/mnt/c/Users/Me/My Audio.mp3")),
        ("file:///C:/Users/Me/My%20Audio.mp3", Path("/mnt/c/Users/Me/My Audio.mp3")),
        ("file:///tmp/My%20Audio.mp3", Path("/tmp/My Audio.mp3")),
    ],
)
def test_pasted_path_accepts_posix_windows_and_file_urls(raw, expected):
    assert split_audio_10min.pasted_path(raw) == expected


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ("   ", "no file path"),
        ("https://example.com/audio.mp3", "local file paths"),
    ],
)
def test_pasted_path_rejects_empty_or_web_address(raw, message):
    with pytest.raises(ValueError, match=message):
        split_audio_10min.pasted_path(raw)


def test_prompt_creates_10_minute_chunks(tmp_path, monkeypatch, capsys):
    source_dir = tmp_path / "My Recordings"
    source_dir.mkdir()
    source = source_dir / "lecture.mp3"
    make_mp3(source, 601.0)
    monkeypatch.setattr("builtins.input", lambda prompt: f'"{source}"')

    assert split_audio_10min.main([]) == 0

    chunks = sorted((source_dir / "chunks_10min").glob("*.mp3"))
    assert [chunk.name for chunk in chunks] == ["lecture_001.mp3", "lecture_002.mp3"]
    assert probe_duration(chunks[0]) == pytest.approx(600.0, abs=0.25)
    assert probe_duration(chunks[1]) == pytest.approx(1.0, abs=0.3)
    assert "Created 2 chunk(s)" in capsys.readouterr().out

    assert split_audio_10min.main(["--overwrite"]) == 0
    assert "Created 2 chunk(s)" in capsys.readouterr().out


def test_empty_prompt_reports_error(monkeypatch, capsys):
    monkeypatch.setattr("builtins.input", lambda prompt: "  ")
    assert split_audio_10min.main([]) == 1
    assert "no file path" in capsys.readouterr().err


def test_web_address_is_rejected(monkeypatch, capsys):
    monkeypatch.setattr("builtins.input", lambda prompt: "https://example.com/audio.mp3")
    assert split_audio_10min.main([]) == 1
    assert "local file paths" in capsys.readouterr().err
