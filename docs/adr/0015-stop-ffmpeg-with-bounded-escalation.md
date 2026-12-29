# ADR-0015: Stop ffmpeg gracefully, with bounded escalation

- **Status:** Accepted
- **Date:** 2026-06-15
- **Recorded:** 2026-12-29, retroactively (see ADR-0000)
- **Sources:** commits `93800c8`, `a843f02`, `0233954`, `7181829`, `95453c1`;
  `DECISIONS.md` "Findings during implementation" and "Shutdown: HTTP
  CLOSE-WAIT hang"; `scripts/monitor.py` (`stop_ffmpeg`)

## Context

A capture ends well only if ffmpeg exits cleanly and the monitor then goes on
to extract recordings. Between May and June 2026 several separate faults
stopped that from happening:

- **A second SIGINT corrupted the file.** Ctrl-C in a terminal reaches every
  process in the foreground group, so ffmpeg received it directly. When Python
  also forwarded it, the second signal interrupted ffmpeg while it was
  finishing the file.
- **Full pipes blocked ffmpeg.** ffmpeg writes the preview to stdout and its
  log to stderr. If the monitor stops reading either one, the pipe fills and
  ffmpeg blocks on a write, unable to act on a signal. This happened when the
  stdout reader was cancelled before ffmpeg exited. It also happened after
  about ten minutes of capture, when the stderr reader died: ffmpeg's progress
  lines end in a carriage return, not a newline, and overflowed the reader's
  line buffer.
- **ffmpeg could not be killed.** ffmpeg sometimes hangs inside the kernel
  while closing the V4L2 or ALSA device, in a state where even SIGKILL has no
  effect until the kernel call returns.
- **Browsers held connections open.** A browser that stops reading a file
  download, or a WebSocket client that never completes the closing handshake,
  kept the servers from shutting down.

## Decision

We will stop ffmpeg and shut down the monitor by these rules.

1. **ffmpeg is asked to stop with SIGINT, and is not signalled twice while it
   finishes a file.** `capture.py` ignores SIGINT itself and lets the terminal
   deliver it to ffmpeg. `monitor.py` sends SIGINT to ffmpeg when a session
   ends.
2. **The monitor keeps reading both of ffmpeg's pipes until ffmpeg exits.**
   While stopping, the stdout reader discards data instead of broadcasting it.
   The stderr reader recovers from over-long lines by reading in chunks until
   the next newline.
3. **Every wait has a limit.** The monitor waits 45 seconds for ffmpeg to exit
   after SIGINT, then sends SIGKILL and waits 10 seconds more. If ffmpeg is
   still present it continues anyway and leaves the stuck process behind.
4. **Server shutdown has limits too.** Each WebSocket send times out after
   2 seconds, the WebSocket closing handshake after 1 second, and closing both
   servers after 3 seconds. Tasks still running are then cancelled, and HTTP
   connections are aborted instead of closed gracefully.

## History

- The wait after SIGINT was 15 seconds when first documented. It is 45 seconds
  at commit `4adadd6`. The history does not record why it was raised.
- The design notes of the time (`DECISIONS.md`, since removed) said that
  `monitor.py` tracks which signal it received and forwards only SIGTERM, to
  avoid a second SIGINT after Ctrl-C. At commit
  `4adadd6` the code does not do that: `stop_ffmpeg` always sends SIGINT. An
  interactive Ctrl-C can therefore reach ffmpeg twice. The corruption that
  motivated the rule happened during the `faststart` rewrite, which the
  session file no longer uses (ADR-0022).

## Consequences

- The monitor always reaches extraction and always exits. The finalizing page
  shows which stage of stopping it is in.
- A stuck ffmpeg process may linger and keep the capture device open until the
  kernel call returns or the device is reset.
- Killing ffmpeg no longer loses the session, because the session file is
  written in fragments (ADR-0022).
- In service mode, systemd's stop timeout in the generated unit is 30 seconds,
  which is shorter than the monitor's own 45-second wait. systemd may kill the
  monitor before the escalation finishes.
- These behaviours are covered by `tests/test_shutdown.py` (tier 3) and
  `tests/test_virtual_device.py` (tier 2). See ADR-0013.

## Implementation

As of commit `4adadd6`. All names are in `scripts/monitor.py` unless stated.

- **Rule 1.** `scripts/capture.py` sets SIGINT and SIGTERM to be ignored
  once ffmpeg has started, then waits for it. `AppContext.stop_ffmpeg()`
  sends SIGINT to ffmpeg.
- **Rule 2.** `stop_ffmpeg()` sets `_stopping_ffmpeg` first. While it is set,
  `_read_pipe()` keeps reading stdout and discards the data. `_log_stderr()`
  catches `LimitOverrunError` and reads 64 KiB chunks until it finds a
  newline.
- **Rule 3.** The limits are `AppContext._SIGINT_TIMEOUT` (45.0) and
  `_SIGKILL_TIMEOUT` (10.0). The stage reached is recorded as `sigint`,
  `sigkill` or `zombie` in the finalization progress that the page displays.
- **Rule 4.** `StreamBroadcaster.feed()` has the 2-second send timeout. The
  WebSocket server is created with `close_timeout=1`. `async_main()` waits
  for both servers under `asyncio.timeout(3.0)`, then cancels remaining tasks
  in up to three passes. `HTTPServer._handle()` calls
  `writer.transport.abort()` when a connection ends.
- **Monitor shutdown.** SIGINT and SIGTERM set an event in `async_main()`.
  During CAPTURING this calls `abort_capture()`: ffmpeg is stopped and the
  session file is kept, but nothing is extracted. During FINALIZING it
  cancels the finalization task.
- The generated systemd unit sets `KillSignal=SIGTERM` and
  `TimeoutStopSec=30` (ADR-0020).
- **Tests:** `TestStopFfmpeg` in `tests/test_meta.py` covers a clean exit,
  the SIGKILL fallback and the case where both limits expire (tier 1).
  `test_synthetic_exits_cleanly_after_sigterm` in
  `tests/test_virtual_device.py` (tier 2). `tests/test_shutdown.py` (tier 3).
- **Gaps:** the two already described above. An interactive Ctrl-C can reach
  ffmpeg twice (History), and the unit's stop timeout is shorter than the
  monitor's own wait (Consequences).
