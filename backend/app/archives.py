from __future__ import annotations

import csv
import io
import zipfile
from pathlib import Path

from app.models import ChunkInfo, Job

MANIFEST_FIELDS = [
    "index",
    "filename",
    "start_seconds",
    "end_seconds",
    "duration_seconds",
    "size_bytes",
]


def select_chunks(job: Job, indices: list[int] | None = None) -> list[ChunkInfo]:
    """Pick chunks by 1-based index (in requested order), or all when None."""
    if indices is None:
        selected = list(job.chunks)
        if not selected:
            raise ValueError("This job has no chunks to download.")
        return selected
    by_index = {chunk.index: chunk for chunk in job.chunks}
    unique = list(dict.fromkeys(indices))
    if not unique:
        raise ValueError("Select at least one chunk to download.")
    invalid = [index for index in unique if index not in by_index]
    if invalid:
        raise ValueError(f"Invalid chunk index {invalid[0]}.")
    return [by_index[index] for index in unique]


def build_zip(
    job: Job,
    chunks_dir: Path,
    destination: Path,
    indices: list[int] | None = None,
) -> list[Path]:
    """Write selected chunk files and manifest.csv into a fresh ZIP archive.

    Returns the chunk file paths that were included. Raises ValueError for an
    invalid selection and FileNotFoundError when a chunk file is missing.
    """
    selected = select_chunks(job, indices)
    chunks_dir = Path(chunks_dir)
    destination = Path(destination)

    paths: list[Path] = []
    for chunk in selected:
        path = chunks_dir / chunk.filename
        if not path.is_file():
            raise FileNotFoundError(chunk.filename)
        paths.append(path)

    manifest = io.StringIO()
    writer = csv.DictWriter(manifest, fieldnames=MANIFEST_FIELDS, lineterminator="\n")
    writer.writeheader()
    for chunk in selected:
        writer.writerow(
            {
                "index": chunk.index,
                "filename": chunk.filename,
                "start_seconds": chunk.start_seconds,
                "end_seconds": chunk.end_seconds,
                "duration_seconds": chunk.duration_seconds,
                "size_bytes": chunk.size_bytes,
            }
        )

    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(
            destination, "w", compression=zipfile.ZIP_DEFLATED
        ) as archive:
            for chunk, path in zip(selected, paths):
                archive.write(path, arcname=chunk.filename)
            archive.writestr("manifest.csv", manifest.getvalue().encode("utf-8"))
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    return paths
