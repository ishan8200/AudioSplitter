from __future__ import annotations

import re
import unicodedata

MAX_PATTERN_LENGTH = 120
MAX_BASE_LENGTH = 180
_INDEX_TOKEN = re.compile(r"^index:0([1-6])d$")
_UNSAFE = re.compile(r'[\x00-\x1f\x7f\\/:*?"<>|]')


def _tokenize(pattern: str) -> list[tuple[str, str]]:
    """Return ('literal', text) and ('token', inner) parts, raising ValueError for bad syntax."""
    parts: list[tuple[str, str]] = []
    literal: list[str] = []
    index = 0
    while index < len(pattern):
        char = pattern[index]
        if char == "{":
            if literal:
                parts.append(("literal", "".join(literal)))
                literal = []
            end = pattern.find("}", index + 1)
            if end == -1 or "{" in pattern[index + 1 : end]:
                raise ValueError("Unmatched brace in pattern.")
            parts.append(("token", pattern[index + 1 : end]))
            index = end + 1
        elif char == "}":
            raise ValueError("Unmatched brace in pattern.")
        else:
            literal.append(char)
            index += 1
    if literal:
        parts.append(("literal", "".join(literal)))
    return parts


def _token_error(token: str) -> str | None:
    if token in {"name", "minutes", "index"}:
        return None
    if token.startswith("index:"):
        if _INDEX_TOKEN.match(token):
            return None
        return "Index padding must be between 1 and 6, like {index:03d}."
    return f"Unknown token {{{token}}}."


def validate_pattern(pattern: str) -> str | None:
    if not pattern or not pattern.strip():
        return "Pattern is required."
    if len(pattern) > MAX_PATTERN_LENGTH:
        return f"Pattern is too long (max {MAX_PATTERN_LENGTH} characters)."
    try:
        parts = _tokenize(pattern)
    except ValueError as exc:
        return str(exc)
    has_index = False
    for kind, value in parts:
        if kind != "token":
            continue
        error = _token_error(value)
        if error:
            return error
        if value == "index" or value.startswith("index:"):
            has_index = True
    if not has_index:
        return "Pattern must include {index} so each chunk gets a unique name."
    return None


def _sanitize(value: str, fallback: str) -> str:
    normalized = unicodedata.normalize("NFC", value)
    cleaned = _UNSAFE.sub("_", normalized).strip(" .")
    if not cleaned.strip("._"):
        return fallback
    return cleaned


def sanitize_component(value: str, fallback: str = "audio", max_length: int = MAX_BASE_LENGTH) -> str:
    cleaned = _sanitize(value, fallback)
    cleaned = cleaned[:max_length].rstrip(" .")
    return cleaned or fallback


def _format_minutes(minutes: float) -> str:
    return f"{float(minutes):g}"


def _assemble(parts: list[tuple[str, str]], name: str, index: int, minutes: float) -> str:
    rendered: list[str] = []
    for kind, value in parts:
        if kind == "literal":
            rendered.append(_UNSAFE.sub("_", unicodedata.normalize("NFC", value)))
        elif value == "name":
            rendered.append(name)
        elif value == "minutes":
            rendered.append(_format_minutes(minutes))
        elif value == "index":
            rendered.append(str(index))
        else:
            width = int(_INDEX_TOKEN.match(value).group(1))
            rendered.append(str(index).zfill(width))
    return "".join(rendered)


def render_filename(
    pattern: str,
    name: str,
    index: int,
    minutes: float,
    extension: str,
) -> str:
    error = validate_pattern(pattern)
    if error:
        raise ValueError(error)
    parts = _tokenize(pattern)
    clean_name = _sanitize(name, "audio")
    base = _assemble(parts, clean_name, index, minutes).strip(" .")

    if len(base) > MAX_BASE_LENGTH:
        excess = len(base) - MAX_BASE_LENGTH
        trimmed_name = clean_name[: max(1, len(clean_name) - excess)].rstrip(" ._") or "a"
        base = _assemble(parts, trimmed_name, index, minutes).strip(" .")
    if len(base) > MAX_BASE_LENGTH:
        base = base[:MAX_BASE_LENGTH].rstrip(" .")
    base = base or "audio"
    suffix = extension if extension.startswith(".") else f".{extension}"
    return f"{base}{suffix}"


def zip_filename(name: str) -> str:
    return f"{sanitize_component(name)}_chunks.zip"
