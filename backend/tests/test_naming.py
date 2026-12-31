from __future__ import annotations

import pytest

from app.naming import render_filename, validate_pattern, zip_filename


def test_default_pattern_renders_three_digit_index():
    assert (
        render_filename("{name}_{index:03d}", "Cell Structure", 1, 10, ".mp3")
        == "Cell Structure_001.mp3"
    )
    assert (
        render_filename("{name}_{index:03d}", "Cell Structure", 12, 10, ".mp3")
        == "Cell Structure_012.mp3"
    )


def test_pattern_supports_padding_minutes_and_extension_without_dot():
    assert render_filename("Part {index:02d} ({minutes}min)", "Biology", 2, 6, "mp3") == (
        "Part 02 (6min).mp3"
    )
    assert render_filename("{name}_{index}", "Math", 1, 7.5, ".m4a") == "Math_1.m4a"


def test_unsafe_characters_and_percent_are_sanitized():
    filename = render_filename(
        "{name}_{index:03d}", '100% / weird: "name"', 1, 10, ".mp3"
    )
    assert "/" not in filename
    assert "\\" not in filename
    assert '"' not in filename
    assert ":" not in filename
    assert filename.endswith("_001.mp3")
    # The ffmpeg segment template never contains the user's name, so '%' is safe.
    assert "100%" in filename


def test_unicode_is_preserved_and_empty_names_fall_back_to_audio():
    assert render_filename("{name}_{index:03d}", "Biología – Células", 1, 10, ".mp3") == (
        "Biología – Células_001.mp3"
    )
    assert render_filename("{name}_{index:03d}", "///", 1, 10, ".mp3") == "audio_001.mp3"
    assert render_filename("{name}_{index:03d}", "  ...  ", 1, 10, ".mp3") == "audio_001.mp3"


def test_long_names_are_capped_and_trailing_dots_removed():
    filename = render_filename("{name}_{index:03d}", "x" * 300, 1, 10, ".mp3")
    assert filename.endswith("_001.mp3")
    assert len(filename) <= 180 + len(".mp3")
    assert not filename.endswith(" .mp3")

    dotted = render_filename("{name}_{index}", "Biology...", 1, 10, ".mp3")
    assert dotted == "Biology_1.mp3"


@pytest.mark.parametrize(
    ("pattern", "fragment"),
    [
        ("", "required"),
        ("   ", "required"),
        ("{name}_{index:03d}", None),
        ("{name}_{index}", None),
        ("{name}_{index:01d}", None),
        ("{name}_{index:06d}", None),
    ],
)
def test_validate_pattern_accepts_valid_patterns(pattern, fragment):
    error = validate_pattern(pattern)
    if fragment is None:
        assert error is None
    else:
        assert error is not None and fragment in error


@pytest.mark.parametrize(
    ("pattern", "fragment"),
    [
        ("{name}", "must include {index}"),
        ("{name}_{bogus}", "Unknown token"),
        ("{name}_{index", "Unmatched brace"),
        ("{name}_{index}}", "Unmatched brace"),
        ("{name}_{index:0d}", "padding"),
        ("{name}_{index:07d}", "padding"),
        ("{name}_{index:3d}", "padding"),
        ("{name}_{index:003d}", "padding"),
        ("{}", "Unknown token"),
    ],
)
def test_validate_pattern_rejects_invalid_patterns(pattern, fragment):
    error = validate_pattern(pattern)
    assert error is not None
    assert fragment.lower() in error.lower()


def test_render_rejects_invalid_pattern():
    with pytest.raises(ValueError, match="must include"):
        render_filename("{name}", "Biology", 1, 10, ".mp3")


def test_zip_filename_is_safe():
    value = zip_filename("Biology / Cells")
    assert "/" not in value
    assert value.endswith("_chunks.zip")
    assert zip_filename("///") == "audio_chunks.zip"
