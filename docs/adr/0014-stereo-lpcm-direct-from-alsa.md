# ADR-0014: Capture stereo LPCM audio directly from ALSA

- **Status:** Accepted
- **Date:** 2026-06-15
- **Recorded:** 2026-12-29, retroactively (see ADR-0000)
- **Sources:** commits `c199b5a`, `a843f02`; `DECISIONS.md` "Audio: USB
  hardware delivers stereo only" and "ALSA timestamps"

## Context

The Magewell device presents audio to the host as a USB audio device with a
fixed format: 2 channels, 16-bit, 48 kHz. Three things about it are easy to get
wrong.

**The device accepts more channels than it delivers.** Its EDID tells the
source it can receive 8-channel audio, and the HDMI receiver inside it can.
The SDK reports the channel count of the HDMI signal, for example 6 for 5.1.
The USB path to the host still carries only 2 channels.

**Compressed audio arrives disguised.** If the source sends AC-3 or a similar
bitstream instead of uncompressed LPCM, the host receives the bitstream bytes
as if they were PCM samples. ffmpeg's ALSA input then records noise.

**PipeWire is running on the capture box** and sometimes contends for the
device.

Support for multichannel audio (an E-AC-3 track plus a stereo downmix) and for
compressed bitstreams (`arecord` writing to a FIFO read by ffmpeg's `spdif`
demuxer) was built and then removed.

## Decision

We will capture one stereo track straight from the ALSA hardware device
(`hw:CARD=HDMI,DEV=0`, 2 channels, 48 kHz), bypassing PipeWire. We will encode
it as AAC at 192 kbps with the filter `aresample=async=1000`, which corrects
small timing drift.

We will not set `-use_wallclock_as_timestamps` on the audio input. It is set on
the video input only.

We will not handle multichannel or compressed audio. The signal probe prints a
warning if the source is not sending LPCM.

## Consequences

- Surround sound is lost. This is a hardware limit of the USB device. A PCIe
  capture card would be needed to keep it. The recipe for restoring the
  multichannel code is at the end of this record.
- The source must output LPCM. The Apple TV does, given the device's EDID. If
  a source sends compressed audio, the recording has noise for audio and the
  only notice is the probe's warning.
- The SDK's channel count must never be used to set ffmpeg's channel count.
- Wall-clock timestamps on the ALSA input were tried and corrupted the audio:
  a few samples played every 200 ms or so, with silence between. ALSA's own
  timestamps come from the hardware sample counter and are accurate.
- The removed `spdif` path had worse audio-video sync than direct ALSA,
  because that demuxer counts bytes from zero instead of using hardware
  timestamps.
- PipeWire occasionally causes ALSA buffer overruns during capture. The
  resample filter absorbs them without audible effect. If they become
  frequent, PipeWire's hold on the device can be suspended, or PipeWire
  removed from the box.

## Restoring multichannel audio

The multichannel code was removed before it was ever committed, so this recipe
is its only record. It applies to a PCIe capture card (for example a Magewell
Pro Capture HDMI 4K Plus), where ALSA delivers as many channels as the SDK
reports. It must not be used with the USB device.

1. `probe_signal()` also returns the channel count:
   `audio_channels = max(2, audio.num_channels)`.
2. `build_input_args()` takes `audio_channels` and passes it as `-ac` in place
   of the fixed `2`.
3. A filter graph splits the audio input into one multichannel branch and N
   stereo downmixes:

   ```python
   def _mc_filter_complex(n_stereo_copies):
       n = n_stereo_copies + 1
       splits = "".join(f"[a{i}]" for i in range(n))
       chains = [f"[1:a]asplit={n}{splits}"]
       chains.append("[a0]aresample=async=1000[mc]")
       stereo_labels = []
       for i in range(1, n):
           sl = f"[s{i-1}]"
           stereo_labels.append(sl)
           chains.append(
               f"[a{i}]aresample=async=1000,aformat=channel_layouts=stereo{sl}")
       return ";".join(chains), "[mc]", stereo_labels
   ```

4. The multichannel track is E-AC-3 at `max(640, audio_channels * 128)` kbps.
5. The command builders branch on `audio_channels > 2`. `build_capture_cmd()`
   uses one stereo copy: an E-AC-3 track and an AAC stereo track.
   `build_monitor_cmd()` uses two: E-AC-3 and AAC stereo for the session file,
   and AAC stereo for the preview.

   ```python
   if audio_channels > 2:
       fc, mc, (s0,) = _mc_filter_complex(1)       # capture
       fc, mc, (s0, s1) = _mc_filter_complex(2)    # monitor
       cmd += ["-filter_complex", fc]
       cmd += ["-c:a:0", "eac3", "-b:a:0", f"{max(640, audio_channels * 128)}k",
               "-c:a:1", "aac", "-b:a:1", "192k"]
       cmd += ["-map", "0:v", "-map", mc, "-map", s0]
   else:
       cmd += build_encode_args(fps)               # single AAC track
   ```

**Compressed bitstreams.** The removed path for AC-3, E-AC-3 and TrueHD
started `arecord` writing raw bytes to a named FIFO, and had ffmpeg read the
FIFO with `-f spdif`, which decodes the IEC 61937 framing. `arecord` needs the
carrier format of the bitstream: 2 channels at 48 kHz for AC-3, 2 channels at
192 kHz for E-AC-3, and 8 channels at 192 kHz for TrueHD. The SDK's
`AudioSignal.sample_rate` and `num_channels` supply these.

## Implementation

As of commit `4adadd6`.

- `build_input_args()` in `scripts/capture_shared.py` adds the audio input as
  `-f alsa -ac 2 -ar 48000 -i <device>`. Both inputs get
  `-thread_queue_size 1024`. Only the V4L2 input gets
  `-use_wallclock_as_timestamps 1`.
- The device is the constant `AUDIO_DEVICE`, `hw:CARD=HDMI,DEV=0`. The
  command builders take an `audio_device` argument, but neither script has a
  command-line flag for it.
- `build_encode_args()` adds `-c:a aac -b:a 192k -af aresample=async=1000`
  and maps the audio from the second input.
- `probe_signal()` calls `magewell.read_audio_signal()` and prints the
  warning to stderr when its `lpcm` field is false. The capture goes ahead.
- **Tests:** `test_no_wallclock_on_audio` and `test_wallclock_on_video` in
  `tests/test_capture_shared.py`.
- **Gaps:** the compressed-audio warning goes to stderr only. It is not added
  to the session's warnings (ADR-0016), so the web UI does not show it.
