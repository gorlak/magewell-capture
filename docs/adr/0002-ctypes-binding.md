# ADR-0002: Bind the SDK with ctypes

- **Status:** Accepted
- **Date:** 2026-05-21
- **Recorded:** 2026-12-29, retroactively (see ADR-0000)
- **Sources:** commit `d06f8a3`; `DECISIONS.md` "Architecture decisions" §2;
  `packages/magewell/src/magewell/_sdk.py`

## Context

The signal probe (ADR-0001) needs to call a handful of C functions in
Magewell's `libMWCapture` from Python. When the decision was made the surface
was seven functions and one struct. The two candidates were Python's built-in
`ctypes` module and a compiled extension module such as pybind11.

## Decision

We will bind the SDK with `ctypes`. The package `magewell` declares the C
types, struct layouts and function prototypes by hand, copied from the vendored
SDK headers. The shared library is loaded on first use, so importing the
package does not load native code or touch hardware.

We will move to a compiled binding only if the bound surface grows
substantially.

## Consequences

- The binding needs no compile step and does not depend on the Python version.
- Struct layouts are maintained by hand. The SDK headers wrap their structs in
  `#pragma pack(1)`, so every mirrored struct sets `_pack_ = 1`. A mismatch
  would silently misread fields.
- To catch such a mismatch, unit tests in `packages/magewell/tests/test_sdk.py`
  assert each struct's size and field offsets against constants taken from the
  headers. These tests need no hardware.
- Upgrading the SDK means re-checking every mirrored definition against the
  new headers.
- The bound surface has since grown to ten functions (channel information and
  audio signal status were added). The public API is `read_signal`,
  `read_channel_info`, `read_audio_signal`, `channel_count`, `access_ok` and
  `find_usb_node`, with errors raised as `MWError` or `MWAccessError`.

## Implementation

As of commit `4adadd6`.

- `packages/magewell/src/magewell/_sdk.py` holds the whole binding. Three
  structs mirror the SDK headers with `_pack_ = 1`:
  `MWCAP_VIDEO_SIGNAL_STATUS` (58 bytes), `MWCAP_CHANNEL_INFO` (224 bytes) and
  `MWCAP_AUDIO_SIGNAL_STATUS` (33 bytes).
- `_bind()` declares the argument and return types of the ten SDK functions.
  `_get_lib()` loads `_lib/libMWCapture.so` the first time a function is
  needed. A library that cannot be loaded raises `MWError` with a message
  naming `build_lib.sh`.
- Results are returned as the Python classes `Signal`, `ChannelInfo` and
  `AudioSignal`, with enums for signal state, colour format, quantization
  range, saturation range and frame type. `__init__.py` re-exports the public
  names.
- **Tests:** in `packages/magewell/tests/test_sdk.py`,
  `test_video_signal_is_byte_packed`, `test_video_signal_size`,
  `test_video_signal_field_offsets`, `test_channel_info_size` and
  `test_audio_signal_size` check the layouts against the `SIZEOF_*`
  constants. `test_library_loads_and_binds` loads the built library and needs
  no device.
- **Gaps:** field offsets are checked for the video struct only. The
  channel-info and audio structs are checked by total size alone.
