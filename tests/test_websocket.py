"""Tier 1 tests for HTTP server, WebSocket, and API.

No hardware required. Runs in CI.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime
from pathlib import Path

import pytest
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed
from websockets.asyncio.server import serve

from monitor import AppContext, AppState, HTTPServer, SessionState, State, StreamBroadcaster

logging.getLogger("websockets").setLevel(logging.ERROR)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
async def http_server(tmp_path):
    """HTTP server in INDEX state (no capture running)."""
    ctx = AppContext(tmp_path)
    srv = HTTPServer(ctx, 0, 0)
    tcp = await srv.start()
    port = tcp.sockets[0].getsockname()[1]
    yield ctx, port
    tcp.close()
    await tcp.wait_closed()


@pytest.fixture()
async def capturing_http_server(tmp_path):
    """HTTP server pre-set to CAPTURING state (no real ffmpeg)."""
    ctx = AppContext(tmp_path)
    ctx.app_state = AppState.CAPTURING
    ctx.session = SessionState(time.monotonic())
    ctx.session_file = tmp_path / "session_test.mp4"
    ctx.meta_path = tmp_path / "session_test.json"
    ctx.signal_info = (1920, 1080, 60.0, False)
    ctx.started_at = datetime.now()
    srv = HTTPServer(ctx, 0, 0)
    tcp = await srv.start()
    port = tcp.sockets[0].getsockname()[1]
    yield ctx, port
    tcp.close()
    await tcp.wait_closed()


@pytest.fixture()
async def ws_server():
    """Standalone WebSocket server for broadcaster tests."""
    broadcaster = StreamBroadcaster()

    async def handler(websocket):
        await broadcaster.serve(websocket)

    server = await serve(handler, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    yield broadcaster, port
    server.close()
    await server.wait_closed()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _http_get(port: int, path: str) -> tuple[int, bytes]:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(
        f"GET {path} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n".encode()
    )
    await writer.drain()
    response = await asyncio.wait_for(reader.read(65536), timeout=2.0)
    writer.close()
    await writer.wait_closed()
    first_line = response.split(b"\r\n")[0]
    status = int(first_line.split()[1])
    body = response.split(b"\r\n\r\n", 1)[1] if b"\r\n\r\n" in response else b""
    return status, body


async def _http_post(port: int, path: str) -> tuple[int, bytes]:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(
        f"POST {path} HTTP/1.1\r\nHost: localhost\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode()
    )
    await writer.drain()
    response = await asyncio.wait_for(reader.read(65536), timeout=2.0)
    writer.close()
    await writer.wait_closed()
    first_line = response.split(b"\r\n")[0]
    status = int(first_line.split()[1])
    body = response.split(b"\r\n\r\n", 1)[1] if b"\r\n\r\n" in response else b""
    return status, body


# ---------------------------------------------------------------------------
# INDEX state tests
# ---------------------------------------------------------------------------

async def test_http_get_index(http_server):
    _, port = http_server
    status, body = await _http_get(port, "/")
    assert status == 200
    assert b"Capture Monitor" in body


async def test_http_get_status_index(http_server):
    _, port = http_server
    status, body = await _http_get(port, "/api/status")
    assert status == 200
    data = json.loads(body)
    assert data["state"] == "INDEX"


async def test_status_includes_file_listing(http_server):
    ctx, port = http_server
    # Create a fake session file in the sessions dir
    (ctx.sessions_dir / "session_20260615_120000.mp4").write_bytes(b"")
    status, body = await _http_get(port, "/api/status")
    assert status == 200
    data = json.loads(body)
    assert len(data["sessions"]) == 1
    assert data["sessions"][0]["name"] == "session_20260615_120000.mp4"


async def test_start_in_non_index_state_returns_409(capturing_http_server):
    _, port = capturing_http_server
    status, body = await _http_post(port, "/api/start")
    assert status == 409


async def test_complete_in_index_state_returns_409(http_server):
    _, port = http_server
    status, _ = await _http_post(port, "/api/complete")
    assert status == 409


async def test_abort_in_index_state_returns_409(http_server):
    _, port = http_server
    status, _ = await _http_post(port, "/api/abort")
    assert status == 409


async def test_mark_in_in_index_state_returns_409(http_server):
    _, port = http_server
    status, _ = await _http_get(port, "/api/mark-in?t=10.0")
    assert status == 409


async def test_http_404(http_server):
    _, port = http_server
    status, _ = await _http_get(port, "/nonexistent")
    assert status == 404


# ---------------------------------------------------------------------------
# CAPTURING state tests
# ---------------------------------------------------------------------------

async def test_http_get_status_capturing(capturing_http_server):
    _, port = capturing_http_server
    status, body = await _http_get(port, "/api/status")
    assert status == 200
    data = json.loads(body)
    assert data["state"] == "CAPTURING"
    assert data["session_state"] == "STANDBY"


async def test_mark_in_via_get(capturing_http_server):
    ctx, port = capturing_http_server
    status, body = await _http_get(port, "/api/mark-in?t=10.5")
    assert status == 200
    data = json.loads(body)
    assert data["ok"] is True
    assert ctx.session.state is State.RECORDING


async def test_mark_in_missing_stream_time(capturing_http_server):
    _, port = capturing_http_server
    status, body = await _http_get(port, "/api/mark-in")
    assert status == 400
    assert b"stream_time required" in body


async def test_mark_out_via_get(capturing_http_server):
    ctx, port = capturing_http_server
    await _http_get(port, "/api/mark-in?t=10.0")
    status, body = await _http_get(port, "/api/mark-out?t=20.0")
    assert status == 200
    data = json.loads(body)
    assert data["ok"] is True
    assert len(data["segments"]) == 1


async def test_complete_with_no_segments_returns_409(capturing_http_server):
    _, port = capturing_http_server
    status, body = await _http_post(port, "/api/complete")
    assert status == 409
    data = json.loads(body)
    assert "no recordings" in data["error"]


# ---------------------------------------------------------------------------
# WebSocket / broadcaster tests
# ---------------------------------------------------------------------------

async def test_websocket_connects(ws_server):
    broadcaster, port = ws_server
    async with connect(f"ws://127.0.0.1:{port}") as ws:
        await asyncio.sleep(0.1)
        assert broadcaster.client_count == 1
    await asyncio.sleep(0.1)
    assert broadcaster.client_count == 0


def _box(box_type: bytes, payload: bytes = b"") -> bytes:
    return (8 + len(payload)).to_bytes(4, "big") + box_type + payload


INIT = _box(b"ftyp", b"isom") + _box(b"moov", b"m" * 16)
FRAGMENT = _box(b"moof", b"f" * 12) + _box(b"mdat", b"d" * 40)


async def test_websocket_receives_init_then_fragment(ws_server):
    broadcaster, port = ws_server
    async with connect(f"ws://127.0.0.1:{port}") as ws:
        await asyncio.sleep(0.1)
        await broadcaster.feed(INIT + FRAGMENT)
        assert await asyncio.wait_for(ws.recv(), timeout=2.0) == INIT
        assert await asyncio.wait_for(ws.recv(), timeout=2.0) == FRAGMENT


async def test_multiple_clients(ws_server):
    broadcaster, port = ws_server
    async with connect(f"ws://127.0.0.1:{port}") as ws1:
        async with connect(f"ws://127.0.0.1:{port}") as ws2:
            await asyncio.sleep(0.1)
            assert broadcaster.client_count == 2
            await broadcaster.feed(INIT + FRAGMENT)
            for ws in (ws1, ws2):
                assert await asyncio.wait_for(ws.recv(), timeout=2.0) == INIT
                assert await asyncio.wait_for(ws.recv(), timeout=2.0) == FRAGMENT
    await asyncio.sleep(0.1)
    assert broadcaster.client_count == 0


async def test_late_joiner_gets_init_then_next_whole_fragment(ws_server):
    """Regression: a viewer joining mid-stream used to get only the first raw
    pipe read (a bare ftyp, no moov) followed by chunks starting mid-box."""
    broadcaster, port = ws_server
    stream = INIT + FRAGMENT + FRAGMENT
    # Feed as awkward raw chunks, stopping mid-way through the third fragment.
    partial = stream + FRAGMENT[:20]
    for i in range(0, len(partial), 7):
        await broadcaster.feed(partial[i:i + 7])
    async with connect(f"ws://127.0.0.1:{port}") as ws:
        assert await asyncio.wait_for(ws.recv(), timeout=2.0) == INIT
        await broadcaster.feed(FRAGMENT[20:])  # completes the fragment in flight
        assert await asyncio.wait_for(ws.recv(), timeout=2.0) == FRAGMENT


async def test_reset_disconnects_viewers_and_forgets_init(ws_server):
    broadcaster, port = ws_server
    await broadcaster.feed(INIT + FRAGMENT)
    async with connect(f"ws://127.0.0.1:{port}") as ws:
        assert await asyncio.wait_for(ws.recv(), timeout=2.0) == INIT
        broadcaster.reset()
        with pytest.raises(ConnectionClosed):
            await asyncio.wait_for(ws.recv(), timeout=2.0)
    assert broadcaster.init_segment is None
    new_init = _box(b"ftyp", b"new!") + _box(b"moov", b"n" * 8)
    await broadcaster.feed(new_init)
    async with connect(f"ws://127.0.0.1:{port}") as ws:
        assert await asyncio.wait_for(ws.recv(), timeout=2.0) == new_init
