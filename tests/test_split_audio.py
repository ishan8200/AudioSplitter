from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

import split_audio


def make_mp3(path: Path, seconds: float) -> None:
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg, "ffmpeg must be installed"
    subprocess.run(
        [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=44100:duration={seconds}",
            "-c:a", "libmp3lame", "-b:a", "128k", str(path),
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


@pytest.fixture(scope="session")
def sample_mp3(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("source") / "lecture.mp3"
    make_mp3(path, 7.0)
    return path


def test_cli_defaults():
    args = split_audio.parse_args(["talk.mp3"])
    assert (args.input, args.minutes, args.out_dir, args.overwrite) == (
        Path("talk.mp3"), 6.0, None, False
    )


@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf", "abc"])
def test_invalid_minutes_exit_with_usage_error(value):
    with pytest.raises(SystemExit) as excinfo:
        split_audio.parse_args(["talk.mp3", "--minutes", value])
    assert excinfo.value.code == 2


def test_missing_input_reports_error(tmp_path, capsys):
    assert split_audio.main([str(tmp_path / "missing.mp3")]) == 1
    assert "input file not found" in capsys.readouterr().err


def test_missing_ffmpeg_reports_error(tmp_path, monkeypatch, capsys):
    source = tmp_path / "lecture.mp3"
    source.write_bytes(b"placeholder")
    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert split_audio.main([str(source)]) == 1
    assert "ffmpeg was not found on PATH" in capsys.readouterr().err


def test_splits_into_named_chunks_with_default_out_dir(tmp_path, sample_mp3, capsys):
    source = tmp_path / "lecture notes [draft].mp3"
    shutil.copyfile(sample_mp3, source)
    original = source.read_bytes()

    assert split_audio.main([str(source), "--minutes", "0.05"]) == 0

    chunks = sorted((tmp_path / "chunks").glob("*.mp3"))
    assert [chunk.name for chunk in chunks] == [
        "lecture notes [draft]_001.mp3",
        "lecture notes [draft]_002.mp3",
        "lecture notes [draft]_003.mp3",
    ]
    durations = [probe_duration(chunk) for chunk in chunks]
    assert durations[0] == pytest.approx(3.0, abs=0.25)
    assert durations[1] == pytest.approx(3.0, abs=0.25)
    assert durations[2] == pytest.approx(1.0, abs=0.35)
    assert sum(durations) == pytest.approx(probe_duration(source), abs=0.4)
    assert source.read_bytes() == original
    assert "Created 3 chunk(s)" in capsys.readouterr().out


def test_existing_chunks_require_overwrite(tmp_path, sample_mp3, capsys):
    source = tmp_path / "lecture.mp3"
    shutil.copyfile(sample_mp3, source)
    args = [str(source), "--minutes", "0.05"]
    assert split_audio.main(args) == 0
    first = tmp_path / "chunks" / "lecture_001.mp3"
    sentinel = b"keep me"
    first.write_bytes(sentinel)
    capsys.readouterr()

    assert split_audio.main(args) == 1
    assert "already exist" in capsys.readouterr().err
    assert first.read_bytes() == sentinel

    assert split_audio.main([*args, "--overwrite"]) == 0
    assert first.read_bytes() != sentinel
    assert len(list((tmp_path / "chunks").glob("*.mp3"))) == 3


def test_overwrite_with_fewer_chunks_removes_stale_files(tmp_path, sample_mp3, capsys):
    source = tmp_path / "lecture.mp3"
    shutil.copyfile(sample_mp3, source)
    assert split_audio.main([str(source), "--minutes", "0.05"]) == 0
    assert len(list((tmp_path / "chunks").glob("*.mp3"))) == 3
    capsys.readouterr()

    assert split_audio.main([str(source), "--minutes", "6", "--overwrite"]) == 0

    chunks = sorted((tmp_path / "chunks").glob("*.mp3"))
    assert [chunk.name for chunk in chunks] == ["lecture_001.mp3"]
    assert probe_duration(chunks[0]) == pytest.approx(7.0, abs=0.3)
    assert "Created 1 chunk(s)" in capsys.readouterr().out


def test_short_input_produces_single_chunk(tmp_path):
    source = tmp_path / "short.mp3"
    make_mp3(source, 1.0)
    assert split_audio.main([str(source)]) == 0
    chunks = sorted((tmp_path / "chunks").glob("*.mp3"))
    assert [chunk.name for chunk in chunks] == ["short_001.mp3"]
    assert probe_duration(chunks[0]) == pytest.approx(1.0, abs=0.25)


def test_non_audio_input_returns_error_without_chunks(tmp_path, capsys):
    source = tmp_path / "broken.mp3"
    source.write_bytes(b"this is not audio")
    assert split_audio.main([str(source), "--minutes", "0.05"]) == 1
    assert "ffmpeg failed" in capsys.readouterr().err
    assert list((tmp_path / "chunks").glob("*.mp3")) == []


def test_out_dir_that_is_existing_file_is_rejected(tmp_path, sample_mp3, capsys):
    source = tmp_path / "lecture.mp3"
    shutil.copyfile(sample_mp3, source)
    blocker = tmp_path / "chunks"
    blocker.write_text("not a directory", encoding="utf-8")
    assert split_audio.main([str(source), "--minutes", "0.05"]) == 1
    assert "error:" in capsys.readouterr().err
    assert blocker.read_text(encoding="utf-8") == "not a directory"


def test_custom_out_dir(tmp_path, sample_mp3):
    source = tmp_path / "lecture.mp3"
    shutil.copyfile(sample_mp3, source)
    out_dir = tmp_path / "parts"
    assert split_audio.main(
        [str(source), "--minutes", "0.05", "--out-dir", str(out_dir)]
    ) == 0
    assert [chunk.name for chunk in sorted(out_dir.glob("*.mp3"))] == [
        "lecture_001.mp3",
        "lecture_002.mp3",
        "lecture_003.mp3",
    ]
    assert not (tmp_path / "chunks").exists()
