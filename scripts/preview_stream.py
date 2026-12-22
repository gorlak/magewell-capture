"""Box-aligned fMP4 fan-out for the WebSocket preview.

ffmpeg writes the preview as fragmented MP4 to a pipe: one init segment
(``ftyp`` + ``moov``) followed by media fragments (``moof`` + ``mdat``), each
starting on a keyframe. Media Source Extensions in the browser can only start
decoding from an init segment followed by whole fragments, so the broadcaster
splits the pipe into top-level boxes and forwards whole units — never raw pipe
reads, which start and end mid-box.

Message protocol, per WebSocket connection:

1. The first message is the init segment of the current stream.
2. Every following message is exactly one complete media fragment.

One connection carries one stream. When a new ffmpeg process starts (or the
current one stops), :meth:`StreamBroadcaster.reset` disconnects every client;
the page reconnects and builds a fresh player for the new stream. A client
that joins mid-stream gets the init segment and then starts at the next
fragment boundary.

A preview must stay live rather than complete: a viewer whose connection
falls behind skips ahead (queued fragments are discarded in favour of the
newest) instead of accumulating delay. Every fragment starts on a keyframe,
so the browser can resume from any of them.

See DECISIONS.md § "Preview robustness".
"""
from __future__ import annotations

import asyncio
import collections
import sys
import time

from websockets.asyncio.server import ServerConnection

# A box larger than this is treated as stream corruption rather than buffered.
# One 1-s fragment at the 80 Mbps NVENC maxrate is ~10 MB.
MAX_BOX_SIZE = 256 * 1024 * 1024


class Mp4StreamError(ValueError):
    """The byte stream is not a sequence of well-formed MP4 boxes."""


class Mp4BoxSplitter:
    """Incrementally split a byte stream into complete top-level MP4 boxes."""

    def __init__(self) -> None:
        self._buf = bytearray()

    @property
    def pending(self) -> int:
        """Bytes buffered that do not yet form a complete box."""
        return len(self._buf)

    def feed(self, data: bytes) -> list[tuple[bytes, bytes]]:
        """Add *data*; return the ``(type, box_bytes)`` pairs it completes."""
        self._buf += data
        boxes: list[tuple[bytes, bytes]] = []
        while len(self._buf) >= 8:
            size = int.from_bytes(self._buf[0:4], "big")
            box_type = bytes(self._buf[4:8])
            header = 8
            if size == 1:  # 64-bit largesize follows the type
                if len(self._buf) < 16:
                    break
                size = int.from_bytes(self._buf[8:16], "big")
                header = 16
            elif size == 0:
                raise Mp4StreamError(
                    f"box {box_type!r} has size 0 (extends to end of file), "
                    "which a live stream cannot have"
                )
            if size < header:
                raise Mp4StreamError(f"box {box_type!r} has invalid size {size}")
            if size > MAX_BOX_SIZE:
                raise Mp4StreamError(f"box {box_type!r} is implausibly large ({size} bytes)")
            if len(self._buf) < size:
                break
            boxes.append((box_type, bytes(self._buf[:size])))
            del self._buf[:size]
        return boxes


class _Client:
    """One WebSocket viewer: an outbound backlog drained by its own writer.

    The pipe reader only ever enqueues, so a slow viewer can never stall
    ffmpeg's stdout (and through it, the session recording). When the viewer
    falls behind, waiting fragments are discarded so it skips to the newest.
    """

    def __init__(self, ws: ServerConnection, max_backlog: int) -> None:
        self.ws = ws
        self._pending: collections.deque[tuple[bool, bytes]] = collections.deque()
        self._wake = asyncio.Event()
        self._max_backlog = max_backlog
        self.skipped = 0
        self.closed = False
        # Set on close; serve() watches it so a viewer stuck inside a send
        # (stalled peer) is still disconnected promptly.
        self.closed_event = asyncio.Event()

    def send_init(self, init: bytes) -> None:
        if not self.closed:
            self._pending.append((False, init))
            self._wake.set()

    def send_fragment(self, fragment: bytes) -> int:
        """Queue *fragment*; returns how many waiting fragments it displaced."""
        if self.closed:
            return 0
        dropped = 0
        waiting = sum(1 for is_fragment, _ in self._pending if is_fragment)
        if waiting >= self._max_backlog:
            kept = [item for item in self._pending if not item[0]]  # never the init
            dropped = waiting
            self._pending = collections.deque(kept)
            self.skipped += dropped
        self._pending.append((True, fragment))
        self._wake.set()
        return dropped

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            self._wake.set()
            self.closed_event.set()

    async def write_loop(self) -> None:
        while True:
            while not self._pending:
                if self.closed:
                    return
                self._wake.clear()
                await self._wake.wait()
            if self.closed:
                return
            _, message = self._pending.popleft()
            await self.ws.send(message)


class StreamBroadcaster:
    """Splits ffmpeg's fMP4 pipe into init segment + fragments and fans them
    out to WebSocket viewers (see module docstring for the protocol)."""

    # Fragments (~1 s each, 1-s GOP) allowed to wait for a slow viewer; when
    # another arrives, the waiting ones are discarded and the viewer skips
    # ahead. Keeps a slow link from turning into seconds of preview delay.
    MAX_BACKLOG = 2

    def __init__(self) -> None:
        self._clients: set[_Client] = set()
        self.stream_id = 0
        self._new_stream_state()

    def _new_stream_state(self) -> None:
        self._splitter = Mp4BoxSplitter()
        self._init_parts: list[bytes] = []
        self.init_segment: bytes | None = None
        self._fragment_parts: list[bytes] = []
        self.latest_fragment: bytes | None = None
        self.fragment_count = 0
        self.last_fragment_at: float | None = None  # time.monotonic()
        self.skipped = 0  # fragments discarded for slow viewers, this stream
        self.error: str | None = None
        # (arrival time, bytes) of the newest fragments, for the bitrate.
        self._recent: collections.deque[tuple[float, int]] = collections.deque(maxlen=6)

    # ---- stream lifecycle ----

    def reset(self) -> None:
        """Start a new stream: disconnect all viewers and forget the old init
        segment. Call whenever ffmpeg starts or stops."""
        for client in list(self._clients):
            client.close()
        self._clients.clear()
        self.stream_id += 1
        self._new_stream_state()

    async def feed(self, data: bytes) -> None:
        """Consume a raw chunk from ffmpeg's stdout."""
        if self.error:
            return
        try:
            boxes = self._splitter.feed(data)
        except Mp4StreamError as exc:
            self.error = str(exc)
            print(f"[preview] stream error, preview stopped: {exc}", file=sys.stderr)
            for client in list(self._clients):
                client.close()
            return
        for box_type, box in boxes:
            self._on_box(box_type, box)

    def _on_box(self, box_type: bytes, box: bytes) -> None:
        if self.init_segment is None:
            # Everything up to and including moov is the init segment.
            self._init_parts.append(box)
            if box_type == b"moov":
                self.init_segment = b"".join(self._init_parts)
                self._init_parts = []
                for client in self._clients:
                    client.send_init(self.init_segment)
            return

        if box_type == b"moof":
            self._fragment_parts = [box]
        elif self._fragment_parts:
            self._fragment_parts.append(box)
            if box_type == b"mdat":
                fragment = b"".join(self._fragment_parts)
                self._fragment_parts = []
                self.latest_fragment = fragment
                self.fragment_count += 1
                self.last_fragment_at = time.monotonic()
                self._recent.append((self.last_fragment_at, len(fragment)))
                for client in self._clients:
                    self.skipped += client.send_fragment(fragment)
        # Boxes outside a fragment (e.g. a trailing mfra) are not needed by MSE.

    # ---- viewers ----

    def add_client(self, ws: ServerConnection) -> _Client:
        client = _Client(ws, self.MAX_BACKLOG)
        self._clients.add(client)
        if self.init_segment is not None:
            client.send_init(self.init_segment)
        return client

    def remove_client(self, client: _Client) -> None:
        client.close()
        self._clients.discard(client)

    async def serve(self, ws: ServerConnection) -> None:
        """Run one viewer until it disconnects or the stream resets."""
        client = self.add_client(ws)
        writer = asyncio.create_task(client.write_loop())
        peer_closed = asyncio.create_task(ws.wait_closed())
        dropped = asyncio.create_task(client.closed_event.wait())
        tasks = {writer, peer_closed, dropped}
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self.remove_client(client)

    @property
    def client_count(self) -> int:
        return len(self._clients)

    @property
    def mbps(self) -> float | None:
        """Preview bitrate over the newest fragments: what every viewer has
        to download (and its browser decode and buffer) in real time."""
        if len(self._recent) < 2:
            return None
        span = self._recent[-1][0] - self._recent[0][0]
        if span <= 0:
            return None
        bits = 8 * sum(size for _, size in list(self._recent)[1:])
        return round(bits / span / 1e6, 1)

    def status_dict(self) -> dict:
        age = (
            round(time.monotonic() - self.last_fragment_at, 1)
            if self.last_fragment_at is not None else None
        )
        return {
            "id": self.stream_id,
            "fragments": self.fragment_count,
            "last_fragment_age_s": age,
            "mbps": self.mbps,
            "viewers": self.client_count,
            "skipped": self.skipped,
            "error": self.error,
        }
