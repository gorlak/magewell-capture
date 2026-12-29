# ADR-0007: Encode HEVC Main 10 with NVENC at constant quality

- **Status:** Accepted
- **Date:** 2026-05-21
- **Recorded:** 2026-12-29, retroactively (see ADR-0000)
- **Sources:** commits `c199b5a`, `d026a97`, `7181829`, `1e39411`, `5a814fa`;
  `DECISIONS.md` "Capture pipeline" and "Capture test results";
  `scripts/capture_shared.py`

## Context

Recordings are for archival, so quality matters more than file size, but the
encode must keep up with 1080p at up to 60 fps in real time. The capture box
has an NVIDIA T400, a low-power card with the NVENC hardware encoder. The
device delivers 8-bit YUYV 4:2:2 frames (ADR-0001).

When the decision was made the box ran Debian 13 (LMDE 7) with kernel 6.12,
NVIDIA driver 595.71.05 and Debian's ffmpeg 7.1.4, which includes NVENC.

The first test used H.264. It produced about 25 Mbps at 0.97 times real time.

## Decision

We will encode video with ffmpeg's `hevc_nvenc` encoder using these settings:

| Setting | Value | Reason |
|---|---|---|
| Codec | HEVC | About 20% lower bitrate than H.264 at equivalent quality. |
| Profile | Main 10 | A superset of Main with wide decoder support. Chosen for extra encoder precision even with 8-bit input. |
| Rate control | Constant-quality VBR (`-rc vbr -cq N -b:v 0`) | Bitrate follows content complexity. |
| Ceiling | `-maxrate 80M -bufsize 160M` | Bounds the worst case. |
| Preset | `p6` | Runs at real time on the T400 (see Consequences). The history gives no other reason. |
| Adaptive quantization | Spatial only | Temporal AQ makes `hevc_nvenc` fail at start-up on the T400. |
| Pixel format | `nv12` | NVENC needs 4:2:0, so the 4:2:2 input is converted. |
| Sample entry tag | `hvc1` | Required for playback on iOS (see History). |

Audio is covered by ADR-0014.

## History

- 2026-05-21: first version, with `-cq 21` and a keyframe every 2 seconds.
- 2026-06-16: keyframe interval reduced to 1 second (ADR-0017).
- 2026-06-17: `-tag:v hvc1` added. ffmpeg 7.1 tags HEVC in MP4 as `hev1` by
  default, and the native video player on iOS refuses such files with a decode
  error. Extracted recordings inherit the tag because they are stream copies.
- 2026-06-18: `-cq 24`.
- 2026-06-19: `-cq 22`, the value at commit `4adadd6`. The two commits that
  changed the quality value give no reason.

## Consequences

- Measured on the T400 at `-cq 21`: 1080p59.94 encodes at about 20 Mbps, or
  about 10 GB per hour, at 0.999 times real time. The figure comes from a
  60-second test on 2026-05-21 that produced 167.1 MB.
- The disk-space estimate in the UI assumes 20 Mbps. It has not been
  re-measured at `-cq 22`. An item in `TODO.md` ("Evaluate bitrate") covers
  this.
- The pipeline requires an NVIDIA GPU and an ffmpeg build with NVENC.
- Converting 4:2:2 to 4:2:0 discards half the vertical chroma resolution.
- The settings are constants in `capture_shared.py`. There are no command-line
  flags for them.

## Implementation

As of commit `4adadd6`.

- `_video_encode_args(fps)` in `scripts/capture_shared.py` returns the video
  arguments in the table above as literals, with `-cq 22` and `-g` set to
  `round(fps)`.
- `build_encode_args(fps)` adds the audio arguments (ADR-0014) and the stream
  mapping. `build_capture_cmd()` uses it once and `build_monitor_cmd()` uses
  it twice (ADR-0011).
- `_HEVC_BYTES_PER_HOUR` in `scripts/monitor.py` is the 10 GB per hour figure
  behind the low-disk warning.
- The codec strings the browser tries are in `scripts/web/index.html`
  (ADR-0010).
- **Tests:** `TestBuildCaptureCmd` in `tests/test_capture_shared.py` asserts
  the encoder, the profile, the adaptive-quantization flags and the keyframe
  interval (`test_uses_hevc_nvenc`, `test_uses_main10_profile`,
  `test_no_temporal_aq`, `test_has_spatial_aq`, `test_gop_is_one_second`). A
  real NVENC encode happens only in tier 3 (ADR-0013).
- **Gaps:** no test asserts the quality value, the rate ceiling, the pixel
  format or the `hvc1` tag. The comment on `_HEVC_BYTES_PER_HOUR` still says
  CQ21.
