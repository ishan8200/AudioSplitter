import { describe, expect, it } from 'vitest';

import { renderChunkFilename, validatePattern, zipFilename } from './naming';

describe('validatePattern', () => {
  it('accepts the default pattern and index padding widths 1 to 6', () => {
    expect(validatePattern('{name}_{index:03d}')).toBeNull();
    expect(validatePattern('{name}_{index}')).toBeNull();
    expect(validatePattern('{name}_{index:01d}')).toBeNull();
    expect(validatePattern('{name}_{index:06d}')).toBeNull();
    expect(validatePattern('{minutes}min {name} {index:02d}')).toBeNull();
  });

  it('rejects empty or whitespace-only patterns', () => {
    expect(validatePattern('')).toMatch(/required/i);
    expect(validatePattern('   ')).toMatch(/required/i);
  });

  it('requires an index token', () => {
    expect(validatePattern('{name}')).toMatch(/must include \{index\}/i);
    expect(validatePattern('{minutes}_{name}')).toMatch(/must include \{index\}/i);
  });

  it('rejects unknown tokens and empty braces', () => {
    expect(validatePattern('{name}_{bogus}')).toMatch(/unknown token/i);
    expect(validatePattern('{name}_{index}}')).toMatch(/unmatched brace/i);
    expect(validatePattern('{}')).toMatch(/unknown token/i);
  });

  it('rejects unmatched braces', () => {
    expect(validatePattern('{name}_{index')).toMatch(/unmatched brace/i);
    expect(validatePattern('{name}_{index}}')).toMatch(/unmatched brace/i);
    expect(validatePattern('{{{name}}}')).toMatch(/unmatched brace/i);
  });

  it('rejects invalid index padding', () => {
    expect(validatePattern('{name}_{index:0d}')).toMatch(/padding/i);
    expect(validatePattern('{name}_{index:07d}')).toMatch(/padding/i);
    expect(validatePattern('{name}_{index:3d}')).toMatch(/padding/i);
    expect(validatePattern('{name}_{index:003d}')).toMatch(/padding/i);
  });
});

describe('renderChunkFilename', () => {
  it('renders the default pattern with a three-digit index', () => {
    expect(
      renderChunkFilename('{name}_{index:03d}', 'Cell Structure', 1, 10, '.mp3'),
    ).toBe('Cell Structure_001.mp3');
    expect(
      renderChunkFilename('{name}_{index:03d}', 'Cell Structure', 12, 10, '.mp3'),
    ).toBe('Cell Structure_012.mp3');
  });

  it('supports padding, minutes, and an extension without a dot', () => {
    expect(
      renderChunkFilename('Part {index:02d} ({minutes}min)', 'Biology', 2, 6, 'mp3'),
    ).toBe('Part 02 (6min).mp3');
    expect(renderChunkFilename('{name}_{index}', 'Math', 1, 7.5, '.m4a')).toBe(
      'Math_1.m4a',
    );
  });

  it('sanitizes unsafe characters while preserving percent', () => {
    const filename = renderChunkFilename(
      '{name}_{index:03d}',
      '100% / weird: "name"',
      1,
      10,
      '.mp3',
    );
    expect(filename).not.toMatch(/[\\/:"<>|?*]/);
    expect(filename).toContain('100%');
    expect(filename.endsWith('_001.mp3')).toBe(true);

    const backslash = renderChunkFilename('{name}_{index}', 'a\\b', 1, 10, '.mp3');
    expect(backslash).toBe('a_b_1.mp3');
  });

  it('preserves unicode and falls back to audio for empty names', () => {
    expect(
      renderChunkFilename('{name}_{index:03d}', 'Biología – Células', 1, 10, '.mp3'),
    ).toBe('Biología – Células_001.mp3');
    expect(renderChunkFilename('{name}_{index:03d}', '///', 1, 10, '.mp3')).toBe(
      'audio_001.mp3',
    );
    expect(renderChunkFilename('{name}_{index:03d}', '  ...  ', 1, 10, '.mp3')).toBe(
      'audio_001.mp3',
    );
  });

  it('trims trailing dots from the name and caps very long names', () => {
    expect(renderChunkFilename('{name}_{index}', 'Biology...', 1, 10, '.mp3')).toBe(
      'Biology_1.mp3',
    );
    const filename = renderChunkFilename(
      '{name}_{index:03d}',
      'x'.repeat(300),
      1,
      10,
      '.mp3',
    );
    expect(filename.endsWith('_001.mp3')).toBe(true);
    expect(filename.length).toBeLessThanOrEqual(180 + '.mp3'.length);
  });

  it('formats minute values compactly', () => {
    expect(renderChunkFilename('{name}_{minutes}_{index}', 'A', 1, 10.0, '.mp3')).toBe(
      'A_10_1.mp3',
    );
    expect(renderChunkFilename('{name}_{minutes}_{index}', 'A', 1, 7.5, '.mp3')).toBe(
      'A_7.5_1.mp3',
    );
  });

  it('throws when the pattern is invalid', () => {
    expect(() =>
      renderChunkFilename('{name}', 'Biology', 1, 10, '.mp3'),
    ).toThrow(/must include \{index\}/i);
    expect(() =>
      renderChunkFilename('{name}_{bogus}', 'Biology', 1, 10, '.mp3'),
    ).toThrow(/unknown token/i);
    expect(() =>
      renderChunkFilename('{name}_{index', 'Biology', 1, 10, '.mp3'),
    ).toThrow(/unmatched brace/i);
  });
});

describe('zipFilename', () => {
  it('is safe and ends with _chunks.zip', () => {
    const value = zipFilename('Biology / Cells');
    expect(value).not.toContain('/');
    expect(value.endsWith('_chunks.zip')).toBe(true);
    expect(zipFilename('///')).toBe('audio_chunks.zip');
  });
});
