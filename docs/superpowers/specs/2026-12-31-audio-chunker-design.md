# Audio Chunker Design

## Intent and why

Split a long MP3 into fixed six-minute files that are easy to feed into note-taking or transcription workflows. The source is `audio_20261229_0420.mp3` (203,225,557 bytes, 320 kbps, 44.1 kHz stereo MP3, about 85 minutes, so about 15 chunks).

## Goals

- A reusable Python 3 script, `split_audio.py`, that takes an input audio path and a chunk length in minutes (default `6`).
- Output files named `<stem>_001.<ext>`, `<stem>_002.<ext>`, and so on in `chunks/` next to the input file.
- Preserve the original audio quality; the final chunk holds whatever remains.
- Refuse to overwrite existing chunk files unless `--overwrite` is passed.
- Verify the generated chunks before reporting completion.

## Non-goals and anti-goals

- No exact 360.000-second boundary guarantee.
- No overlap, silence detection, transcription, or chunk merging.
- No re-encoding during normal use.
- Do not modify or delete the source file.

## Constraints

- `ffmpeg` is not installed in the WSL environment yet; install it with `apt-get` before running the script.
- Python 3 is available; use only the standard library plus the `ffmpeg` executable.

## Approaches

1. **ffmpeg segment muxer with stream copy (chosen).** Fast, lossless, cuts on MP3 frame boundaries (roughly 0.03 seconds of drift at most). Drift is irrelevant for notes and transcription. This is the simplest reliable option.
2. **ffmpeg re-encode for exact cuts.** Exact six-minute boundaries, but slower and introduces generation loss for no benefit to the stated use.
3. **Pure-Python MP3 splitting.** Avoids an external binary but is fragile and much more code than this task warrants.

## Design

- Script: `split_audio.py` in the project root.
- CLI: `python3 split_audio.py INPUT [--minutes 6] [--out-dir DIR] [--overwrite]`.
- Default output directory: `chunks/` beside the input file.
- Check `ffmpeg` is on `PATH`; fail with a clear install message if missing.
- Reject non-positive chunk lengths and missing input files.
- Before running ffmpeg, check whether any planned output files already exist and fail unless `--overwrite` is passed.
- Invoke ffmpeg's segment muxer with stream copy, `-segment_time` set from minutes, and `-reset_timestamps 1`.
- After ffmpeg exits, confirm output files exist and print their names.

## Verification

- Run `python3 split_audio.py audio_20261229_0420.mp3`.
- Confirm roughly 15 output files exist and each is close to 360 seconds except the last.
- Confirm the source file is unchanged.

## Left to the builder

- Choose the exact ffmpeg argument list and output-pattern handling.
- Decide how to validate output durations without adding non-standard Python dependencies.
