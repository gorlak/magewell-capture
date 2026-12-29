# ADR-0009: Capture continuously and extract marked recordings afterwards

- **Status:** Accepted
- **Date:** 2026-05-23
- **Recorded:** 2026-12-29, retroactively (see ADR-0000)
- **Sources:** commit `93800c8`; `DECISIONS.md` "Architecture: always-capture,
  mark-and-extract" and "Why this design"

## Context

The operator watches a live preview and decides when to record. The obvious
design starts ffmpeg when Record is pressed and stops it when Stop is pressed.
That was rejected: restarting the capture pipeline is brittle, it interrupts
the preview, and frames can be lost at each transition.

There is a second problem. The preview is delayed by a few seconds (ADR-0010).
The frame the operator sees when pressing Record left the encoder some time
ago.

## Decision

We will run ffmpeg for the whole session and write one continuous **session
file**. Pressing Record or Stop does not touch ffmpeg. It only stores a mark.

Marks are expressed in stream time. The browser sends the position of the frame
currently on screen (`video.currentTime`) with each mark, so a cut lands on
what the operator saw, whatever the preview delay.

When the session is completed, each marked interval is extracted from the
session file into its own **recording** file. Extraction is a stream copy
(`ffmpeg -c copy`): the video is not re-encoded.

The session file is kept after extraction.

## Consequences

- Starting a recording is instant and cannot disturb the capture or the
  preview.
- Extraction is fast and loses no quality.
- A stream copy can only start on a keyframe, so each recording begins slightly
  before its mark (ADR-0017).
- Everything is written to disk, including time that was never marked, and
  session files stay until someone deletes them. The UI therefore shows free
  disk space and warns when less than about four hours of capture remain.
- Recordings do not exist until the session has been completed and ffmpeg has
  stopped.
- Files are named by convention: `session_YYYYMMDD_HHMMSS.mp4` for a session,
  and `session_YYYYMMDD_HHMMSS_N_starting_<offset>.mp4` for its Nth recording,
  where the offset is the start time within the session (for example `2m30s`).
- In the first version, extraction ran when the monitor received Ctrl-C. Since
  2026-06-16 it runs when the operator completes the session from the browser
  (ADR-0016).

## Implementation

As of commit `4adadd6`.

- `AppContext.start_ffmpeg()` in `scripts/monitor.py` starts one ffmpeg
  process per session with the command from `build_monitor_cmd()`. The
  session file is named by `make_output_path(sessions_dir, prefix="session")`.
- `SessionState.mark_in()` and `mark_out()` store each marked range as an
  `(in, out)` pair in `segments`. `HTTPServer._handle_mark()` serves
  `/api/mark-in` and `/api/mark-out`. It takes the time from the `t` query
  parameter, answers 400 without it, and rewrites the session's metadata file
  after every mark.
- In `scripts/web/index.html` the record button sends `video.currentTime` as
  `t`.
- `AppContext._run_finalization()` runs `build_extract_cmd()` once per range
  and names each output with `make_recording_path()`. It does not delete the
  session file.
- `_file_listing()` reports free and total disk space to the index page.
  `_stall_detector()` raises the low-disk warning.
- **Tests:** `tests/test_state_machine.py` covers marking.
  `TestBuildExtractCmd` and `TestMakeRecordingPath` in
  `tests/test_capture_shared.py` cover the command and the names.
  `TestRunFinalization` in `tests/test_meta.py` extracts from a generated
  file. `test_synthetic_record_extract` in `tests/test_virtual_device.py`
  runs the whole cycle (tier 2).
- **Gaps:**
  - Recordings are longer than their marks. See the Implementation section
    of ADR-0017.
  - A recording that is still open when the session is completed is closed
    at the server's elapsed time (`session.elapsed` in `complete_capture()`),
    not at a stream time from the browser.
  - Marks are written to the metadata file but never read back. If the
    monitor stops during a capture, the session is aborted (ADR-0015) and its
    marked ranges are not extracted, then or later.
