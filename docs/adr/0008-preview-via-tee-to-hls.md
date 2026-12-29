# ADR-0008: Preview through an ffmpeg tee to HLS

- **Status:** Superseded by ADR-0010 and ADR-0011
- **Date:** 2026-05-21
- **Recorded:** 2026-12-29, retroactively (see ADR-0000)
- **Sources:** `DECISIONS.md` at commit `c199b5a` ("Capture pipeline" and
  "Phased plan"); commit `93800c8`

## Context

Phase 1 of the project produced a script that records to a file and nothing
else. The plan for Phase 2 was a "streaming monitor", so that someone on the
local network could watch what was being captured.

Encoding once and writing the result to two places looked like the efficient
design, because the GPU supports only a few concurrent encodes.

## Decision

This is the decision as it was recorded on 2026-05-21. It was never
implemented.

We will keep a single NVENC encode. ffmpeg's tee muxer will write that one
encoded stream to two places: the recording file, and an HLS stream (a playlist
plus short segment files) in `/dev/shm/capture_monitor`. A separate Python
`http.server` process on port 8090 will serve the HLS files. A firewall will
limit access to the LAN.

## Consequences

Two days later, while building the monitor, both halves of this plan were
dropped:

- HLS adds six seconds or more of delay, because players buffer whole segments
  and poll the playlist. That is too slow for marking cut points in fast-cut
  content. ADR-0010 replaced HLS with fragmented MP4 over a WebSocket.
- The tee muxer does not pass the encoder's parameter sets to its outputs, so
  the stream it produced could not be played in the browser. ADR-0011 replaced
  it with two separate encodes.
- The separate `http.server` process became part of a single monitor process
  (ADR-0012).

One trace of this plan remains: port 8090 is still the development port.

## Implementation

Not implemented. No tee muxer, HLS output or separate `http.server` process
was ever committed. `tests/test_capture_shared.py` has a test,
`test_no_tee_muxer`, that asserts the monitor command does not use the tee
muxer. The only code trace of this plan at commit `4adadd6` is
`DEFAULT_PORT = 8090` in `scripts/monitor.py`.
