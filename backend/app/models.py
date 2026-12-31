from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

JobStatus = Literal["queued", "processing", "ready", "failed"]


class SourceInfo(BaseModel):
    filename: str
    size_bytes: int
    duration_seconds: float | None = None


class ChunkInfo(BaseModel):
    index: int
    filename: str
    start_seconds: float
    end_seconds: float
    duration_seconds: float
    size_bytes: int
    audio_url: str
    download_url: str


class Job(BaseModel):
    id: str
    title: str
    status: JobStatus = "queued"
    error: str | None = None
    chunk_minutes: float
    pattern: str
    created_at: str
    last_accessed_at: str
    source: SourceInfo | None = None
    chunks: list[ChunkInfo] = Field(default_factory=list)
    zip_url: str = ""
