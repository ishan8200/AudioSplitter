const MAX_PATTERN_LENGTH = 120;
const MAX_BASE_LENGTH = 180;
const INDEX_TOKEN = /^index:0([1-6])d$/;
const UNSAFE_CHARS = /[\u0000-\u001f\u007f\\/:*?"<>|]/g;

interface PatternPart {
  kind: 'literal' | 'token';
  value: string;
}

function trimChars(value: string, chars: string): string {
  const escaped = chars.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  return value.replace(new RegExp(`^[${escaped}]+|[${escaped}]+$`, 'g'), '');
}

function tokenize(pattern: string): PatternPart[] {
  const parts: PatternPart[] = [];
  let literal = '';
  let index = 0;
  while (index < pattern.length) {
    const char = pattern[index];
    if (char === '{') {
      if (literal) {
        parts.push({ kind: 'literal', value: literal });
        literal = '';
      }
      const end = pattern.indexOf('}', index + 1);
      if (end === -1 || pattern.slice(index + 1, end).includes('{')) {
        throw new Error('Unmatched brace in pattern.');
      }
      parts.push({ kind: 'token', value: pattern.slice(index + 1, end) });
      index = end + 1;
    } else if (char === '}') {
      throw new Error('Unmatched brace in pattern.');
    } else {
      literal += char;
      index += 1;
    }
  }
  if (literal) {
    parts.push({ kind: 'literal', value: literal });
  }
  return parts;
}

function tokenError(token: string): string | null {
  if (token === 'name' || token === 'minutes' || token === 'index') {
    return null;
  }
  if (token.startsWith('index:')) {
    return INDEX_TOKEN.test(token)
      ? null
      : 'Index padding must be between 1 and 6, like {index:03d}.';
  }
  return `Unknown token {${token}}.`;
}

export function validatePattern(pattern: string): string | null {
  if (!pattern || !pattern.trim()) {
    return 'Pattern is required.';
  }
  if (pattern.length > MAX_PATTERN_LENGTH) {
    return `Pattern is too long (max ${MAX_PATTERN_LENGTH} characters).`;
  }
  let parts: PatternPart[];
  try {
    parts = tokenize(pattern);
  } catch (error) {
    return error instanceof Error ? error.message : 'Invalid pattern.';
  }
  let hasIndex = false;
  for (const part of parts) {
    if (part.kind !== 'token') {
      continue;
    }
    const error = tokenError(part.value);
    if (error) {
      return error;
    }
    if (part.value === 'index' || part.value.startsWith('index:')) {
      hasIndex = true;
    }
  }
  if (!hasIndex) {
    return 'Pattern must include {index} so each chunk gets a unique name.';
  }
  return null;
}

function sanitizeBase(value: string, fallback = 'audio'): string {
  const normalized = value.normalize('NFC').replace(UNSAFE_CHARS, '_');
  const cleaned = trimChars(normalized, ' .');
  if (!trimChars(cleaned, '._')) {
    return fallback;
  }
  return cleaned;
}

function formatMinutes(minutes: number): string {
  const rounded = Number(minutes.toFixed(6));
  return String(rounded);
}

function assemble(
  parts: PatternPart[],
  name: string,
  index: number,
  minutes: number,
): string {
  let output = '';
  for (const part of parts) {
    if (part.kind === 'literal') {
      output += part.value.normalize('NFC').replace(UNSAFE_CHARS, '_');
    } else if (part.value === 'name') {
      output += name;
    } else if (part.value === 'minutes') {
      output += formatMinutes(minutes);
    } else if (part.value === 'index') {
      output += String(index);
    } else {
      const match = INDEX_TOKEN.exec(part.value);
      const width = match ? Number(match[1]) : 1;
      output += String(index).padStart(width, '0');
    }
  }
  return output;
}

export function renderChunkFilename(
  pattern: string,
  name: string,
  index: number,
  minutes: number,
  extension: string,
): string {
  const error = validatePattern(pattern);
  if (error) {
    throw new Error(error);
  }
  const parts = tokenize(pattern);
  const cleanName = sanitizeBase(name);
  let base = trimChars(assemble(parts, cleanName, index, minutes), ' .');
  if (base.length > MAX_BASE_LENGTH) {
    const excess = base.length - MAX_BASE_LENGTH;
    const kept = cleanName.slice(0, Math.max(1, cleanName.length - excess));
    const trimmedName = trimChars(kept, ' ._') || 'a';
    base = trimChars(assemble(parts, trimmedName, index, minutes), ' .');
  }
  if (base.length > MAX_BASE_LENGTH) {
    base = trimChars(base.slice(0, MAX_BASE_LENGTH), ' .');
  }
  base = base || 'audio';
  const suffix = extension.startsWith('.') ? extension : `.${extension}`;
  return `${base}${suffix}`;
}

export function zipFilename(name: string): string {
  const cleaned =
    trimChars(sanitizeBase(name).slice(0, MAX_BASE_LENGTH), ' .') || 'audio';
  return `${cleaned}_chunks.zip`;
}
