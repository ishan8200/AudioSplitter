export interface ChunkEstimate {
  count: number;
  fullChunks: number;
  remainderSeconds: number;
}

function wholeSeconds(seconds: number): number {
  if (!Number.isFinite(seconds)) {
    return 0;
  }
  return Math.max(0, Math.round(seconds));
}

export function formatClock(seconds: number): string {
  const total = wholeSeconds(seconds);
  const minutes = Math.floor(total / 60);
  const secs = total % 60;
  return `${minutes}:${String(secs).padStart(2, '0')}`;
}

export function formatDuration(seconds: number): string {
  const total = wholeSeconds(seconds);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  if (hours > 0) {
    return `${hours}:${String(minutes).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
  }
  return `${minutes}:${String(secs).padStart(2, '0')}`;
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) {
    return '0 B';
  }
  const units = ['B', 'KB', 'MB', 'GB'];
  const exponent = Math.min(
    units.length - 1,
    Math.floor(Math.log(bytes) / Math.log(1024)),
  );
  const value = bytes / 1024 ** exponent;
  const rounded =
    exponent === 0 ? Math.round(value) : Math.round(value * 10) / 10;
  return `${rounded} ${units[exponent]}`;
}

export function estimateChunks(
  durationSeconds: number | null,
  chunkMinutes: number,
): ChunkEstimate | null {
  if (
    durationSeconds === null ||
    !Number.isFinite(durationSeconds) ||
    durationSeconds <= 0
  ) {
    return null;
  }
  if (!Number.isFinite(chunkMinutes) || chunkMinutes <= 0) {
    return null;
  }
  const chunkSeconds = chunkMinutes * 60;
  const fullChunks = Math.floor(durationSeconds / chunkSeconds);
  const remainderSeconds = durationSeconds - fullChunks * chunkSeconds;
  const count = Math.max(1, Math.ceil(durationSeconds / chunkSeconds));
  return { count, fullChunks, remainderSeconds };
}
