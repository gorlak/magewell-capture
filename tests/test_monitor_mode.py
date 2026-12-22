"""Tier 1 tests for monitor mode, the video-stall watchdog, and the
diagnostics API (monitor.py).

No hardware. Tests that start a real pipeline use --synthetic sources
(lavfi + libx264) and are skipped if ffmpeg is unavailable. Watchdog tests
substitute a fake "ffmpeg" that emits one fragment and then hangs — the
observed failure where the UVC stream dies and ffmpeg blocks forever.
"""
from __future__ import annotations

import asyncio
import json
import shlex
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock

import pytest

import monitor
from monitor import AppContext, AppState, HTTPServer, SessionState

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not found")


async def _wait_for(predicate, timeout: float = 15.0, interval: float = 0.05) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError("condition not reached in time")
        await asyncio.sleep(interval)


def _fast(ctx: AppContext) -> AppContext:
    ctx.STALL_SECONDS = 0.5
    ctx._WATCHDOG_INTERVAL = 0.05
    ctx._RESTART_BACKOFF_MIN = 0.05
    ctx._RESTART_BACKOFF_MAX = 0.2
    ctx._MONITOR_SIGINT_TIMEOUT = 1.0
    return ctx


@pytest.fixture(scope="module")
def one_fragment_file(tmp_path_factory) -> Path:
    """A tiny fMP4: init segment + exactly one fragment."""
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg not found")
    path = tmp_path_factory.mktemp("fmp4") / "one.mp4"
    out = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error",
         "-f", "lavfi", "-i", "testsrc2=s=160x120:r=10", "-t", "0.5",
         "-c:v", "libx264", "-preset", "ultrafast", "-g", "10",
         "-movflags", "+frag_keyframe+empty_moov+default_base_moof", "-f", "mp4", str(path)],
        capture_output=True, timeout=60,
    )
    assert out.returncode == 0, out.stderr.decode()
    return path


def _fake_preview(monkeypatch, shell: str) -> None:
    monkeypatch.setattr(monitor, "build_preview_cmd",
                        lambda *a, **kw: ["sh", "-c", shell])


# ---------------------------------------------------------------------------
# Monitor mode with the real (synthetic) pipeline
# ---------------------------------------------------------------------------

@needs_ffmpeg
async def test_monitor_mode_streams_without_session_file(tmp_path):
    ctx = AppContext(tmp_path, synthetic=True)
    await ctx.start_monitoring()
    try:
        assert ctx.app_state is AppState.MONITORING
        await _wait_for(lambda: ctx.broadcaster.fragment_count >= 2)
        status = ctx.status_dict()
        assert status["state"] == "MONITORING"
        assert status["stream"]["fragments"] >= 2 and status["stream"]["stalled_s"] is None
        assert status["signal"] == {"source": "synthetic"}
    finally:
        await ctx.stop_monitoring()
    assert ctx.app_state is AppState.INDEX and ctx.proc is None
    assert ctx.broadcaster.init_segment is None
    assert not list(tmp_path.glob("*.mp4"))  # monitor mode never writes a session


@needs_ffmpeg
async def test_start_capture_from_monitor_mode(tmp_path):
    ctx = AppContext(tmp_path, synthetic=True)
    await ctx.start_monitoring()
    monitor_stream = ctx.broadcaster.stream_id
    await ctx.start_ffmpeg()
    try:
        assert ctx.app_state is AppState.CAPTURING and ctx._monitor_task is None
        assert ctx.broadcaster.stream_id > monitor_stream
        await _wait_for(lambda: ctx.broadcaster.fragment_count >= 1)
    finally:
        await ctx.abort_capture()
    assert ctx.app_state is AppState.INDEX


# ---------------------------------------------------------------------------
# Watchdog: monitor mode restarts a stalled or dead preview
# ---------------------------------------------------------------------------

async def test_monitor_restarts_preview_that_stops_producing_video(
        tmp_path, monkeypatch, one_fragment_file):
    _fake_preview(monkeypatch, f"cat {shlex.quote(str(one_fragment_file))}; exec sleep 60")
    ctx = _fast(AppContext(tmp_path, synthetic=True))
    await ctx.start_monitoring()
    try:
        first_stream = ctx.broadcaster.stream_id
        await _wait_for(lambda: ctx.monitor_info["restarts"] >= 1)
        assert "no video" in ctx.monitor_info["note"]
        await _wait_for(lambda: ctx.broadcaster.stream_id > first_stream + 1)
    finally:
        await ctx.stop_monitoring()
    assert ctx.app_state is AppState.INDEX


async def test_monitor_restarts_preview_that_exits(tmp_path, monkeypatch, one_fragment_file):
    _fake_preview(monkeypatch, f"cat {shlex.quote(str(one_fragment_file))}; exit 3")
    ctx = _fast(AppContext(tmp_path, synthetic=True))
    await ctx.start_monitoring()
    try:
        await _wait_for(lambda: ctx.monitor_info["restarts"] >= 2)
        assert "rc=3" in ctx.monitor_info["note"]
    finally:
        await ctx.stop_monitoring()


async def test_no_stall_while_input_has_no_signal(tmp_path, monkeypatch, one_fragment_file):
    """No input is not a pipeline fault: don't restart in a loop for it."""
    _fake_preview(monkeypatch, f"cat {shlex.quote(str(one_fragment_file))}; exec sleep 60")
    ctx = _fast(AppContext(tmp_path, synthetic=True))
    ctx.poller = MagicMock()
    ctx.poller.reading.signal.locked = False
    ctx.poller.poll_once = MagicMock(side_effect=lambda: asyncio.sleep(0))
    await ctx.start_monitoring()
    try:
        await asyncio.sleep(1.0)  # twice STALL_SECONDS
        assert ctx.monitor_info["restarts"] == 0
        assert ctx._video_stall_seconds() is None
    finally:
        await ctx.stop_monitoring()


# ---------------------------------------------------------------------------
# Watchdog: capture mode warns (never restarts)
# ---------------------------------------------------------------------------

def _capturing_ctx(tmp_path: Path) -> AppContext:
    ctx = _fast(AppContext(tmp_path))
    ctx.app_state = AppState.CAPTURING
    ctx.session = SessionState(time.monotonic())
    ctx.session_file = tmp_path / "session_test.mp4"
    ctx.meta_path = tmp_path / "session_test.json"
    ctx.signal_info = (1920, 1080, 60.0, False)
    ctx.started_at = datetime.now()
    ctx.proc = MagicMock(returncode=None)
    ctx._ffmpeg_started_at = time.monotonic() - 100   # no fragment for 100 s
    return ctx


async def test_capture_watchdog_warns_once_on_stall(tmp_path):
    ctx = _capturing_ctx(tmp_path)
    task = asyncio.create_task(ctx._capture_video_watchdog())
    await asyncio.sleep(0.3)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    stall_warnings = [w for w in ctx.session.warnings if "no video" in w]
    assert len(stall_warnings) == 1
    assert ctx.status_dict()["stream"]["stalled_s"] >= 100


async def test_capture_watchdog_silent_without_signal(tmp_path):
    ctx = _capturing_ctx(tmp_path)
    ctx.poller = MagicMock()
    ctx.poller.reading.signal.locked = False
    task = asyncio.create_task(ctx._capture_video_watchdog())
    await asyncio.sleep(0.3)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert not ctx.session.warnings


# ---------------------------------------------------------------------------
# HTTP API
# ---------------------------------------------------------------------------

@pytest.fixture()
async def http(tmp_path):
    ctx = AppContext(tmp_path)
    srv = HTTPServer(ctx, 0, 0)
    tcp = await srv.start()
    yield ctx, tcp.sockets[0].getsockname()[1]
    tcp.close()
    await tcp.wait_closed()


async def _request(port: int, method: str, path: str) -> tuple[int, dict, bytes]:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(f"{method} {path} HTTP/1.1\r\nHost: x\r\nContent-Length: 0\r\n\r\n".encode())
    await writer.drain()
    raw = await asyncio.wait_for(reader.read(), timeout=5.0)
    writer.close()
    head, _, body = raw.partition(b"\r\n\r\n")
    lines = head.decode().split("\r\n")
    headers = dict(line.split(": ", 1) for line in lines[1:])
    return int(lines[0].split()[1]), headers, body


async def test_status_always_includes_diagnostics(http):
    _, port = http
    status, _, body = await _request(port, "GET", "/api/status")
    data = json.loads(body)
    assert status == 200 and data["state"] == "INDEX"
    assert data["signal"]["source"] == "unavailable"   # poller not started in tests
    assert data["stream"] is None


async def test_signal_endpoint(http):
    _, port = http
    status, _, body = await _request(port, "GET", "/api/signal")
    assert status == 200 and set(json.loads(body)) == {"signal", "stream"}


async def test_snapshot_404_without_stream(http):
    _, port = http
    status, _, _ = await _request(port, "GET", "/api/snapshot.jpg")
    assert status == 404


async def test_monitor_stop_requires_monitoring(http):
    _, port = http
    status, _, _ = await _request(port, "POST", "/api/monitor/stop")
    assert status == 409


async def test_monitor_start_rejected_while_capturing(http):
    ctx, port = http
    ctx.app_state = AppState.CAPTURING
    ctx.session = SessionState(time.monotonic())
    status, _, _ = await _request(port, "POST", "/api/monitor/start")
    assert status == 409


@needs_ffmpeg
async def test_monitor_start_and_stop_via_http(tmp_path):
    ctx = AppContext(tmp_path, synthetic=True)
    srv = HTTPServer(ctx, 0, 0)
    tcp = await srv.start()
    port = tcp.sockets[0].getsockname()[1]
    try:
        status, _, body = await _request(port, "POST", "/api/monitor/start")
        assert status == 200 and json.loads(body)["state"] == "MONITORING"
        await _wait_for(lambda: ctx.broadcaster.fragment_count >= 1)
        ctx.analyzer.start()
        await _wait_for(lambda: ctx.analyzer.jpeg is not None, timeout=10)
        status, headers, jpeg = await _request(port, "GET", "/api/snapshot.jpg")
        assert status == 200 and jpeg.startswith(b"\xff\xd8")
        assert headers["Content-Type"] == "image/jpeg"
        assert headers["Cache-Control"] == "no-store"
        status, _, body = await _request(port, "POST", "/api/monitor/stop")
        assert status == 200 and json.loads(body)["state"] == "INDEX"
    finally:
        await ctx.stop_background()
        if ctx.app_state is AppState.MONITORING:
            await ctx.stop_monitoring()
        tcp.close()
        await tcp.wait_closed()


# ---------------------------------------------------------------------------
# Player event log (POST /api/player-event)
# ---------------------------------------------------------------------------

async def _post(port: int, path: str, body: bytes) -> int:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(f"POST {path} HTTP/1.1\r\nHost: x\r\n"
                 f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body)
    await writer.drain()
    raw = await asyncio.wait_for(reader.read(), timeout=5.0)
    writer.close()
    return int(raw.split(b" ", 2)[1])


async def test_player_event_is_logged_on_one_line(http, capsys):
    _, port = http
    event = {"event": "stall", "detail": "no playback\nfor 4 s", "ua": "Safari",
             "player": {"t": 12.5, "buf": [[10, 14]]}}
    assert await _post(port, "/api/player-event", json.dumps(event).encode()) == 200
    lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("[player ")]
    assert len(lines) == 1    # the embedded newline stays escaped
    assert lines[0].startswith("[player 127.0.0.1] stall {")
    assert json.loads(lines[0].split(" ", 3)[3]) == {k: v for k, v in event.items() if k != "event"}


@pytest.mark.parametrize("body", [b"", b"not json", b"[1, 2]", b"x" * (16 * 1024 + 1)])
async def test_player_event_rejects_bad_bodies(http, capsys, body):
    _, port = http
    assert await _post(port, "/api/player-event", body) == 400
    assert "[player " not in capsys.readouterr().out
