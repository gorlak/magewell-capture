# ADR-0012: Run the monitor as one asyncio process with a build-free web UI

- **Status:** Accepted
- **Date:** 2026-05-23
- **Recorded:** 2026-12-29, retroactively (see ADR-0000)
- **Sources:** commit `93800c8`; `DECISIONS.md` "Architecture", "Findings
  during implementation" and "Script separation"; `scripts/monitor.py`

## Context

The monitor has to do four things on one machine: supervise the ffmpeg process,
serve the web UI and a JSON API over HTTP, serve recorded files for playback,
and push the preview stream to browsers over a WebSocket. The earlier plan had
a separate HTTP server process (ADR-0008).

One finding shaped the WebSocket side. A WebSocket server written by hand on
asyncio, which passed its own in-process tests, was rejected by real browsers.
Safari reported that it could not parse the response, and Firefox closed the
connection with code 1006. The cause was never found. The `websockets` library
worked at once.

## Decision

We will run the monitor as a single asyncio process, `scripts/monitor.py`,
built from these parts:

- **ffmpeg** runs as a child process of the monitor.
- **HTTP** is a small server written directly on asyncio streams. It serves
  the static pages, the JSON API, and recorded files with byte-range support.
- **WebSocket** uses the `websockets` library, listening on the HTTP port
  plus one.
- **The UI** is static HTML with inline JavaScript in `scripts/web/`
  (`index.html` and `view.html`). There is no framework and no build step.

`scripts/capture.py` stays as a separate tool for a simple one-shot capture
with no server. It is used for quick tests and diagnostics. Both scripts share
`scripts/capture_shared.py`, which holds the signal probe, the ffmpeg command
builders and the file-naming functions.

## Consequences

- There is one process to start, stop and supervise.
- `websockets` is the only third-party Python package the scripts import.
- The HTTP server is the project's own code. Request parsing, range handling
  and connection teardown all have to be maintained here. One teardown problem
  is described in ADR-0015.
- Two ports must be reachable from the browser. The page works out the
  WebSocket port as its own port plus one, treating an empty port as 80.
- The ffmpeg command builders are pure functions, so their output can be unit
  tested without hardware (ADR-0013).
- The history does not record why an HTTP framework was not used.

## Implementation

As of commit `4adadd6`.

- `scripts/monitor.py` is one file of about 1,300 lines. `AppContext` holds
  the state and supervises ffmpeg. `StreamBroadcaster` fans the preview out.
  `HTTPServer` serves pages, the API and files. `async_main()` starts both
  servers and handles shutdown.
- `HTTPServer` uses `asyncio.start_server`. `_handle()` parses the request
  line and headers by hand and dispatches on the path with one `if`/`elif`
  chain. `_handle_file()` serves `/files/<name>` with `Range` support
  (responses 206 and 416) in 256 KiB chunks.
- The WebSocket server is `serve(ws_handler, "0.0.0.0", port +
  WS_PORT_OFFSET, close_timeout=1)` from `websockets.asyncio.server`.
- The pages are `scripts/web/index.html` (index, capture and finalizing
  views) and `scripts/web/view.html`. The index page polls `/api/status`
  every 500 ms during a capture or finalization and every 2 seconds
  otherwise.
- `scripts/capture.py` is the one-shot tool. `scripts/capture_shared.py` is
  the shared module.
- **Tests:** `tests/test_websocket.py` starts the HTTP and WebSocket servers
  in-process. `tests/test_monitor.py` and `tests/test_meta.py` drive
  `AppContext` directly. `tests/test_virtual_device.py` runs the whole
  process (tier 2).
- **Gaps:**
  - The last branch of `_handle()` serves any path below `scripts/web/` and
    does not normalise it. See the Implementation section of ADR-0021.
  - `websockets` is declared as a development dependency only (ADR-0005).
