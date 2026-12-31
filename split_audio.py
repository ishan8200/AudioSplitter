#!/usr/bin/env python3
"""Split an audio file into fixed-length chunks using ffmpeg stream copy."""

from __future__ import annotations

import argparse
import math
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

DEFAULT_MINUTES = 6.0
OUTPUT_DIR_NAME = "chunks"


def positive_minutes(value: str) -> float:
    try:
        minutes = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "chunk length must be a positive number of minutes"
        ) from exc
    if not math.isfinite(minutes) or minutes <= 0:
        raise argparse.ArgumentTypeError(
            "chunk length must be a positive number of minutes"
        )
    return minutes


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Split an audio file into fixed-length chunks without re-encoding."
    )
    parser.add_argument("input", type=Path, help="audio file to split")
    parser.add_argument(
        "--minutes",
        type=positive_minutes,
        default=DEFAULT_MINUTES,
        metavar="N",
        help=f"chunk length in minutes (default: {DEFAULT_MINUTES:g})",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        metavar="DIR",
        help=f"output directory (default: {OUTPUT_DIR_NAME}/ beside the input file)",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="replace existing chunk files",
    )
    return parser.parse_args(argv)


def existing_chunks(out_dir: Path, stem: str, suffix: str) -> list[Path]:
    if not out_dir.is_dir():
        return []
    pattern = re.compile(re.escape(stem) + r"_\d{3,}" + re.escape(suffix) + r"\Z")
    return sorted(
        path for path in out_dir.iterdir() if path.is_file() and pattern.match(path.name)
    )


def split_audio(
    input_path: Path,
    minutes: float,
    out_dir: Path | None = None,
    overwrite: bool = False,
) -> list[Path]:
    input_path = Path(input_path)
    if not input_path.is_file():
        raise FileNotFoundError(f"input file not found: {input_path}")
    if not math.isfinite(minutes) or minutes <= 0:
        raise ValueError("minutes must be a positive number")

    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise RuntimeError("ffmpeg was not found on PATH; install ffmpeg and try again")

    out_dir = Path(out_dir) if out_dir is not None else input_path.parent / OUTPUT_DIR_NAME
    out_dir.mkdir(parents=True, exist_ok=True)

    stem, suffix = input_path.stem, input_path.suffix
    existing = existing_chunks(out_dir, stem, suffix)
    if existing and not overwrite:
        names = ", ".join(path.name for path in existing)
        raise FileExistsError(
            f"chunk files already exist in {out_dir}: {names}; "
            "pass --overwrite to replace them"
        )
    with tempfile.TemporaryDirectory(prefix=".split_audio-", dir=out_dir) as temp_dir:
        staging = Path(temp_dir)
        output_pattern = str(staging / f"{stem}_%03d{suffix}")
        command = [
            ffmpeg,
            "-hide_banner",
            "-loglevel", "error",
            "-nostdin",
            "-y" if overwrite else "-n",
            "-i", str(input_path),
            "-map", "0:a:0",
            "-f", "segment",
            "-segment_time", f"{minutes * 60:g}",
            "-segment_start_number", "1",
            "-reset_timestamps", "1",
            "-c", "copy",
            output_pattern,
        ]
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(
                f"ffmpeg failed (exit {result.returncode}): {result.stderr.strip()}"
            )

        new_chunks = existing_chunks(staging, stem, suffix)
        if not new_chunks:
            raise RuntimeError(f"ffmpeg finished but no chunks were created in {out_dir}")
        new_names = {chunk.name for chunk in new_chunks}
        for chunk in new_chunks:
            chunk.replace(out_dir / chunk.name)
        for path in existing:
            if path.name not in new_names:
                path.unlink()

    return existing_chunks(out_dir, stem, suffix)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        chunks = split_audio(args.input, args.minutes, args.out_dir, args.overwrite)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for chunk in chunks:
        print(chunk)
    print(f"Created {len(chunks)} chunk(s) in {chunks[0].parent}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
