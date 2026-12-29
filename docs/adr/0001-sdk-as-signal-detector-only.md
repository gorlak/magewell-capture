# ADR-0001: Use the Magewell SDK only to detect the input signal

- **Status:** Accepted
- **Date:** 2026-05-21
- **Recorded:** 2026-12-29, retroactively (see ADR-0000)
- **Sources:** commits `d06f8a3`, `c199b5a`; `DECISIONS.md` "Device reality" and
  "Architecture decisions" §1

## Context

The appliance should capture at the source's real resolution, frame rate and
interlacing. About 99% of use is an Apple TV (1080p, possibly 50 Hz). The rest
is occasional VHS or DVD archival, which is standard definition, interlaced,
and possibly PAL.

The original design brief assumed the capture device would report the source
format through V4L2 "DV timings" and deliver NV12 frames. Investigation on the
capture box showed that the Magewell USB Capture HDMI Gen2 behaves differently:

- It is a UVC (USB video class) device. The DV timings query fails with
  "Inappropriate ioctl".
- It is a scaler. It advertises a fixed list of output sizes from 640×360 to
  2048×1080 and scales the input to whichever one is requested. The V4L2
  format list therefore says nothing about the true input.
- It delivers YUYV 4:2:2 only.
- The true input signal (resolution, rate, interlacing, lock state) is exposed
  only through a proprietary UVC extension, which Magewell's MWCapture SDK
  reads.
- Its frame rates are 60, 59.94, 50, 30, 29.97, 25 and 15. There is no 24 or
  23.976.
- On the appliance it runs at USB 3.0 speed from a rear port on the Intel
  xHCI controller. `/dev/video0` is the capture node and `/dev/video1` carries
  UVC metadata. A 1080p source passes through unscaled.

## Decision

We will read the input signal with the MWCapture SDK immediately before each
capture, and use the result only to choose the capture size and frame rate
passed to ffmpeg. All capture and encoding stays in ffmpeg.

The probe opens the device channel, reads the video signal status, and closes
the channel before ffmpeg opens the device. If the SDK reports a locked signal,
we use its width, height, frame rate and interlace flag. If the SDK call fails
or the signal is not locked, we fall back to 1920×1080 at 60 fps.

This split between an SDK probe and an ffmpeg pipeline follows
ReproNim/reprostim, an existing Linux pipeline for Magewell devices.

## Consequences

- ffmpeg is the only component that handles video and audio data. The SDK
  surface the project depends on stays small (ADR-0002).
- The native library (ADR-0003, ADR-0004) and the device permissions
  (ADR-0006) are needed only for the probe. Without them capture still runs,
  at the fallback format. For a source that is not 1080p60 that is wrong, and
  the only notice is a line on stderr.
- The probe runs once, at the start of a capture. A signal change during a
  capture is not detected.
- The probe and ffmpeg use the device one after the other, never together, so
  they do not conflict.
- Native 24p cannot be captured with this hardware. The workaround is to leave
  the Apple TV's "Match Frame Rate" setting off so that it outputs a constant
  60 fps.
- The interlace flag is detected and passed to the command builders, but
  nothing acts on it yet. Whether to deinterlace standard-definition archival
  captures is still an open question.

## Implementation

As of commit `4adadd6`.

- `probe_signal()` in `scripts/capture_shared.py` calls
  `magewell.read_signal()` and returns `(width, height, fps, interlaced)`.
  The fallback values are the constants `FALLBACK_WIDTH`, `FALLBACK_HEIGHT`
  and `FALLBACK_FPS` in the same file.
- `read_signal()` in `_sdk.py` computes the frame rate as 10,000,000 divided
  by the SDK's `dwFrameDuration` field.
- `probe_signal()` is called from `main()` in `scripts/capture.py` and from
  `AppContext.start_ffmpeg()` in `scripts/monitor.py`, in both cases just
  before the ffmpeg command is built.
- Every `magewell.read_*` call initialises the SDK, opens the channel, reads,
  and closes again (`_Instance` and `_open_channel` in `_sdk.py`). When the
  signal is locked the probe makes two such calls, one for video and one for
  audio (ADR-0014). Both have returned before ffmpeg starts.
- The result is passed to `build_capture_cmd()` or `build_monitor_cmd()` and
  written to the session's metadata file (ADR-0016). Both builders accept the
  `interlaced` argument and ignore it.
- Synthetic mode (ADR-0013) skips the probe and uses `SYNTHETIC_SIGNAL`,
  which is 320×240 at 30 fps.
- **Tests:** the SDK calls are covered by the device tests in
  `packages/magewell/tests/test_sdk.py`, which run only with a device
  attached.
- **Gaps:** `probe_signal()` itself has no test, including its fallback path.
