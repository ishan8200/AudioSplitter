from __future__ import annotations

import logging
import math
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from app.naming import render_filename

logger = logging.getLogger(__name__)

_SEGMENT_INDEX = re.compile(r"^segment_(\d+)")
_PROBE_ERROR = (
    "Could not read this audio file. It may be corrupt or not a supported recording."
)
_SPLIT_ERROR = (
    "Could not split this file. It may be corrupt or not a supported audio recording."
)


class ProbeError(RuntimeError):
    """Raised when ffprobe cannot read an audio file."""


class SplitError(RuntimeError):
    """Raised when ffmpeg cannot split an audio file."""


def source_path(job_dir: Path, source_filename: str) -> Path:
    """Fixed, safe on-disk location for a job's uploaded source file."""
    suffix = Path(source_filename).suffix.lower()
    return Path(job_dir) / f"source{suffix}"


def _format_seconds(value: float) -> str:
    text = f"{value:.6f}".rstrip("0").rstrip(".")
    return text or "0"


def probe_duration(path: Path) -> float:
    command = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(path),
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=60)
    except FileNotFoundError as exc:
        raise ProbeError("Audio tools are not available on the server.") from exc
    except subprocess.TimeoutExpired as exc:
        raise ProbeError("Timed out while reading this audio file.") from exc
    if result.returncode != 0:
        logger.warning("ffprobe failed for %s: %s", path.name, (result.stderr or "").strip()[:500])
        raise ProbeError(_PROBE_ERROR)
    lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    try:
        duration = float(lines[-1]) if lines else float("nan")
    except ValueError as exc:
        raise ProbeError("Could not read this audio file's duration.") from exc
    if not math.isfinite(duration) or duration <= 0:
        raise ProbeError("Could not read this audio file's duration.")
    return duration


def _segment_order(path: Path) -> int:
    match = _SEGMENT_INDEX.match(path.name)
    return int(match.group(1)) if match else 0


def _run_ffmpeg(command: list[str], source: Path) -> None:
    try:
        result = subprocess.run(command, capture_output=True, text=True)
    except FileNotFoundError as exc:
        raise SplitError("Audio tools are not available on the server.") from exc
    if result.returncode != 0:
        logger.warning(
            "ffmpeg split failed for %s: %s",
            source.name,
            (result.stderr or "").strip()[:500],
        )
        raise SplitError(_SPLIT_ERROR)


def _split_flac(
    source: Path,
    staging: Path,
    chunk_seconds: float,
    extension: str,
) -> None:
    """Re-encode FLAC in sample-accurate slices with correct STREAMINFO headers.

    The segment muxer cannot seek back to finalise FLAC headers (chunks report
    no duration, and the final one may copy the source's total-sample count), so
    each chunk is encoded with its own explicit time range instead.
    """
    duration = probe_duration(source)
    chunk_count = max(1, math.ceil((duration - 1e-3) / chunk_seconds))
    for index in range(chunk_count):
        start = index * chunk_seconds
        if start >= duration:
            break
        length = min(chunk_seconds, duration - start)
        segment = staging / f"segment_{index + 1:03d}{extension}"
        _run_ffmpeg(
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-nostdin",
                "-y",
                "-ss",
                _format_seconds(start),
                "-i",
                str(source),
                "-t",
                _format_seconds(length),
                "-map",
                "0:a:0",
                "-c:a",
                "flac",
                "-frame_size",
                "4096",
                str(segment),
            ],
            source,
        )


def _split_stream_copy(
    source: Path,
    staging: Path,
    chunk_seconds: float,
    extension: str,
) -> None:
    template = str(staging / f"segment_%03d{extension}")
    _run_ffmpeg(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-nostdin",
            "-y",
            "-i",
            str(source),
            "-map",
            "0:a:0",
            "-c:a",
            "copy",
            "-f",
            "segment",
            "-segment_time",
            _format_seconds(chunk_seconds),
            "-segment_start_number",
            "1",
            "-reset_timestamps",
            "1",
            template,
        ],
        source,
    )


def split_file(
    source: Path,
    output_dir: Path,
    chunk_seconds: float,
    pattern: str,
    name: str,
) -> list[Path]:
    """Split ``source`` into ``chunk_seconds`` pieces inside ``output_dir``.

    Segments are written to a staging directory using a placeholder template
    (so user names can never affect ffmpeg's patterns) and then renamed to
    their rendered filenames. Returns the chunk paths in index order.
    """
    if not math.isfinite(chunk_seconds) or chunk_seconds <= 0:
        raise ValueError("Chunk length must be positive.")

    source = Path(source)
    output_dir = Path(output_dir)
    extension = source.suffix.lower()
    if not extension:
        raise ValueError("Source file needs an extension.")

    minutes = chunk_seconds / 60.0
    # Validate the pattern (and name/extension rendering) before touching disk.
    render_filename(pattern, name, 1, minutes, extension)

    output_dir.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".staging-", dir=output_dir))
    renamed: list[Path] = []
    try:
        if extension == ".flac":
            _split_flac(source, staging, chunk_seconds, extension)
        else:
            _split_stream_copy(source, staging, chunk_seconds, extension)

        segments = sorted(staging.glob("segment_*"), key=_segment_order)
        segments = [path for path in segments if path.is_file()]
        if not segments:
            raise SplitError("No audio chunks were produced from this file.")

        for index, segment in enumerate(segments, start=1):
            filename = render_filename(pattern, name, index, minutes, extension)
            destination = output_dir / filename
            if destination.parent != output_dir or filename in {"", ".", ".."}:
                raise SplitError("Could not create a safe chunk filename.")
            os.replace(segment, destination)
            renamed.append(destination)
        return renamed
    except Exception:
        for path in renamed:
            path.unlink(missing_ok=True)
        raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)
