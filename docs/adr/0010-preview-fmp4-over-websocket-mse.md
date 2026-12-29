# ADR-0010: Deliver the live preview as fragmented MP4 over a WebSocket

- **Status:** Accepted
- **Date:** 2026-05-23
- **Recorded:** 2026-12-29, retroactively (see ADR-0000)
- **Sources:** commits `93800c8`, `7181829`; `DECISIONS.md` "Architecture",
  "Findings during implementation" and "Why this design";
  `scripts/web/index.html`

## Context

The operator needs to see the captured picture in a web browser, with nothing
to install, and with little enough delay to mark cut points in fast-cut
content. The stream is HEVC (ADR-0007).

Three alternatives were considered and rejected:

| Alternative | Why it was rejected |
|---|---|
| HLS (ADR-0008) | Six seconds or more of delay from segment buffering and playlist polling. |
| RTSP | About half a second of delay, but browsers cannot play it. It would need VLC. |
| PyAV or other libav bindings | More complexity than this pipeline needs. |

## Decision

We will have ffmpeg write a second output, a fragmented MP4 stream, to a pipe.
The monitor process reads the pipe and sends each chunk to every connected
browser over a WebSocket. In the browser, JavaScript appends the chunks to a
`<video>` element through Media Source Extensions (MSE), the browser API for
feeding media data to a player from script.

The stream is produced with the muxer flags
`+frag_keyframe+empty_moov+default_base_moof`. A fragment is emitted at each
keyframe.

The server keeps the first chunk of the stream (the initialisation segment) and
sends it first to any browser that connects later, so playback can start
mid-session.

Safari is the primary target browser.

## Consequences

- Preview delay is about one keyframe interval plus network and decode time.
  It was about 3 seconds with the original 2-second interval. The interval is
  now 1 second (ADR-0017).
- The `empty_moov` flag is required. Without it ffmpeg writes an ordinary MP4
  header that MSE rejects.
- The codec string given to MSE must match how the stream is tagged, or
  decoding fails silently. The stream was tagged `hev1` at first and `hvc1`
  since 2026-06-17 (ADR-0007). The page tries `hvc1.2.4.L120.B0` first and
  then several `hev1` forms.
- HEVC through MSE is unreliable in Firefox.
- Browsers only autoplay muted video, so the preview starts muted and the page
  has an Unmute button.
- A browser that stops reading cannot hold up the others: each send has a
  2-second timeout.
- The preview needs its own encode (ADR-0011).
- The WebSocket has no authentication (ADR-0021).

## Implementation

As of commit `4adadd6`.

- The second output of `build_monitor_cmd()` in `scripts/capture_shared.py`
  is `-movflags +frag_keyframe+empty_moov+default_base_moof -f mp4 pipe:1`.
- In `scripts/monitor.py`, `AppContext._read_pipe()` reads ffmpeg's stdout in
  chunks of up to 64 KiB and passes each one to `StreamBroadcaster.feed()`.
  `feed()` sends the chunk to every client with a 2-second timeout and drops
  a client whose send fails.
- The WebSocket server is `websockets.asyncio.server.serve`, on the HTTP port
  plus `WS_PORT_OFFSET`. `ws_handler()` in `async_main()` registers and
  removes clients.
- The first chunk passed to `feed()` is kept in
  `StreamBroadcaster._init_segment`. `add_client()` sends it to each new
  client.
- `scripts/web/index.html` uses `ManagedMediaSource` where it exists (iOS 17
  and later) and `MediaSource` otherwise. It picks the first supported entry
  from four codec strings, queues chunks into one `SourceBuffer`, trims the
  buffer to its last 5 seconds once it holds more than 10, jumps to 0.3
  seconds behind the newest data when playback falls more than 2 seconds
  behind, and reconnects 2 seconds after the socket drops.
- **Tests:** `tests/test_websocket.py` covers connecting, receiving a
  broadcast and multiple clients. `tests/test_fmp4.py` checks the structure
  of a fragmented MP4 made by ffmpeg. No automated test plays the stream in a
  browser.
- **Gaps:**
  - The initialisation segment is whatever the first read returned. Nothing
    checks that it holds the complete `ftyp` and `moov` boxes.
  - `_init_segment` is set once per process and never cleared: the
    broadcaster is created in `AppContext.__init__()` and `_reset_capture()`
    does not touch it. From the second session onwards, a browser that
    connects after capture has started is sent the first session's
    initialisation segment. That is only correct while the source format
    stays the same from one session to the next.
