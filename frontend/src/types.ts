export type JobStatus = 'queued' | 'processing' | 'ready' | 'failed';

export type SessionStatus = JobStatus | 'expired';

export interface SourceInfo {
  filename: string;
  size_bytes: number;
  duration_seconds: number | null;
}

export interface ChunkInfo {
  index: number;
  filename: string;
  start_seconds: number;
  end_seconds: number;
  duration_seconds: number;
  size_bytes: number;
  audio_url: string;
  download_url: string;
}

export interface Job {
  id: string;
  title: string;
  status: JobStatus;
  error: string | null;
  chunk_minutes: number;
  pattern: string;
  created_at: string;
  last_accessed_at: string;
  source: SourceInfo | null;
  chunks: ChunkInfo[];
  zip_url: string;
}

export interface Health {
  status: string;
  max_upload_mb: number;
  supported_extensions: string[];
}

export interface SessionJob {
  id: string;
  title: string;
  createdAt: string;
  status: SessionStatus;
  chunkMinutes: number;
  pattern: string;
  source: SourceInfo | null;
  chunks: ChunkInfo[];
  zipUrl: string;
  error: string | null;
}
