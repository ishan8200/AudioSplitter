# Audio Chunker Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Split `audio_20261229_0420.mp3` into six-minute MP3 chunks for note-taking, using a reusable Python script.

**Architecture:** `split_audio.py` validates CLI input, then runs `ffmpeg`'s segment muxer with stream copy (`-c copy`) and `-reset_timestamps 1`, writing `<stem>_001.<ext>` files into `chunks/`. A local static ffmpeg build supplies `ffmpeg` and `ffprobe` because passwordless sudo is unavailable.

**Tech Stack:** Python 3.12, pytest 9.2, static ffmpeg/ffprobe, Python standard library only in the script.

**Spec:** `docs/superpowers/specs/2026-12-31-audio-chunker-design.md`

## Global Constraints

- Script uses only the Python standard library plus the `ffmpeg` executable; do not add runtime Python dependencies.
- Default chunk length is 6 minutes (360 seconds); output names are `<stem>_001.<ext>`, `<stem>_002.<ext>`, ... in `chunks/` beside the input.
- Never modify or delete the source audio file.
- Refuse to overwrite existing chunks unless `--overwrite` is passed.
- `ffmpeg` must be installed under `$HOME/.local/opt/ffmpeg` and symlinked into `$HOME/.local/bin` (already on `PATH`); do not use `sudo`.
- This workspace is not a git repository, so there are no commit steps.

## Review Focus

- Rerunning over existing chunks must refuse and leave them untouched unless `--overwrite` is given — covered by `test_existing_chunks_require_overwrite`.
- Input names containing spaces or brackets must produce correctly named chunks — covered by `test_splits_into_named_chunks_with_default_out_dir`.
- Non-audio input must exit 1 with an error and leave no chunk files — covered by `test_non_audio_input_returns_error_without_chunks`.
- An output directory path occupied by a regular file must exit 1 with an error — covered by `test_out_dir_that_is_existing_file_is_rejected`.
- Input shorter than one chunk must still produce one `_001` file — covered by `test_short_input_produces_single_chunk`.

---

### Task 1: Install local ffmpeg and ffprobe

**Files:**
- Create: `$HOME/.local/opt/ffmpeg/` (extracted binaries)
- Create symlinks: `$HOME/.local/bin/ffmpeg`, `$HOME/.local/bin/ffprobe`

**Interfaces:**
- Consumes: network access to `johnvansickle.com`; `$HOME/.local/bin` already on `PATH`.
- Produces: `ffmpeg` and `ffprobe` executables on `PATH` for Task 2 and Task 3.

- [ ] **Step 1: Download and extract the static build**

```bash
mkdir -p "$HOME/.local/opt/ffmpeg" /tmp/opencode
curl -fL --retry 3 -o /tmp/opencode/ffmpeg-release-amd64-static.tar.xz \
  https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-amd64-static.tar.xz
tar -xJf /tmp/opencode/ffmpeg-release-amd64-static.tar.xz --strip-components=1 -C "$HOME/.local/opt/ffmpeg"
ln -sf "$HOME/.local/opt/ffmpeg/ffmpeg" "$HOME/.local/bin/ffmpeg"
ln -sf "$HOME/.local/opt/ffmpeg/ffprobe" "$HOME/.local/bin/ffprobe"
```

- [ ] **Step 2: Verify the tools and MP3 encoder support**

Run: `ffmpeg -version | head -n 1 && ffprobe -version | head -n 1 && ffmpeg -hide_banner -encoders 2>/dev/null | grep -w libmp3lame`

Expected: a line starting `ffmpeg version`, a line starting `ffprobe version`, and an encoder line containing `libmp3lame`.

---

### Task 2: Implement `split_audio.py` with tests

**Files:**
- Create: `split_audio.py`
- Create: `tests/test_split_audio.py`

**Interfaces:**
- Consumes: `ffmpeg` and `ffprobe` from Task 1.
- Produces:
  - `positive_minutes(value: str) -> float`
  - `parse_args(argv: list[str] | None = None) -> argparse.Namespace` with attributes `input: Path`, `minutes: float`, `out_dir: Path | None`, `overwrite: bool`
  - `existing_chunks(out_dir: Path, stem: str, suffix: str) -> list[Path]`
  - `split_audio(input_path: Path, minutes: float, out_dir: Path | None = None, overwrite: bool = False) -> list[Path]`
  - `main(argv: list[str] | None = None) -> int`
  - CLI: `python3 split_audio.py INPUT [--minutes N] [--out-dir DIR] [--overwrite]`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_split_audio.py`:

```python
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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python3 -m pytest tests/test_split_audio.py -q`

Expected: collection fails with `ModuleNotFoundError: No module named 'split_audio'`.

- [ ] **Step 3: Implement `split_audio.py`**

Create `split_audio.py` with `#!/usr/bin/env python3`, a module docstring, and these definitions:

- Constants: `DEFAULT_MINUTES = 6.0`, `OUTPUT_DIR_NAME = "chunks"`.
- `positive_minutes(value: str) -> float`: parse with `float()`; raise `argparse.ArgumentTypeError("chunk length must be a positive number of minutes")` if parsing fails or the value is non-finite or `<= 0`.
- `parse_args(argv: list[str] | None = None) -> argparse.Namespace`: parser options: positional `input` (`type=Path`), `--minutes` (`type=positive_minutes`, `default=DEFAULT_MINUTES`, `metavar="N"`), `--out-dir` (`type=Path`, `default=None`, `metavar="DIR"`), `--overwrite` (`action="store_true"`).
- `existing_chunks(out_dir: Path, stem: str, suffix: str) -> list[Path]`: if `out_dir` is not a directory return `[]`; otherwise return sorted files whose names fully match `re.escape(stem) + r"_\d{3,}" + re.escape(suffix)`.
- `split_audio(input_path: Path, minutes: float, out_dir: Path | None = None, overwrite: bool = False) -> list[Path]`:
  1. Convert `input_path` to `Path`; raise `FileNotFoundError(f"input file not found: {input_path}")` if it is not a file.
  2. Raise `ValueError("minutes must be a positive number")` if `minutes` is non-finite or `<= 0`.
  3. Resolve `shutil.which("ffmpeg")`; if missing raise `RuntimeError("ffmpeg was not found on PATH; install ffmpeg and try again")`.
  4. Set `out_dir` to the argument or `input_path.parent / OUTPUT_DIR_NAME`; call `out_dir.mkdir(parents=True, exist_ok=True)`.
  5. Find existing chunks with `existing_chunks(out_dir, input_path.stem, input_path.suffix)`; if any exist and `overwrite` is false, raise `FileExistsError` naming the directory, the existing filenames, and `--overwrite`.
  6. Build the output pattern as `str(out_dir / f"{input_path.stem}_%03d{input_path.suffix}")`.
  7. Run with `subprocess.run(command, capture_output=True, text=True)` using this exact argument list, in order:
     `ffmpeg`, `-hide_banner`, `-loglevel`, `error`, `-nostdin`, `-y` if overwrite else `-n`, `-i`, input path, `-map`, `0:a:0`, `-f`, `segment`, `-segment_time`, `f"{minutes * 60:g}"`, `-segment_start_number`, `1`, `-reset_timestamps`, `1`, `-c`, `copy`, output pattern.
  8. On non-zero exit raise `RuntimeError(f"ffmpeg failed (exit {result.returncode}): {result.stderr.strip()}")`.
  9. Re-scan with `existing_chunks`; if empty raise `RuntimeError(f"ffmpeg finished but no chunks were created in {out_dir}")`; return the sorted list.
- `main(argv: list[str] | None = None) -> int`: parse args, call `split_audio(args.input, args.minutes, args.out_dir, args.overwrite)`, catch `(OSError, ValueError, RuntimeError)` and print `error: {exc}` to stderr returning `1`. On success print each chunk path on its own line, then `Created {len(chunks)} chunk(s) in {chunks[0].parent}`, and return `0`.
- Entry point: `if __name__ == "__main__": raise SystemExit(main())`.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python3 -m pytest tests/test_split_audio.py -q`

Expected: all 14 tests pass (tolerances may be adjusted only if real ffmpeg segment durations fall outside them while chunk count and order are correct).

---

### Task 3: Split the real audio file and verify

**Files:**
- Create: `chunks/audio_20261229_0420_001.mp3` through `chunks/audio_20261229_0420_015.mp3`

**Interfaces:**
- Consumes: `split_audio.py` from Task 2, ffmpeg/ffprobe from Task 1, `audio_20261229_0420.mp3`.
- Produces: verified six-minute chunks under `chunks/`.

- [ ] **Step 1: Record the source checksum and duration**

Run: `sha256sum audio_20261229_0420.mp3 && ffprobe -v error -show_entries format=duration -of default=nw=1:nk=1 audio_20261229_0420.mp3`

Expected: a SHA-256 hex digest, then a duration around `5080` seconds (about 84.7 minutes). Keep both values for comparison.

- [ ] **Step 2: Run the script on the real file**

Run: `python3 split_audio.py audio_20261229_0420.mp3`

Expected: 15 paths printed, from `chunks/audio_20261229_0420_001.mp3` to `chunks/audio_20261229_0420_015.mp3`, ending with `Created 15 chunk(s) in chunks`.

- [ ] **Step 3: Verify count, durations, and total against the source**

Run:

```bash
python3 - <<'PY'
import math
import subprocess
from pathlib import Path

source = Path("audio_20261229_0420.mp3")
chunks = sorted(Path("chunks").glob("audio_20261229_0420_*.mp3"))

def duration(path):
    output = subprocess.check_output(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=nw=1:nk=1", str(path),
        ],
        text=True,
    )
    return float(output.strip())

source_duration = duration(source)
expected_count = math.ceil(source_duration / 360)
assert len(chunks) == expected_count, (len(chunks), expected_count)

durations = [duration(chunk) for chunk in chunks]
total = sum(durations)
for index, chunk_duration in enumerate(durations):
    expected = min(360.0, source_duration - index * 360.0)
    assert abs(chunk_duration - expected) < 0.25, (
        chunks[index].name, chunk_duration, expected
    )
assert abs(total - source_duration) < 0.5, (total, source_duration)
print(f"Verified {len(chunks)} chunks, total {total:.2f}s vs source {source_duration:.2f}s")
print(f"First chunk {durations[0]:.3f}s, last chunk {durations[-1]:.3f}s")
PY
```

Expected: `Verified 15 chunks, total ... vs source ...`, with the first chunk near `360.000s` and the last chunk holding the remaining ~40 seconds.

- [ ] **Step 4: Confirm the source is unchanged**

Run: `sha256sum audio_20261229_0420.mp3`

Expected: the same SHA-256 digest recorded in Step 1.
