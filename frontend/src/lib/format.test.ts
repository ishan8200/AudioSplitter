import { describe, expect, it } from 'vitest';

import { estimateChunks, formatBytes, formatClock, formatDuration } from './format';

describe('formatClock', () => {
  it('formats minutes and seconds', () => {
    expect(formatClock(605)).toBe('10:05');
    expect(formatClock(0)).toBe('0:00');
    expect(formatClock(59)).toBe('0:59');
  });

  it('rounds fractional seconds to the nearest second', () => {
    expect(formatClock(59.6)).toBe('1:00');
    expect(formatClock(60.024)).toBe('1:00');
  });
});

describe('formatDuration', () => {
  it('formats long durations with hours', () => {
    expect(formatDuration(5080.58)).toBe('1:24:41');
    expect(formatDuration(3661)).toBe('1:01:01');
  });

  it('omits hours for shorter durations', () => {
    expect(formatDuration(65)).toBe('1:05');
    expect(formatDuration(0)).toBe('0:00');
  });
});

describe('formatBytes', () => {
  it('formats binary units compactly', () => {
    expect(formatBytes(203 * 1024 * 1024)).toBe('203 MB');
    expect(formatBytes(1024)).toBe('1 KB');
    expect(formatBytes(1536)).toBe('1.5 KB');
    expect(formatBytes(0)).toBe('0 B');
  });

  it('handles invalid values safely', () => {
    expect(formatBytes(-10)).toBe('0 B');
    expect(formatBytes(Number.NaN)).toBe('0 B');
  });
});

describe('estimateChunks', () => {
  it('estimates count, full chunks, and remainder', () => {
    expect(estimateChunks(601, 10)).toEqual({
      count: 2,
      fullChunks: 1,
      remainderSeconds: 1,
    });
    expect(estimateChunks(130, 1)).toEqual({
      count: 3,
      fullChunks: 2,
      remainderSeconds: 10,
    });
    expect(estimateChunks(600, 10)).toEqual({
      count: 1,
      fullChunks: 1,
      remainderSeconds: 0,
    });
  });

  it('returns null without a usable duration or chunk length', () => {
    expect(estimateChunks(null, 10)).toBeNull();
    expect(estimateChunks(0, 10)).toBeNull();
    expect(estimateChunks(601, 0)).toBeNull();
    expect(estimateChunks(Number.NaN, 10)).toBeNull();
  });
});
