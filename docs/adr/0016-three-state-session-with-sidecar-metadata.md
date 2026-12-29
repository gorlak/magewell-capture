# ADR-0016: Model a capture as a three-state session with sidecar metadata

- **Status:** Accepted
- **Date:** 2026-06-16
- **Recorded:** 2026-12-29, retroactively (see ADR-0000)
- **Sources:** commits `3cfc096`, `353b6cf`, `bb0eec5`, `95453c1`;
  `DECISIONS.md` "Session lifecycle: no separate REPORT state";
  `scripts/monitor.py`

## Context

The first monitor began capturing when it was launched and extracted
recordings when it received Ctrl-C. An appliance that runs as a service needs
more: sessions must be started and finished from the browser, one after
another, and their results must remain viewable later.

The first design for this had four states, ending in a REPORT page that showed
the results of extraction. That page would have existed only in memory, and it
repeated what the file listing already showed.

## Decision

**States.** The monitor is always in one of three states.

| State | What is happening | Leaves by |
|---|---|---|
| INDEX | Idle. The page lists sessions, recordings and free disk space. | `POST /api/start` |
| CAPTURING | ffmpeg is running. A sub-state, STANDBY or RECORDING, tracks whether a mark is open. | `POST /api/complete` or `POST /api/abort` |
| FINALIZING | ffmpeg is stopped, recordings are extracted, the session file is remuxed. | Returns to INDEX |

Marks are set with `/api/mark-in` and `/api/mark-out` (ADR-0009). There is no
REPORT state.

**Sidecar metadata.** Each session file and each recording file gets a JSON
file with the same base name, written atomically. A session's file holds the
detected signal, the start time, the marked segments, the result of each
extraction, any warnings, and whether the session was aborted. A recording's
file holds its parent session, its start, end and duration, and the signal.

**File first.** The video file is the primary object. Its metadata adds to it
and is never required. One page, `/view?file=<name>`, plays any session or
recording, and shows the sidecar as a table when one exists.

**Warnings.** During CAPTURING the monitor collects warnings into the session:
ffmpeg log lines that match known error patterns, a session file that is not
growing, and free disk space below about four hours of capture.

**Unexpected exit.** If ffmpeg exits by itself during CAPTURING, the session is
marked aborted in its sidecar and the monitor returns to INDEX.

## History

- 2026-06-18: after finalization finishes, the page now stays on the result
  until the operator dismisses it (`POST /api/dismiss`). The module docstring
  in `monitor.py` still describes the return to INDEX as automatic.

## Consequences

- State lives in memory. Restarting the monitor returns it to INDEX. Files and
  their sidecars survive, so earlier results stay viewable.
- There is one session at a time.
- File names are the identifiers in the API. The server accepts only names
  that match the session and recording naming patterns.
- Completing a session that has no marks is refused. Such a session must be
  aborted, which keeps the session file and extracts nothing.
- The disk warning assumes 20 Mbps (ADR-0007).

## Implementation

As of commit `4adadd6`. All names are in `scripts/monitor.py` unless stated.

- **States.** The enums `AppState` (INDEX, CAPTURING, FINALIZING) and `State`
  (STANDBY, RECORDING). `AppContext.app_state` holds the first and
  `SessionState.state` the second.
- **Transitions.** `start_ffmpeg()`, `complete_capture()`, `abort_capture()`
  and `_run_finalization()` on `AppContext`, reached through
  `HTTPServer._handle()`: `POST /api/start`, `/api/complete`, `/api/abort`
  and `/api/dismiss`, plus `/api/mark-in` and `/api/mark-out`. A request in
  the wrong state gets 409. `GET /api/status` returns `status_dict()`.
- **Finalization progress.** `_finalize_progress` carries a `step` of
  `stopping_ffmpeg`, `extracting`, `remuxing_session`, `done` or `error`,
  with one entry per recording.
- **Metadata files.** `_atomic_write_json()` writes `<name>.json.tmp` and
  renames it. `_write_meta()` writes the session's file at start, after each
  mark, on abort and during finalization. `_write_recording_meta()` writes a
  recording's file after its extraction succeeds. `GET /api/meta/<name>`
  serves them.
- **Warnings.** `_WARN_PATTERNS` holds five patterns, matched against ffmpeg's
  log in `_log_stderr()`. `_stall_detector()` checks the session file's size
  after 5 seconds and then every 10, and checks free disk space.
  `SessionState.add_warning()` drops duplicates.
- **Unexpected exit.** `_watch_ffmpeg_exit()`.
- **Names.** `_SESSION_NAME_RE`, `_RECORDING_NAME_RE` and `_NAME_RE`.
  Deleting uses `DELETE /api/session/<name>`, `/api/sessions`,
  `/api/recording/<name>` and `/api/recordings`.
- **Pages.** `scripts/web/index.html` and `scripts/web/view.html`.
- **Tests:** `tests/test_state_machine.py` (marks and sub-states),
  `tests/test_meta.py` (metadata and finalization), `tests/test_monitor.py`
  (`TestStallDetector`, `TestUnexpectedFfmpegExit`), `tests/test_websocket.py`
  (state checks over HTTP), and `test_synthetic_finalizing_dismiss` in
  `tests/test_virtual_device.py`.
- **Gaps:**
  - The mark routes do not check the HTTP method, and the page sets marks
    with GET requests.
  - The monitor never reads a metadata file back to restore state. The files
    are served to the view page and nothing else uses them (see also
    ADR-0009).
