"""Shared logic for capture scripts (capture.py, monitor.py).

Contains signal probing, ffmpeg command building, output path generation,
and device/encoding constants. See DECISIONS.md § "Capture pipeline".
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

import magewell

# ---------------------------------------------------------------------------
# Defaults (from DECISIONS.md)
# ---------------------------------------------------------------------------

FALLBACK_WIDTH = 1920
FALLBACK_HEIGHT = 1080
FALLBACK_FPS = 60

VIDEO_DEVICE = "/dev/video0"
AUDIO_DEVICE = "hw:CARD=HDMI,DEV=0"

DEFAULT_OUTPUT_DIR = Path.home() / "Downloads"

# Synthetic mode: lavfi sources + software encoding for tests (no hardware/NVENC)
SYNTHETIC_SIGNAL: tuple[int, int, float, bool] = (320, 240, 30.0, False)


# ---------------------------------------------------------------------------
# Signal probe
# ---------------------------------------------------------------------------

def _name(value) -> str:
    return getattr(value, "name", str(value))


def signal_params(
    sig: magewell.Signal | None,
    audio: magewell.AudioSignal | None = None,
) -> tuple[int, int, float, bool]:
    """Return (width, height, fps, interlaced) for ffmpeg from a signal
    reading, or the 1080p60 fallback when there is no locked signal.

    Audio is always stereo on this hardware (Magewell USB, UAC 2ch limit).
    Prints detected signal info so the operator can verify before capture.
    Warns if compressed audio is detected (source changed away from LPCM).
    """
    if sig is None or not sig.locked:
        state = "unreadable" if sig is None else _name(sig.state)
        print(f"[probe] no locked signal (state={state}); using fallback",
              file=sys.stderr)
        return FALLBACK_WIDTH, FALLBACK_HEIGHT, FALLBACK_FPS, False

    print(f"[probe] detected: {sig}")
    print(f"  color={_name(sig.color_format)}  quant={_name(sig.quant_range)}  "
          f"sat={_name(sig.sat_range)}  frame={_name(sig.frame_type)}")

    if audio is None:
        print("  audio: (could not read)", file=sys.stderr)
    elif not audio.lpcm:
        print(f"  audio: WARNING: compressed bitstream detected ({audio}); "
              f"expected LPCM (check source audio settings).", file=sys.stderr)
    else:
        print(f"  audio: {audio}")

    return sig.width, sig.height, sig.fps, sig.interlaced


def probe_signal() -> tuple[int, int, float, bool]:
    """One-shot SDK probe → :func:`signal_params`.

    monitor.py holds the SDK channel open for its lifetime and probes through
    that handle instead; while it runs, this one-shot probe fails and falls
    back (see magewell.Channel).
    """
    try:
        sig = magewell.read_signal()
    except magewell.MWError as exc:
        print(f"[probe] SDK read failed ({exc}); using fallback", file=sys.stderr)
        return FALLBACK_WIDTH, FALLBACK_HEIGHT, FALLBACK_FPS, False

    audio = None
    if sig.locked:
        try:
            audio = magewell.read_audio_signal()
        except magewell.MWError:
            audio = None
    return signal_params(sig, audio)


# ---------------------------------------------------------------------------
# ffmpeg helpers
# ---------------------------------------------------------------------------

def fps_to_ffmpeg(fps: float) -> str:
    """Convert a float fps to the best ffmpeg -framerate string.

    Common NTSC rates map to exact ratios; others pass through as-is.
    """
    _RATIOS = {
        23.976: "24000/1001",
        29.97:  "30000/1001",
        59.94:  "60000/1001",
    }
    for ref, ratio in _RATIOS.items():
        if abs(fps - ref) < 0.01:
            return ratio
    if fps == int(fps):
        return str(int(fps))
    return f"{fps:.3f}"


def build_input_args(
    width: int, height: int, fps: float,
    video_device: str = VIDEO_DEVICE,
    audio_device: str = AUDIO_DEVICE,
) -> list[str]:
    """Build ffmpeg input arguments for V4L2 video + ALSA audio (LPCM stereo)."""
    fps_str = fps_to_ffmpeg(fps)
    cmd: list[str] = []

    # ---- video input ----
    cmd += [
        "-thread_queue_size", "1024",
        "-f", "v4l2",
        "-input_format", "yuyv422",
        "-video_size", f"{width}x{height}",
        "-framerate", fps_str,
        "-use_wallclock_as_timestamps", "1",
        "-i", video_device,
    ]

    # ---- audio input (direct ALSA — not PipeWire) ----
    # NOTE: do NOT use -use_wallclock_as_timestamps here. ALSA provides
    # accurate timestamps from the hardware sample counter; overriding with
    # wall clock causes mis-timestamped bursts that aresample=async turns
    # into silence gaps (audio plays a few samples then drops out).
    cmd += [
        "-thread_queue_size", "1024",
        "-f", "alsa",
        "-ac", "2",
        "-ar", "48000",
        "-i", audio_device,
    ]

    return cmd


def build_lavfi_input_args(
    width: int, height: int, fps: float, duration: float = 3600.0,
) -> list[str]:
    """Build ffmpeg lavfi input args: synthetic video + sine audio (no hardware)."""
    fps_str = fps_to_ffmpeg(fps)
    d = round(duration)
    return [
        "-f", "lavfi", "-i", f"testsrc2=s={width}x{height}:r={fps_str}:d={d}",
        "-f", "lavfi", "-i", f"sine=f=440:r=48000:d={d}",
    ]


def _software_video_encode_args(fps: float) -> list[str]:
    gop = round(fps)
    return ["-c:v", "libx264", "-preset", "ultrafast", "-g", str(gop)]


def build_software_encode_args(fps: float) -> list[str]:
    """Build encode args for synthetic mode: libx264 + AAC (no NVENC required)."""
    cmd = _software_video_encode_args(fps)
    cmd += ["-c:a", "aac", "-b:a", "64k", "-af", "aresample=async=1000"]
    cmd += ["-map", "0:v", "-map", "1:a"]
    return cmd


def _video_encode_args(fps: float) -> list[str]:
    gop = round(fps)  # 1-second keyframe interval; limits stream-copy extraction offset to ≤1 s
    return [
        "-c:v", "hevc_nvenc",
        "-preset", "p6",
        "-rc", "vbr",
        "-cq", "22",
        "-b:v", "0",
        "-maxrate", "80M",
        "-bufsize", "160M",
        "-profile:v", "main10",
        "-pix_fmt", "nv12",
        "-tag:v", "hvc1",
        "-spatial-aq", "1",
        "-g", str(gop),
    ]


def build_encode_args(fps: float) -> list[str]:
    """Build ffmpeg encode arguments (HEVC NVENC + AAC) for stereo audio."""
    cmd = _video_encode_args(fps)
    cmd += ["-c:a", "aac", "-b:a", "192k", "-af", "aresample=async=1000"]
    cmd += ["-map", "0:v", "-map", "1:a"]
    return cmd


# ---------------------------------------------------------------------------
# ffmpeg command builders
# ---------------------------------------------------------------------------

def build_capture_cmd(
    width: int,
    height: int,
    fps: float,
    interlaced: bool,
    output: Path,
    duration: float | None = None,
    video_device: str = VIDEO_DEVICE,
    audio_device: str = AUDIO_DEVICE,
) -> list[str]:
    """Build ffmpeg argv for a simple one-shot capture to file."""
    cmd: list[str] = ["ffmpeg", "-hide_banner"]
    cmd += build_input_args(width, height, fps, video_device, audio_device)

    if duration is not None:
        cmd += ["-t", str(duration)]

    cmd += build_encode_args(fps)
    cmd += ["-movflags", "+faststart", str(output)]
    return cmd


def build_monitor_cmd(
    width: int,
    height: int,
    fps: float,
    interlaced: bool,
    output: Path,
    pipe_fd: int | str = "pipe:1",
    video_device: str = VIDEO_DEVICE,
    audio_device: str = AUDIO_DEVICE,
    synthetic: bool = False,
) -> list[str]:
    """Build ffmpeg argv for continuous capture with dual output.

    Two separate encode+mux paths (the tee muxer doesn't forward codec
    extradata, producing an empty hvcC that MSE rejects):
      1. Fragmented MP4 file (session recording) — frag_keyframe+empty_moov so
         the file is always valid/extractable even if ffmpeg is SIGKILL'd in
         V4L2 D-state.  The initial moov box is written immediately at byte 0;
         each keyframe flushes a self-contained moof/mdat pair to disk.
         global_sidx writes a byte-range index at the end on clean exit so
         browsers can seek within the session file; absent on SIGKILL.
      2. Fragmented MP4 to pipe for WebSocket+MSE preview

    Uses two NVENC sessions (T400 supports 3 concurrent).
    Pass synthetic=True to use lavfi sources + libx264 (no hardware/NVENC).
    """
    cmd: list[str] = ["ffmpeg", "-hide_banner"]
    cmd += _monitor_input_args(width, height, fps, video_device, audio_device, synthetic)

    encode = build_software_encode_args(fps) if synthetic else build_encode_args(fps)
    cmd += encode
    cmd += [
        "-movflags", "+frag_keyframe+empty_moov+default_base_moof+global_sidx",
        str(output),
    ]
    cmd += _preview_output_args(encode, pipe_fd)
    return cmd


def build_preview_cmd(
    width: int,
    height: int,
    fps: float,
    interlaced: bool,
    pipe_fd: int | str = "pipe:1",
    video_device: str = VIDEO_DEVICE,
    audio_device: str = AUDIO_DEVICE,
    synthetic: bool = False,
) -> list[str]:
    """Build ffmpeg argv for monitor mode: the preview output of
    :func:`build_monitor_cmd` on its own — one encode to the fMP4 pipe, no
    session file, one NVENC session."""
    cmd: list[str] = ["ffmpeg", "-hide_banner"]
    cmd += _monitor_input_args(width, height, fps, video_device, audio_device, synthetic)
    encode = build_software_encode_args(fps) if synthetic else build_encode_args(fps)
    cmd += _preview_output_args(encode, pipe_fd)
    return cmd


def _monitor_input_args(
    width: int, height: int, fps: float,
    video_device: str, audio_device: str, synthetic: bool,
) -> list[str]:
    if synthetic:
        return build_lavfi_input_args(width, height, fps)
    return build_input_args(width, height, fps, video_device, audio_device)


def _preview_output_args(encode: list[str], pipe_fd: int | str) -> list[str]:
    """Fragmented MP4 to a pipe: init segment (ftyp+moov) then one moof+mdat
    per keyframe — the structure preview_stream.StreamBroadcaster expects."""
    return encode + [
        "-movflags", "+frag_keyframe+empty_moov+default_base_moof",
        "-f", "mp4", str(pipe_fd),
    ]


def build_extract_cmd(
    source: Path,
    start: float,
    end: float,
    output: Path,
) -> list[str]:
    """Build ffmpeg argv for stream-copy extraction of a segment.

    -ss is placed BEFORE -i (input-mode seeking).  For a muxed MP4, ffmpeg
    seeks the whole file to the keyframe at or before start; both audio and
    video depart from that same keyframe → perfect A/V sync.  The clip has a
    brief pre-roll (≤ one GOP, ≤ 1 s) before the mark-in point.

    Output-mode seeking (-ss after -i) was tested and rejected: it starts audio
    at the exact mark-in but video at the first keyframe AT OR AFTER mark-in
    (up to 1 s later with a 1-s GOP), producing a persistent audio-ahead-of-
    video offset for the full clip duration.

    `-avoid_negative_ts make_zero` shifts all timestamps so the earliest
    packet lands at PTS=0. Without it, input-mode seeking produces a file
    with large absolute PTSes (~30 s) whose edit list modern browsers honour
    but VLC / QuickTime on macOS sometimes misapply, producing a small but
    visible sync offset only outside the browser.

    A small pad (0.15 s) is added to the end to avoid dropping the last audio
    packet when the cut falls on a packet boundary.

    No `-movflags +faststart`: faststart remuxes the whole file a second time
    to move moov to the front, which adds 30-60 s of wall-clock time for large
    recordings.  Modern browsers handle moov-at-end via HTTP Range requests
    (they fetch the last few bytes to read moov, then seek within the file
    normally), so the trade-off is not worth it for local playback.
    """
    return [
        "ffmpeg", "-hide_banner",
        "-ss", f"{start:.3f}",
        "-i", str(source),
        "-to", f"{end + 0.15:.3f}",
        "-c", "copy",
        "-avoid_negative_ts", "make_zero",
        str(output),
    ]


# ---------------------------------------------------------------------------
# Output path
# ---------------------------------------------------------------------------

def make_output_path(output_dir: Path, prefix: str = "capture") -> Path:
    """Generate a timestamped output filename like: capture_20260521_143022.mp4"""
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    return output_dir / f"{prefix}_{ts}.mp4"


def make_recording_path(session_file: Path, segment_index: int, start_seconds: float) -> Path:
    """Derive a recording filename from its session, e.g.:
    session_20260617_104429_1_starting_2m30s.mp4
    Leading zero components (hours, then minutes) are omitted.
    """
    total = int(start_seconds)
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    parts = []
    if h:
        parts.append(f"{h}h")
    if m:
        parts.append(f"{m}m")
    parts.append(f"{s}s")
    return session_file.parent / f"{session_file.stem}_{segment_index}_starting_{''.join(parts)}.mp4"
