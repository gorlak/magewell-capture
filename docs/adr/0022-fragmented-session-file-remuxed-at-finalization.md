# ADR-0022: Write the session file in fragments and remux it at finalization

- **Status:** Accepted
- **Date:** 2026-06-18
- **Recorded:** 2026-12-29, retroactively (see ADR-0000)
- **Sources:** commits `93800c8`, `a843f02`, `95453c1`;
  `scripts/capture_shared.py` (`build_monitor_cmd`); `scripts/monitor.py`
  (`_run_finalization`)

## Context

The session file is the only copy of everything captured in a session
(ADR-0009). An ordinary MP4 file keeps its index, the `moov` box, at the end,
and ffmpeg writes it only when it exits cleanly. A file without that index
cannot be played or cut.

The format of the session file changed twice before this decision:

- **2026-05-23, MP4 with `faststart`.** On exit, ffmpeg rewrites the file to
  move the index to the front. A second SIGINT during that rewrite left a file
  with no index.
- **2026-06-15, plain MP4.** The index stays at the end and there is no
  rewrite. But ffmpeg sometimes hangs in the kernel on shutdown and has to be
  killed (ADR-0015). A killed ffmpeg never writes the index, and the whole
  session was lost.

## Decision

During capture we will write the session file as fragmented MP4, with the
muxer flags `+frag_keyframe+empty_moov+default_base_moof+global_sidx`. ffmpeg
writes a small header at once, and then a self-contained fragment at each
keyframe, which is once a second.

At finalization, once ffmpeg has stopped and the recordings have been
extracted, we will remux the session file into an ordinary MP4 by stream copy.
The copy is written to a temporary file that then replaces the original. If
the remux fails, the fragmented original is kept.

Before extracting, the monitor checks the session file with ffprobe. If it is
unreadable, extraction is skipped and the finalizing page reports the error.

The same commit removed `faststart` from extracted recordings (ADR-0017).

## Consequences

- A crash, a kill or a power cut costs at most the last fragment, about one
  second.
- Recordings are extracted from the fragmented file directly.
- After the remux, browsers can seek in the session file as they can in a
  recording.
- The remux needs free disk space equal to the session file's size while it
  runs, and takes time in proportion to that size. The finalizing page shows
  it as a separate step.
- Sessions that are aborted, or that end because ffmpeg exited unexpectedly,
  do not go through finalization. Their session files stay fragmented.
- The seek index requested by `global_sidx` is written only on a clean exit.
- The one-shot `capture.py` still writes a `faststart` MP4 and depends on
  ffmpeg being interrupted only once (ADR-0015).

## Implementation

As of commit `4adadd6`.

- The first output of `build_monitor_cmd()` in `scripts/capture_shared.py`
  is the session file, written with
  `-movflags +frag_keyframe+empty_moov+default_base_moof+global_sidx`.
- `AppContext._run_finalization()` in `scripts/monitor.py` runs the steps in
  order. It stops ffmpeg, then checks the file with `ffprobe -v error
  -show_entries format=duration`. If that fails it sets the progress step to
  `error` and extracts nothing. Otherwise it extracts the recordings, sets
  the step to `remuxing_session`, and runs `ffmpeg -hide_banner -i <session>
  -c copy <session>.remux.mp4`.
- When the remux succeeds, `Path.replace()` moves the temporary file over
  the original. When it fails, the temporary file is deleted and the
  fragmented original stays.
- `abort_capture()` and `_watch_ffmpeg_exit()` do not remux.
- **Tests:** `test_file_has_no_faststart` in `tests/test_capture_shared.py`.
  `test_incomplete_session_sets_error_step` in `tests/test_meta.py` covers
  the ffprobe check. `test_synthetic_session_has_valid_moov` in
  `tests/test_virtual_device.py` (tier 2) and
  `test_session_file_has_valid_moov_after_shutdown` in
  `tests/test_shutdown.py` (tier 3) check that a session file is readable
  after the monitor is stopped.
- **Gaps:**
  - No test is specific to the remux step.
  - Free disk space is not checked before the remux starts.
  - By reading the code: if the monitor is shut down during the remux, the
    finalization task is cancelled, the temporary `.remux.mp4` file is left
    in `sessions/`, and nothing removes it. The delete controls do not match
    that name.
