# ADR-0006: Grant SDK device access with a udev rule

- **Status:** Accepted
- **Date:** 2026-05-21
- **Recorded:** 2026-12-29, retroactively (see ADR-0000)
- **Sources:** commits `d06f8a3`, `0f6fcc9`; `DECISIONS.md` "Known issues";
  `packages/magewell/udev/70-magewell.rules`; `ATTRIBUTIONS.md`

## Context

The MWCapture SDK reaches the device through two device nodes that only root
can open by default:

- the raw USB node (`/dev/bus/usb/BBB/DDD`), used to open the capture channel;
- the device's HID interface (`/dev/hidrawN`), used for control and status
  transfers such as reading the input signal.

Each one fails differently. Without access to the USB node, opening the channel
fails with `EACCES`. With access to the USB node but not the HID node, the
channel opens and every later SDK call returns `MW_FAILED`.

The capture software should not run as root.

## Decision

We will ship a udev rule, `packages/magewell/udev/70-magewell.rules`, that
gives the `plugdev` group read-write access to any device with Magewell's USB
vendor ID (2935), in both the `usb` and `hidraw` subsystems. The user that runs
the capture must be a member of `plugdev`.

The approach follows the udev rule in ReproNim/reprostim, extended to cover the
HID node.

## History

- 2026-05-21: the rule was installed and removed by two root-level scripts,
  `setup.sh` and `teardown.sh`.
- 2026-06-17: installation moved into the Makefile (`make install`, `make
  run`, `make clean`), and the two scripts were deleted (ADR-0020).

## Consequences

- Nothing runs as root at run time. Installing the rule is a one-time step
  that needs sudo.
- The rule assumes a `plugdev` group exists and that the capture user belongs
  to it. Debian sets that up for the first user. Other distributions may not.
- ffmpeg's capture does not depend on this rule. It uses `/dev/videoN` (group
  `video`) and the ALSA device.
- The rule matches every Magewell device by vendor ID, not only this model.
- `magewell.access_ok()` and the `MWAccessError` exception let callers detect
  missing permissions and print a hint. As of commit `4adadd6` that hint, a
  test message, and the rule file's header still name `./setup.sh`, which no
  longer exists.

## Implementation

As of commit `4adadd6`.

- The rule file has two lines. One matches `SUBSYSTEM=="usb"` with
  `ATTR{idVendor}=="2935"`. The other matches `KERNEL=="hidraw*"` with
  `ATTRS{idVendor}=="2935"`. Both set `MODE="0660"` and `GROUP="plugdev"`.
- The Makefile copies the file to `/etc/udev/rules.d/70-magewell.rules`
  (`UDEV_SRC`, `UDEV_DEST`), then runs `udevadm control --reload` and
  `udevadm trigger` for both subsystems. `make install` always does this.
  `make run` does it only when the file is missing. `make clean` removes the
  file and triggers again.
- In `packages/magewell/src/magewell/_sdk.py`, `find_usb_node()` finds the
  device's USB node through sysfs and `access_ok()` tests it for read-write
  access. `_require_usb_access()` runs before every channel open and raises
  `MWAccessError` with a hint when access is missing.
- **Tests:** `test_usb_setup_has_been_applied` in
  `packages/magewell/tests/test_sdk.py`. It is skipped when no device is
  attached, and fails when one is attached but not writable.
- **Gaps:**
  - The Makefile does not create the `plugdev` group or add the user to it.
  - The access check covers the USB node only. Nothing checks the HID node,
    so the second failure described in the Context is not detected up front.
  - The stale `./setup.sh` references are listed under Consequences.
