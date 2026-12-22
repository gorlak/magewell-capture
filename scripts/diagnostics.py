"""Live signal diagnostics for monitor.py.

Two independent views of "what is the capture card receiving?":

* :class:`SignalPoller` — the input as the Magewell reports it over the SDK:
  lock state, timing, HDMI vs DVI, link encryption, pixel encoding, VIC, and
  audio format. Works whether or not ffmpeg is running.
* :class:`StreamAnalyzer` — what is actually *in* the picture: every couple
  of seconds the newest preview fragment is decoded to measure brightness and
  audio level and to produce a JPEG still. The still does not depend on the
  browser's HEVC/MSE support, so it also tells "the input is black" apart
  from "the preview player is broken".

See DECISIONS.md § "Signal diagnostics".
"""
from __future__ import annotations

import asyncio
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Callable

import magewell

from preview_stream import StreamBroadcaster

# 8-bit limited-range black is Y=16; allow a little encoder noise.
BLACK_Y_MAX = 24
# AAC-decoded digital silence measures -91 dB in volumedetect.
SILENT_DB = -80.0


def _name(value) -> str:
    return getattr(value, "name", str(value))


def _age(t: float | None) -> float | None:
    return round(time.monotonic() - t, 1) if t is not None else None


# ---------------------------------------------------------------------------
# SDK poller
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SignalReading:
    signal: magewell.Signal
    input: magewell.InputStatus | None
    audio: magewell.AudioSignal | None


def signal_reading_dict(r: SignalReading) -> dict:
    sig = r.signal
    video: dict = {"state": _name(sig.state), "locked": sig.locked}
    if sig.locked:
        video.update({
            "width": sig.width, "height": sig.height, "fps": sig.fps,
            "interlaced": sig.interlaced,
            "color": _name(sig.color_format), "quant": _name(sig.quant_range),
        })

    link: dict | None = None
    if r.input is not None:
        inp = r.input
        link = {"valid": inp.valid, "type": _name(inp.input_type)}
        if inp.is_hdmi:
            link.update({
                "hdmi_mode": inp.hdmi_mode,
                "encrypted": inp.link_encrypted,
                "bit_depth": inp.bit_depth,
                "pixel_encoding": _name(inp.pixel_encoding),
                "vic": inp.vic,
            })

    audio: dict | None = None
    if r.audio is not None:
        a = r.audio
        audio = {"present": a.sample_rate > 0}
        if a.sample_rate:
            audio.update({
                "lpcm": a.lpcm, "sample_rate": a.sample_rate,
                "bits": a.bits_per_sample, "channels": a.num_channels,
            })

    return {"video": video, "link": link, "audio": audio}


class SignalPoller:
    """Polls the device once a second through one held SDK channel.

    The monitor owns the SDK for its whole lifetime: holding the channel open
    avoids the HID re-bind churn of open/close per poll, at the cost that other
    processes cannot query the device while the monitor runs (their queries
    fail with MW_FAILED; see magewell.Channel). External tools should read
    ``GET /api/signal`` instead.

    Every SDK call runs on one dedicated thread, so the event loop never
    blocks and the (not thread-safe) channel is only touched from one thread.
    """

    INTERVAL = 1.0
    RETRY_MIN = 2.0
    RETRY_MAX = 30.0

    def __init__(self, channel_factory: Callable[[], Any] = magewell.Channel) -> None:
        self._factory = channel_factory
        self._channel: Any = None
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="magewell-sdk")
        self._task: asyncio.Task | None = None
        self.reading: SignalReading | None = None
        self.error: str | None = None
        self.updated_at: float | None = None

    # ---- lifecycle ----

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(self._executor, self._close_blocking)
        self._executor.shutdown(wait=False)

    async def _run(self) -> None:
        delay = self.RETRY_MIN
        while True:
            if await self.poll_once() is None:
                await asyncio.sleep(delay)
                delay = min(delay * 2, self.RETRY_MAX)
            else:
                delay = self.RETRY_MIN
                await asyncio.sleep(self.INTERVAL)

    # ---- polling ----

    async def poll_once(self) -> SignalReading | None:
        """Take one reading now (also used to probe before starting ffmpeg)."""
        loop = asyncio.get_running_loop()
        try:
            reading = await loop.run_in_executor(self._executor, self._read_blocking)
        except Exception as exc:
            message = str(exc) or type(exc).__name__
            if message != self.error:
                print(f"[signal] SDK unavailable: {message}", file=sys.stderr)
            self.error = message
            self.reading = None
            self.updated_at = time.monotonic()
            await loop.run_in_executor(self._executor, self._close_blocking)
            return None
        if self.error:
            print("[signal] SDK reading again", file=sys.stderr)
        self.reading = reading
        self.error = None
        self.updated_at = time.monotonic()
        return reading

    def _read_blocking(self) -> SignalReading:
        if self._channel is None:
            channel = self._factory()
            channel.open()
            self._channel = channel
        ch = self._channel
        sig = ch.signal()
        try:
            inp = ch.input_status()
        except magewell.MWError:
            inp = None
        try:
            audio = ch.audio_signal()
        except magewell.MWError:
            audio = None
        return SignalReading(sig, inp, audio)

    def _close_blocking(self) -> None:
        if self._channel is not None:
            try:
                self._channel.close()
            except Exception:
                pass
            self._channel = None

    def status_dict(self) -> dict:
        d: dict = {"source": "sdk", "error": self.error, "age_s": _age(self.updated_at)}
        if self.reading is not None:
            d.update(signal_reading_dict(self.reading))
        return d


# ---------------------------------------------------------------------------
# Stream analyzer
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class FragmentAnalysis:
    y_min: float | None
    y_max: float | None
    y_avg: float | None
    audio_peak_db: float | None   # None: no audio track in the stream
    jpeg: bytes | None

    @property
    def black(self) -> bool:
        return self.y_max is not None and self.y_max <= BLACK_Y_MAX

    @property
    def silent(self) -> bool:
        return self.audio_peak_db is not None and self.audio_peak_db <= SILENT_DB


_STAT_RE = re.compile(r"lavfi\.signalstats\.(YMIN|YMAX|YAVG)=([0-9.]+)")
_PEAK_RE = re.compile(r"max_volume:\s*(-?(?:[0-9.]+|inf))\s*dB")


def parse_analysis_log(log: str) -> tuple[dict[str, float], float | None]:
    """Extract the first frame's signalstats and the volumedetect peak."""
    stats: dict[str, float] = {}
    for key, value in _STAT_RE.findall(log):
        stats.setdefault(key, float(value))
    peak = None
    m = _PEAK_RE.search(log)
    if m:
        peak = float(m.group(1))
    return stats, peak


def build_analysis_cmd(thumb_width: int = 480) -> list[str]:
    """ffmpeg argv: read init+fragment on stdin; JPEG of the first frame to
    stdout; per-frame brightness stats and the audio peak to stderr."""
    return [
        "ffmpeg", "-hide_banner", "-nostats", "-loglevel", "info",
        "-i", "pipe:0",
        # format=yuv420p first so stats are on the 8-bit scale whatever the
        # decoder outputs (a Main10 stream decodes to 10-bit).
        "-map", "0:v:0", "-frames:v", "1",
        "-vf", f"format=yuv420p,signalstats,metadata=mode=print,scale={thumb_width}:-2",
        "-c:v", "mjpeg", "-q:v", "5", "-f", "image2pipe", "pipe:1",
        "-map", "0:a:0?", "-af", "volumedetect", "-f", "null", "-",
    ]


async def analyze_fragment(init: bytes, fragment: bytes, timeout: float = 10.0) -> FragmentAnalysis:
    """Decode one preview fragment (prefixed with its init segment)."""
    proc = await asyncio.create_subprocess_exec(
        *build_analysis_cmd(),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(init + fragment), timeout)
    except BaseException:
        proc.kill()
        await proc.wait()
        raise
    log = err.decode(errors="replace")
    if proc.returncode != 0:
        tail = log.strip().splitlines()[-1:] or ["(no output)"]
        raise RuntimeError(f"ffmpeg analysis failed (rc={proc.returncode}): {tail[0]}")
    stats, peak = parse_analysis_log(log)
    return FragmentAnalysis(
        y_min=stats.get("YMIN"), y_max=stats.get("YMAX"), y_avg=stats.get("YAVG"),
        audio_peak_db=peak,
        jpeg=out if out.startswith(b"\xff\xd8") else None,
    )


class StreamAnalyzer:
    """Analyses the broadcaster's newest fragment every few seconds."""

    INTERVAL = 2.0

    def __init__(self, broadcaster: StreamBroadcaster) -> None:
        self._broadcaster = broadcaster
        self._task: asyncio.Task | None = None
        self._stream_id: int | None = None
        self._last_fragment: bytes | None = None
        self.result: FragmentAnalysis | None = None
        self.analyzed_at: float | None = None
        self.error: str | None = None

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None

    async def _run(self) -> None:
        while True:
            await asyncio.sleep(self.INTERVAL)
            await self.tick()

    async def tick(self) -> None:
        b = self._broadcaster
        if b.stream_id != self._stream_id:
            # New stream (or stream stopped): results from the old one are stale.
            self._stream_id = b.stream_id
            self._last_fragment = None
            self.result = None
            self.analyzed_at = None
            self.error = None
        fragment, init = b.latest_fragment, b.init_segment
        if fragment is None or init is None or fragment is self._last_fragment:
            return
        self._last_fragment = fragment
        try:
            self.result = await analyze_fragment(init, fragment)
            self.analyzed_at = time.monotonic()
            self.error = None
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__

    def _current(self) -> FragmentAnalysis | None:
        """The latest result, unless the stream has changed since it was taken."""
        if self._broadcaster.stream_id != self._stream_id:
            return None
        return self.result

    @property
    def jpeg(self) -> bytes | None:
        r = self._current()
        return r.jpeg if r else None

    def status_dict(self) -> dict | None:
        r = self._current()
        if r is None:
            return {"error": self.error} if self.error else None
        return {
            "y_min": r.y_min, "y_max": r.y_max,
            "y_avg": round(r.y_avg, 1) if r.y_avg is not None else None,
            "black": r.black,
            "audio_peak_db": r.audio_peak_db,
            "silent": r.silent,
            "snapshot": r.jpeg is not None,
            "age_s": _age(self.analyzed_at),
            "error": self.error,
        }
