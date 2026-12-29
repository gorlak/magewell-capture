# ADR-0017: Cut recordings with input-side seeking and a one-second keyframe interval

- **Status:** Accepted
- **Date:** 2026-06-16
- **Recorded:** 2026-12-29, retroactively (see ADR-0000)
- **Sources:** commits `353b6cf`, `d026a97`, `95453c1`; `DECISIONS.md`
  "Extraction seeking: input-mode"; `scripts/capture_shared.py`
  (`build_extract_cmd`)

## Context

Recordings are cut from the session file by stream copy (ADR-0009). A stream
copy cannot start in the middle of a group of pictures: video can only begin on
a keyframe. Audio has no such limit. How ffmpeg is told to seek decides whether
the two stay in sync.

Two approaches were tried and failed:

- **Seeking on the output side** (`-ss` after `-i`). Audio started exactly at
  the mark, and video started at the next keyframe after it. Audio ran ahead
  of video by up to one keyframe interval for the whole clip.
- **`-reset_timestamps 1`.** This resets each stream's timestamps to zero
  independently, which produced the same kind of constant offset.

## Decision

We will build the extraction command as follows.

- `-ss` goes before `-i`. ffmpeg then seeks the whole file to the keyframe at
  or before the mark, and audio and video both start there.
- The end time is the mark-out plus 0.15 seconds.
- Streams are copied (`-c copy`).
- `-avoid_negative_ts make_zero` shifts timestamps so the clip starts at zero.
- `-movflags +faststart` is not used.

We will encode with a keyframe every second (`round(fps)` frames) instead of
every two seconds.

## Consequences

- Audio and video stay in sync.
- A recording starts up to one second before its mark-in, never after it.
- The shorter keyframe interval halves that lead-in. It also halves the
  preview delay (ADR-0010).
- Starting timestamps at zero avoids a small sync error that VLC and QuickTime
  on macOS showed with the original timestamps. Browsers were not affected.
- The 0.15-second pad keeps the last audio packet when the cut falls on a
  packet boundary.
- Extracted files have their index at the end of the file. Browsers cope by
  requesting the end of the file first. Leaving out `faststart` saves 30 to 60
  seconds per large recording, because that option rewrites the whole file.

## Implementation

As of commit `4adadd6`.

- `build_extract_cmd(source, start, end, output)` in
  `scripts/capture_shared.py` returns
  `ffmpeg -hide_banner -ss <start> -i <source> -to <end + 0.15> -c copy
  -avoid_negative_ts make_zero <output>`.
- `AppContext._run_finalization()` in `scripts/monitor.py` runs it once per
  marked range.
- The keyframe interval is `gop = round(fps)` in `_video_encode_args()` and
  `_software_video_encode_args()`.
- **Tests:** `TestBuildExtractCmd` in `tests/test_capture_shared.py` asserts
  the arguments and their order.
- **Gaps:**
  - **Recordings run past their mark-out.** `-to` is written after `-i`,
    which makes it an output option. With `-ss` before `-i`, ffmpeg restarts
    the output timestamps at zero, so `-to <end + 0.15>` stops the copy that
    many seconds after the seek point, not at the mark-out. A recording is
    too long by about its mark-in time, limited by the end of the session.
    The arguments have been in this order since commit `d026a97`, which moved
    `-ss` and left `-to` where it was.
  - Measured on 2026-12-29 with ffmpeg 9.0.3 on a 90-second fragmented test
    file made with `libx264`: marks at 40 and 50 seconds gave a 52-second
    recording. Replacing `-to` with `-t <end - start + 0.15>`, or moving
    `-to` before `-i`, gave 12 seconds.
  - In the same measurement the copy began about 2 seconds before the
    mark-in, not within 1 second. That has not been checked on a real
    capture.
  - No test measures an extracted file. The tier 2 test marks a range that
    starts half a second into the session, where the error is too small to
    notice.
