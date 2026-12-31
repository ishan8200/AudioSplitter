#!/usr/bin/env python3
"""Prompt for an audio file path and split it into 10-minute chunks."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

import split_audio

CHUNK_MINUTES = 10.0
OUTPUT_DIR_NAME = "chunks_10min"
_WINDOWS_DRIVE = re.compile(r"^([A-Za-z]):[\\/](.*)$")


def pasted_path(raw: str) -> Path:
    value = raw.strip()
    if not value:
        raise ValueError("no file path was entered")
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1].strip()
        if not value:
            raise ValueError("no file path was entered")

    parsed = urlparse(value)
    if parsed.scheme in {"http", "https"}:
        raise ValueError("only local file paths are supported, not web URLs")
    if parsed.scheme == "file":
        value = unquote(parsed.path)
        if parsed.netloc and parsed.netloc != "localhost":
            value = f"//{parsed.netloc}{value}"
        match = re.match(r"^/([A-Za-z]):[\\/](.*)$", value)
        if match:
            value = f"{match.group(1)}:/{match.group(2)}"

    match = _WINDOWS_DRIVE.match(value)
    if match:
        rest = match.group(2).replace("\\", "/")
        return Path(f"/mnt/{match.group(1).lower()}/{rest}")
    return Path(value).expanduser()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Paste an audio file path and split it into 10-minute chunks."
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="replace existing chunks in chunks_10min/",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        raw = input("Paste the audio file path: ")
    except (EOFError, KeyboardInterrupt):
        print("\nCancelled.", file=sys.stderr)
        return 1

    try:
        source = pasted_path(raw)
        out_dir = source.parent / OUTPUT_DIR_NAME
        chunks = split_audio.split_audio(
            source, CHUNK_MINUTES, out_dir=out_dir, overwrite=args.overwrite
        )
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    for chunk in chunks:
        print(chunk)
    print(f"Created {len(chunks)} chunk(s) in {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
