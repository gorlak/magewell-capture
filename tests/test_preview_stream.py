"""Tier 1 tests for the box-aligned preview stream (preview_stream.py).

No hardware. The end-to-end tests generate a real fragmented MP4 with ffmpeg
(lavfi + libx264, the same movflags as the preview output) and are skipped if
ffmpeg is unavailable.
"""
from __future__ import annotations

import asyncio
import random
import shutil
import subprocess

import pytest

from capture_shared import build_preview_cmd
from preview_stream import Mp4BoxSplitter, Mp4StreamError, StreamBroadcaster


def _box(box_type: bytes, payload: bytes = b"") -> bytes:
    return (8 + len(payload)).to_bytes(4, "big") + box_type + payload


def _types(boxes) -> list[bytes]:
    return [t for t, _ in boxes]


# ---------------------------------------------------------------------------
# Mp4BoxSplitter
# ---------------------------------------------------------------------------

STREAM = (_box(b"ftyp", b"isom") + _box(b"moov", b"x" * 30)
          + _box(b"moof", b"y" * 10) + _box(b"mdat", b"z" * 100))


def test_splitter_whole_stream():
    boxes = Mp4BoxSplitter().feed(STREAM)
    assert _types(boxes) == [b"ftyp", b"moov", b"moof", b"mdat"]
    assert b"".join(b for _, b in boxes) == STREAM


@pytest.mark.parametrize("seed", range(5))
def test_splitter_random_chunking_is_lossless(seed):
    rng = random.Random(seed)
    splitter = Mp4BoxSplitter()
    boxes = []
    i = 0
    while i < len(STREAM):
        n = rng.randint(1, 23)
        boxes += splitter.feed(STREAM[i:i + n])
        i += n
    assert _types(boxes) == [b"ftyp", b"moov", b"moof", b"mdat"]
    assert b"".join(b for _, b in boxes) == STREAM
    assert splitter.pending == 0


def test_splitter_byte_at_a_time():
    splitter = Mp4BoxSplitter()
    boxes = []
    for i in range(len(STREAM)):
        boxes += splitter.feed(STREAM[i:i + 1])
    assert b"".join(b for _, b in boxes) == STREAM


def test_splitter_holds_partial_box():
    splitter = Mp4BoxSplitter()
    assert splitter.feed(STREAM[:-1]) and splitter.pending == 107  # mdat minus 1 byte
    assert _types(splitter.feed(STREAM[-1:])) == [b"mdat"]


def test_splitter_largesize_box():
    payload = b"q" * 5
    box = (1).to_bytes(4, "big") + b"mdat" + (16 + len(payload)).to_bytes(8, "big") + payload
    splitter = Mp4BoxSplitter()
    assert splitter.feed(box[:12]) == []  # largesize field incomplete
    assert splitter.feed(box[12:]) == [(b"mdat", box)]


@pytest.mark.parametrize("bad", [
    (0).to_bytes(4, "big") + b"mdat",          # size 0: to end of file
    (4).to_bytes(4, "big") + b"mdat",          # smaller than its header
])
def test_splitter_rejects_invalid_sizes(bad):
    with pytest.raises(Mp4StreamError):
        Mp4BoxSplitter().feed(bad)


# ---------------------------------------------------------------------------
# StreamBroadcaster (without sockets)
# ---------------------------------------------------------------------------

class _FakeWS:
    """Records sends; optionally blocks forever to model a stalled viewer."""
    def __init__(self, block: bool = False) -> None:
        self.sent: list[bytes] = []
        self._block = block
        self._closed = asyncio.Event()

    async def send(self, message: bytes) -> None:
        if self._block:
            await asyncio.Event().wait()
        self.sent.append(message)

    async def wait_closed(self) -> None:
        await self._closed.wait()


INIT = _box(b"ftyp", b"isom") + _box(b"moov", b"m" * 8)
FRAG = _box(b"moof", b"f" * 4) + _box(b"mdat", b"d" * 16)


async def test_broadcaster_tracks_latest_fragment_and_status():
    b = StreamBroadcaster()
    await b.feed(INIT + FRAG)
    assert b.init_segment == INIT
    assert b.latest_fragment == FRAG
    st = b.status_dict()
    assert st["fragments"] == 1 and st["last_fragment_age_s"] is not None


class _GatedWS:
    """send() waits until the gate opens — models a link slower than the stream."""
    def __init__(self) -> None:
        self.sent: list[bytes] = []
        self.gate = asyncio.Event()
        self._closed = asyncio.Event()

    async def send(self, message: bytes) -> None:
        await self.gate.wait()
        self.sent.append(message)

    async def wait_closed(self) -> None:
        await self._closed.wait()


async def test_slow_viewer_skips_ahead_instead_of_queuing():
    """A preview must stay live: a viewer that can't keep up gets the newest
    fragments, not a growing backlog (which shows as seconds of delay)."""
    b = StreamBroadcaster()
    await b.feed(INIT)
    ws = _GatedWS()
    task = asyncio.create_task(b.serve(ws))
    await asyncio.sleep(0)  # writer takes the init and blocks on the slow link
    frags = [_box(b"moof", bytes([i]) * 4) + _box(b"mdat", bytes([i]) * 16) for i in range(10)]
    for f in frags:
        await b.feed(f)  # must never block on the slow viewer
    assert b.client_count == 1  # still connected
    assert b.skipped >= len(frags) - b.MAX_BACKLOG
    assert b.status_dict()["skipped"] == b.skipped

    ws.gate.set()  # link recovers
    await asyncio.sleep(0.05)
    assert ws.sent[0] == INIT
    assert ws.sent[1:] == frags[-b.MAX_BACKLOG:]  # only the newest, in order
    b.reset()
    await asyncio.wait_for(task, timeout=2.0)


async def test_init_is_never_skipped():
    b = StreamBroadcaster()
    ws = _GatedWS()
    blocker = asyncio.create_task(b.serve(ws))
    await asyncio.sleep(0)
    await b.feed(INIT + FRAG * 6)  # init still waiting when fragments pile up
    ws.gate.set()
    await asyncio.sleep(0.05)
    assert ws.sent[0] == INIT and all(m == FRAG for m in ws.sent[1:])
    b.reset()
    await asyncio.wait_for(blocker, timeout=2.0)


async def test_broadcaster_corrupt_stream_stops_preview():
    b = StreamBroadcaster()
    await b.feed(INIT + (4).to_bytes(4, "big") + b"moof")
    assert b.error and "invalid size" in b.error
    await b.feed(FRAG)  # ignored after an error
    assert b.latest_fragment is None
    b.reset()
    assert b.error is None


async def test_viewer_waiting_for_init_gets_it_first():
    b = StreamBroadcaster()
    ws = _FakeWS()
    task = asyncio.create_task(b.serve(ws))
    await asyncio.sleep(0)
    await b.feed(INIT[:10])
    await b.feed(INIT[10:] + FRAG)
    await asyncio.sleep(0.05)
    assert ws.sent == [INIT, FRAG]
    b.reset()
    await asyncio.wait_for(task, timeout=2.0)


# ---------------------------------------------------------------------------
# End-to-end with real ffmpeg fMP4
# ---------------------------------------------------------------------------

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not found")


@pytest.fixture(scope="module")
def real_fmp4() -> bytes:
    """5 s of synthetic preview output from the real preview command."""
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg not found")
    cmd = build_preview_cmd(320, 240, 30.0, False, synthetic=True)
    # -t as an *output* option (just before the output URL) so both inputs stop.
    cmd = cmd[:2] + ["-loglevel", "error"] + cmd[2:-1] + ["-t", "5", cmd[-1]]
    out = subprocess.run(cmd, capture_output=True, timeout=60)
    assert out.returncode == 0, out.stderr.decode()
    return out.stdout


def _probe_frames(data: bytes) -> int:
    """Number of video frames ffmpeg can decode from *data* (via stdin)."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0",
         "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", "-i", "pipe:0"],
        input=data, capture_output=True, timeout=30,
    )
    assert out.returncode == 0, out.stderr.decode()
    return int(out.stdout.strip() or 0)


@needs_ffmpeg
async def test_real_stream_splits_into_init_and_keyframe_fragments(real_fmp4):
    b = StreamBroadcaster()
    rng = random.Random(1)
    i = 0
    while i < len(real_fmp4):  # model 64 KB-ish pipe reads at random boundaries
        n = rng.randint(1000, 65536)
        await b.feed(real_fmp4[i:i + n])
        i += n
    assert b.init_segment is not None
    assert b.init_segment[4:8] == b"ftyp" and b"moov" in b.init_segment
    assert b.fragment_count >= 4  # 1-s GOP over 5 s
    assert b.latest_fragment[4:8] == b"moof"


@needs_ffmpeg
async def test_late_joiner_payload_decodes(real_fmp4):
    """What a viewer receives after joining mid-stream must decode on its own:
    init segment + fragments starting at a keyframe."""
    b = StreamBroadcaster()
    half = len(real_fmp4) // 2
    await b.feed(real_fmp4[:half])          # stream already running...
    ws = _FakeWS()
    task = asyncio.create_task(b.serve(ws))  # ...when the viewer connects
    await asyncio.sleep(0)
    await b.feed(real_fmp4[half:])
    await asyncio.sleep(0.05)
    b.reset()
    await asyncio.wait_for(task, timeout=2.0)

    init, fragments = ws.sent[0], ws.sent[1:]
    assert init[4:8] == b"ftyp" and b"moov" in init
    assert fragments and all(f[4:8] == b"moof" for f in fragments)
    assert _probe_frames(init + b"".join(fragments)) > 0


def test_bitrate_from_recent_fragments(monkeypatch):
    """mbps: bytes of the fragments after the first, over their arrival span."""
    import preview_stream
    b = StreamBroadcaster()
    assert b.mbps is None and b.status_dict()["mbps"] is None
    b.init_segment = b"init"
    clock = iter([100.0, 101.0, 102.0])
    monkeypatch.setattr(preview_stream.time, "monotonic", lambda: next(clock, 103.0))
    for _ in range(3):
        b._on_box(b"moof", b"")
        b._on_box(b"mdat", b"x" * 1_000_000)
    assert b.mbps == 8.0       # 2 MB in 2 s
    assert b.status_dict()["mbps"] == 8.0
