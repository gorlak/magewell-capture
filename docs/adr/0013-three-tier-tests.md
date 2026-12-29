# ADR-0013: Test in three tiers selected by pytest markers

- **Status:** Accepted
- **Date:** 2026-05-23
- **Recorded:** 2026-12-29, retroactively (see ADR-0000)
- **Sources:** commits `93800c8`, `3cfc096`, `d026a97`; `DECISIONS.md` "Test
  strategy"; `AGENTS.md`; `pyproject.toml`; `.github/workflows/test.yml`

## Context

Much of the system depends on hardware that a CI server does not have: the
Magewell device, an NVIDIA GPU and a live HDMI signal. A lot of the logic is
nevertheless pure: building ffmpeg command lines, tracking session state,
reading and writing metadata. Errors there are expensive to find on the
capture box.

The repository is hosted on GitHub and may move to Codeberg, which uses a
different CI system (Woodpecker).

## Decision

We will sort tests into three tiers by what they need, and select tiers with
pytest markers.

| Tier | Marker | Needs | Covers |
|---|---|---|---|
| 1 | none | Nothing | Command builders, state machine, metadata, MP4 structure, SDK struct layouts |
| 2 | `virtual_device` | ffmpeg with software encoders | The monitor end to end, without capture hardware |
| 3 | `device` | Magewell device, NVENC, live signal | Real capture and shutdown behaviour. Run by hand on the capture box. |

We will keep CI portable. The whole contract is a few shell commands: build the
native library, run `uv sync`, run `uv run pytest` with a marker expression.
The workflow uses no marketplace actions other than `actions/checkout` and no
GitHub-specific APIs, and it installs uv with pipx.

`AGENTS.md` requires tier 1 to pass before any commit.

## History

- 2026-05-23: tiers defined. Tier 2 was designed around the kernel modules
  `v4l2loopback` and `snd-aloop`, feeding a test clip through virtual devices.
- 2026-06-16: `monitor.py` gained a `--synthetic` flag, which replaces the
  V4L2 and ALSA inputs with ffmpeg's built-in test sources and replaces NVENC
  with `libx264`. The tier 2 tests were written against this flag. In the same
  commit the CI marker expression changed from `not virtual_device and not
  device` to `not device`, so CI has run tier 2 since then.

## Consequences

- Most regressions are caught without hardware, in CI and before each commit.
- Behaviour that depends on real hardware (USB timing, ALSA overruns, NVENC,
  audio-video sync) is verified only by hand on the capture box.
- Synthetic mode is a code path in the production script that exists for
  testing.
- The description of tier 2 is inconsistent as of commit `4adadd6`.
  `AGENTS.md` and the marker text in `pyproject.toml` still say tier 2 needs
  the loopback kernel modules and does not run in CI. The tests use synthetic
  mode, and CI runs them.
- The original plan for tier 2 also included a committed test clip in
  `tests/fixtures/`. It was never added. Synthetic mode generates its own
  input.

## Implementation

As of commit `4adadd6`.

- The markers are declared under `[tool.pytest.ini_options]` in the root
  `pyproject.toml`, which also sets `asyncio_mode = "auto"`.
- Tier 1, no marker: `tests/test_capture_shared.py`,
  `tests/test_state_machine.py`, `tests/test_meta.py`,
  `tests/test_monitor.py`, `tests/test_websocket.py`, `tests/test_fmp4.py`
  (skipped when ffmpeg is not installed) and the layout tests in
  `packages/magewell/tests/test_sdk.py`.
- Tier 2: the four tests in `tests/test_virtual_device.py`. Each starts
  `monitor.py --synthetic` as a subprocess.
- Tier 3: the two tests in `tests/test_shutdown.py`.
- Synthetic mode is the `--synthetic` flag in `main()` of
  `scripts/monitor.py`, carried by `AppContext.synthetic`. It uses
  `SYNTHETIC_SIGNAL`, `build_lavfi_input_args()` and
  `build_software_encode_args()` from `scripts/capture_shared.py`.
- CI is `.github/workflows/test.yml`: install system packages with apt,
  `pipx install uv`, Python 3.13, `packages/magewell/build_lib.sh`,
  `uv sync`, then `uv run pytest -m "not device" -v`.
- The command `AGENTS.md` requires before a commit is
  `uv run pytest -m "not virtual_device and not device" -v`.
- **Gaps:** the device tests in `packages/magewell/tests/test_sdk.py` do not
  carry the `device` marker. They are skipped when no device is attached, so
  on a machine with a device they run in every tier. On such a machine tier 1
  is not hardware-independent: `test_usb_setup_has_been_applied` fails until
  the udev rule is installed (ADR-0006).
