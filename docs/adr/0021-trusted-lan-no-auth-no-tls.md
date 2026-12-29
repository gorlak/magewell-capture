# ADR-0021: Rely on a trusted LAN, with no authentication and no TLS

- **Status:** Accepted
- **Date:** 2026-06-17
- **Recorded:** 2026-12-29, retroactively (see ADR-0000)
- **Sources:** commit `0f6fcc9`; `docs/security.md` "Network surface" and "Why does
  the web UI have no login?"

## Context

The appliance is a single machine with a single operator, on a private network
with physical access control. It is used from whatever browser is at hand,
including phones and tablets.

Adding user accounts and certificates to such a device adds set-up work and
code for no clear benefit to its one user.

## Decision

We will serve the web UI, the JSON API and the preview WebSocket without
authentication and without TLS, bound to all network interfaces.

The threat model is a physically controlled machine on a trusted LAN. A
deployment that needs access control must put a reverse proxy that provides
TLS and authentication in front of the monitor.

## Consequences

- Any browser on the LAN can use the appliance with no set-up.
- Anyone who can reach the ports can watch the preview, start, complete and
  abort sessions, set marks, play and delete sessions and recordings, and
  start transfers.
- The monitor must not be exposed to an untrusted network as it is.
- The ports are 80 and 81 in service mode and 8090 and 8091 in development
  mode (ADR-0020).
- File downloads and file operations accept only names that match the session
  and recording naming patterns (ADR-0016).
- The original plan mentioned a firewall limiting access to the LAN
  (ADR-0008). The repository does not configure one. That is left to the
  network the box sits on.

## Implementation

As of commit `4adadd6`.

- Both servers bind every interface: `asyncio.start_server(self._handle,
  "0.0.0.0", port)` in `HTTPServer.start()` and `serve(ws_handler, "0.0.0.0",
  ws_port)` in `async_main()`, both in `scripts/monitor.py`.
- There is no authentication, session or TLS code. The page opens the
  preview with a `ws://` address.
- Names are checked with `_NAME_RE.fullmatch` for `/files/` and `/api/meta/`,
  and with `_SESSION_NAME_RE.fullmatch` or `_RECORDING_NAME_RE.fullmatch` for
  the delete routes.
- **Tests:** none. No test sends a malformed name or path.
- **Gaps:**
  - **Any file the service user can read can be fetched.** The last branch
    of `HTTPServer._handle()` serves `WEB_DIR / <request path>` without
    normalising the path, so a request path with `..` segments reaches files
    outside `scripts/web/`. Browsers normalise such paths before sending.
    Other clients need not (`curl --path-as-is`). Confirmed on 2026-12-29
    against the code at commit `4adadd6`: a request for `/../capture.py` and
    one for a file outside the repository both returned 200. The service
    runs as the owner, from the owner's home directory (ADR-0020), so this
    exposes far more than the Decision accepts.
  - The transfer route checks names with `_NAME_RE.match`, which anchors
    only the start of the name. Every other route uses `fullmatch`.
  - Requests are not checked for their origin, and marks are set with GET
    requests (ADR-0016). A page from another site, open in a browser on the
    LAN, can therefore send requests that change the monitor's state.
