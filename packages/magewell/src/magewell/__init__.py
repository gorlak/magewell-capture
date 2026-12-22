"""magewell — ctypes wrapper over the Magewell MWCapture SDK.

Public API::

    import magewell
    from magewell import (read_signal, read_channel_info, read_audio_signal,
                          read_input_status)
    sig = read_signal()
    info = read_channel_info()
    audio = read_audio_signal()
    link = read_input_status()

    # repeated polling on one held handle (see Channel for the trade-offs)
    with magewell.Channel() as ch:
        sig = ch.signal()

Importing this package does not load the library or touch hardware; that happens
lazily on first call. See ``DECISIONS.md`` at the repo root.
"""

from ._sdk import (
    AudioSignal,
    Channel,
    ChannelInfo,
    FamilyID,
    HDMIPixelEncoding,
    InputStatus,
    MWAccessError,
    MWError,
    Signal,
    SignalState,
    VideoColorFormat,
    VideoFrameType,
    VideoInputType,
    VideoQuantizationRange,
    VideoSaturationRange,
    access_ok,
    channel_count,
    find_usb_node,
    read_audio_signal,
    read_channel_info,
    read_input_status,
    read_signal,
)

__all__ = [
    "read_signal",
    "read_channel_info",
    "read_audio_signal",
    "read_input_status",
    "Channel",
    "channel_count",
    "access_ok",
    "find_usb_node",
    "Signal",
    "ChannelInfo",
    "AudioSignal",
    "InputStatus",
    "SignalState",
    "FamilyID",
    "VideoColorFormat",
    "VideoFrameType",
    "VideoInputType",
    "HDMIPixelEncoding",
    "VideoQuantizationRange",
    "VideoSaturationRange",
    "MWError",
    "MWAccessError",
]

__version__ = "0.1.0"
