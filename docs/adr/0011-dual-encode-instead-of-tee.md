# ADR-0011: Encode twice instead of using the tee muxer

- **Status:** Accepted
- **Date:** 2026-05-23
- **Recorded:** 2026-12-29, retroactively (see ADR-0000)
- **Sources:** commit `93800c8`; `DECISIONS.md` "Findings during
  implementation"; `scripts/capture_shared.py` (`build_monitor_cmd`);
  `tests/test_fmp4.py`

## Context

The monitor needs two outputs from one capture: the session file on disk
(ADR-0009) and the preview stream (ADR-0010). ffmpeg's tee muxer can write one
encoded stream to several outputs, which would need only one encode. That was
the original plan (ADR-0008).

It did not work. The tee muxer does not pass the encoder's parameter sets (the
HEVC VPS, SPS and PPS) to the outputs it feeds. In the preview stream, the box
that should carry them (`hvcC`) was 8 bytes long: a header and nothing else.
The browser cannot initialise its decoder from that, and rejects the stream.

## Decision

We will give ffmpeg two ordinary outputs, each with its own encoder instance
and the same encoder settings. One writes the session file. The other writes
the preview stream to the pipe.

## Consequences

- The preview stream is valid. With a direct output the encoder supplies its
  parameter sets when it starts, and the muxer writes them into `hvcC`.
- Every session uses two NVENC sessions. The T400 supports three at once, so
  one remains.
- GPU encode load is doubled.
- The preview and the session file are separate encodes of the same frames.
  They are not bit-identical.
- Because the two outputs are independent, the preview could later be given
  cheaper settings or a shorter keyframe interval without affecting the
  recording. That has not been done.
- `tests/test_fmp4.py` checks that a fragmented MP4 produced by ffmpeg has a
  non-empty `hvcC`, to catch a return of this problem. It uses a software
  encoder and needs no GPU.

## Implementation

As of commit `4adadd6`.

- `build_monitor_cmd()` in `scripts/capture_shared.py` builds one list of
  encode arguments and appends it twice, once before each output. The first
  output is the session file (ADR-0022). The second is the pipe (ADR-0010).
- In synthetic mode the list comes from `build_software_encode_args()`, and
  is likewise used twice.
- **Tests:** `TestBuildMonitorCmd` in `tests/test_capture_shared.py`
  (`test_no_tee_muxer`, `test_has_file_output`, `test_has_fmp4_pipe_output`,
  `test_dual_encode_args`). `test_hvcc_is_not_empty` in `tests/test_fmp4.py`.
- **Gaps:** `tests/test_fmp4.py` builds its own ffmpeg command with
  `libx265`. It does not run the command that `build_monitor_cmd()` produces,
  so it checks ffmpeg's muxer and not this project's command. The NVENC
  output is checked only by hand on the capture box.
