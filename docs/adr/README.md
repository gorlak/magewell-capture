# Architecture decision log

This directory records the architecturally significant decisions made in
magewell-capture, one per file. The format and the rules for adding a record
are in [ADR-0000](0000-record-architecture-decisions.md).

ADR-0001 to ADR-0022 were reconstructed on 2026-12-29 from the git history up
to commit `4adadd6` (2026-06-23) and from `DECISIONS.md`. They are numbered in
the order the decisions were made. Later records are written when the
decision is made.

This log is the project's only design record. `DECISIONS.md` was deleted once
its content had been moved here. Its last committed version can be read with
`git show 4adadd6:DECISIONS.md`.

Every record ends with an **Implementation** section: where the decision
lives in the code, which tests cover it, and any gap between the two. Each
section names the commit it was checked against; for ADR-0001 to ADR-0022
that is `4adadd6`. Unlike the rest of a record, they are updated when the
code moves.

## Index

| ADR | Decision | Status | Decided |
|---|---|---|---|
| [0000](0000-record-architecture-decisions.md) | Record architecture decisions | Accepted | 2026-12-29 |
| [0001](0001-sdk-as-signal-detector-only.md) | Use the Magewell SDK only to detect the input signal | Accepted | 2026-05-21 |
| [0002](0002-ctypes-binding.md) | Bind the SDK with ctypes | Accepted | 2026-05-21 |
| [0003](0003-build-native-library-locally.md) | Build the native library locally from the vendored static archive | Accepted | 2026-05-21 |
| [0004](0004-vendor-the-sdk.md) | Vendor the Magewell SDK, version-stamped, with its license | Accepted | 2026-05-21 |
| [0005](0005-uv-workspace-and-loose-scripts.md) | Organise the repository as a uv workspace with loose scripts | Accepted | 2026-05-21 |
| [0006](0006-udev-rule-for-device-access.md) | Grant SDK device access with a udev rule | Accepted | 2026-05-21 |
| [0007](0007-hevc-main10-nvenc-constant-quality.md) | Encode HEVC Main 10 with NVENC at constant quality | Accepted | 2026-05-21 |
| [0008](0008-preview-via-tee-to-hls.md) | Preview through an ffmpeg tee to HLS | Superseded by 0010 and 0011 | 2026-05-21 |
| [0009](0009-always-capture-mark-and-extract.md) | Capture continuously and extract marked recordings afterwards | Accepted | 2026-05-23 |
| [0010](0010-preview-fmp4-over-websocket-mse.md) | Deliver the live preview as fragmented MP4 over a WebSocket | Accepted | 2026-05-23 |
| [0011](0011-dual-encode-instead-of-tee.md) | Encode twice instead of using the tee muxer | Accepted | 2026-05-23 |
| [0012](0012-single-asyncio-process-and-build-free-ui.md) | Run the monitor as one asyncio process with a build-free web UI | Accepted | 2026-05-23 |
| [0013](0013-three-tier-tests.md) | Test in three tiers selected by pytest markers | Accepted | 2026-05-23 |
| [0014](0014-stereo-lpcm-direct-from-alsa.md) | Capture stereo LPCM audio directly from ALSA | Accepted | 2026-06-15 |
| [0015](0015-stop-ffmpeg-with-bounded-escalation.md) | Stop ffmpeg gracefully, with bounded escalation | Accepted | 2026-06-15 |
| [0016](0016-three-state-session-with-sidecar-metadata.md) | Model a capture as a three-state session with sidecar metadata | Accepted | 2026-06-16 |
| [0017](0017-input-side-seeking-and-one-second-gop.md) | Cut recordings with input-side seeking and a one-second keyframe interval | Accepted | 2026-06-16 |
| [0018](0018-repo-local-directories-no-config-file.md) | Keep sessions and storage in repo-local directories, with no config file | Accepted | 2026-06-17 |
| [0019](0019-manual-transfer-with-rsync.md) | Transfer recordings manually with rsync | Accepted | 2026-06-17 |
| [0020](0020-makefile-and-systemd-service.md) | Manage the appliance with a Makefile and a systemd service | Accepted | 2026-06-17 |
| [0021](0021-trusted-lan-no-auth-no-tls.md) | Rely on a trusted LAN, with no authentication and no TLS | Accepted | 2026-06-17 |
| [0022](0022-fragmented-session-file-remuxed-at-finalization.md) | Write the session file in fragments and remux it at finalization | Accepted | 2026-06-18 |

## By area

| Area | ADRs |
|---|---|
| Device and SDK | 0001, 0002, 0003, 0004, 0006 |
| Capture and encoding | 0007, 0011, 0014, 0022 |
| Live preview | 0008, 0010, 0011 |
| Sessions and recordings | 0009, 0016, 0017, 0019, 0022 |
| Process and shutdown | 0012, 0015 |
| Repository, testing and process | 0000, 0005, 0013 |
| Deployment, storage and security | 0018, 0020, 0021 |

## Adding a record

1. Take the next unused number.
2. Copy the section layout from ADR-0000: Title, Status, Context, Decision,
   Consequences, Implementation.
3. If the new decision replaces an earlier one, change the earlier record's
   status to "Superseded by ADR-NNNN" and leave the rest of its text as it is.
4. Add a row to the index above.

## Keeping a record current

When a change moves, renames or removes code that a record's Implementation
section names, update that section and its commit line in the same change.
When a change closes a gap, remove the gap from the list.
