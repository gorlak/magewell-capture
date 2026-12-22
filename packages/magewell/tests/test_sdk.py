"""Tests for the magewell ctypes binding.

Three layers:
  * layout tests  — no hardware; tripwire for struct/type mirroring vs the SDK.
  * setup test    — verifies the one-time privileged setup (udev rule).
  * device tests  — talk to the real Magewell; auto-skip if none present.
"""
from __future__ import annotations

import ctypes
import os

import pytest

import magewell
from magewell import _sdk
from magewell._sdk import (
    MWCAP_AUDIO_SIGNAL_STATUS,
    MWCAP_CHANNEL_INFO,
    MWCAP_HDMI_SPECIFIC_STATUS,
    MWCAP_INPUT_SPECIFIC_STATUS,
    MWCAP_VIDEO_SIGNAL_STATUS,
    HDMIPixelEncoding,
    SignalState,
    VideoInputType,
)


# --------------------------------------------------------------------------- #
# Layout tests — struct size / offset tripwires (no hardware)
# --------------------------------------------------------------------------- #

def test_video_signal_is_byte_packed():
    assert MWCAP_VIDEO_SIGNAL_STATUS._pack_ == 1


def test_video_signal_size():
    assert ctypes.sizeof(MWCAP_VIDEO_SIGNAL_STATUS) == _sdk.SIZEOF_VIDEO_SIGNAL_STATUS == 58


@pytest.mark.parametrize("field,offset", [
    ("state", 0), ("cx", 12), ("cy", 16),
    ("bInterlaced", 28), ("dwFrameDuration", 29),
    ("bSegmentedFrame", 41), ("satRange", 54),
])
def test_video_signal_field_offsets(field, offset):
    assert getattr(MWCAP_VIDEO_SIGNAL_STATUS, field).offset == offset


def test_channel_info_size():
    assert MWCAP_CHANNEL_INFO._pack_ == 1
    assert ctypes.sizeof(MWCAP_CHANNEL_INFO) == _sdk.SIZEOF_CHANNEL_INFO == 224


def test_audio_signal_size():
    assert MWCAP_AUDIO_SIGNAL_STATUS._pack_ == 1
    assert ctypes.sizeof(MWCAP_AUDIO_SIGNAL_STATUS) == _sdk.SIZEOF_AUDIO_SIGNAL_STATUS == 33


# Offsets below were measured with gcc against the vendored headers
# (MWCaptureExtension.h under #pragma pack(1)).

def test_input_specific_status_size():
    assert MWCAP_INPUT_SPECIFIC_STATUS._pack_ == 1
    assert ctypes.sizeof(MWCAP_INPUT_SPECIFIC_STATUS) == _sdk.SIZEOF_INPUT_SPECIFIC_STATUS == 61


@pytest.mark.parametrize("field,offset", [
    ("bValid", 0), ("dwVideoInputType", 1), ("u", 5),
])
def test_input_specific_status_offsets(field, offset):
    assert getattr(MWCAP_INPUT_SPECIFIC_STATUS, field).offset == offset


def test_hdmi_specific_status_size():
    assert MWCAP_HDMI_SPECIFIC_STATUS._pack_ == 1
    assert ctypes.sizeof(MWCAP_HDMI_SPECIFIC_STATUS) == _sdk.SIZEOF_HDMI_SPECIFIC_STATUS == 47


@pytest.mark.parametrize("field,offset", [
    ("bHDMIMode", 0), ("bEncrypted", 1), ("byBitDepth", 2), ("pixelEncoding", 3),
    ("byVIC", 7), ("bITContent", 8), ("videoTiming", 12),
])
def test_hdmi_specific_status_offsets(field, offset):
    assert getattr(MWCAP_HDMI_SPECIFIC_STATUS, field).offset == offset


def _raw_input_status(**hdmi) -> MWCAP_INPUT_SPECIFIC_STATUS:
    iss = MWCAP_INPUT_SPECIFIC_STATUS()
    iss.bValid = True
    iss.dwVideoInputType = VideoInputType.HDMI
    for k, v in hdmi.items():
        setattr(iss.u.hdmiStatus, k, v)
    return iss


def test_decode_input_status_hdmi():
    raw = _raw_input_status(bHDMIMode=True, bEncrypted=False, byBitDepth=8,
                            pixelEncoding=HDMIPixelEncoding.RGB_444, byVIC=16)
    st = _sdk._decode_input_status(raw)
    assert st.is_hdmi and st.hdmi_mode and not st.link_encrypted
    assert st.bit_depth == 8 and st.vic == 16
    assert st.pixel_encoding is HDMIPixelEncoding.RGB_444
    assert str(st) == "HDMI RGB_444 8-bit VIC 16"


def test_decode_input_status_encrypted_flag():
    st = _sdk._decode_input_status(_raw_input_status(bHDMIMode=True, bEncrypted=True))
    assert st.link_encrypted


def test_decode_input_status_invalid_ignores_union_garbage():
    raw = _raw_input_status(bHDMIMode=True, bEncrypted=True, byBitDepth=96, byVIC=239)
    raw.bValid = False
    st = _sdk._decode_input_status(raw)
    assert not st.valid and not st.is_hdmi
    assert not st.link_encrypted and st.vic == 0
    assert str(st) == "<no input>"


def test_decode_unknown_enum_values_do_not_raise():
    raw = _raw_input_status(bHDMIMode=True, pixelEncoding=77)
    assert _sdk._decode_input_status(raw).pixel_encoding == 77
    vss = MWCAP_VIDEO_SIGNAL_STATUS()
    vss.state = 9
    assert str(_sdk._decode_video_signal(vss)) == "<9>"


def test_library_loads_and_binds():
    lib = _sdk._get_lib()
    assert lib.MWGetVideoSignalStatus.restype is ctypes.c_int
    assert lib.MWGetAudioSignalStatus.restype is ctypes.c_int
    assert lib.MWGetChannelInfo.restype is ctypes.c_int
    assert lib.MWGetInputSpecificStatus.restype is ctypes.c_int


# --------------------------------------------------------------------------- #
# Setup verification
# --------------------------------------------------------------------------- #

def test_usb_setup_has_been_applied():
    node = _sdk.find_usb_node()
    if node is None:
        pytest.skip("no Magewell USB device present")
    assert os.access(node, os.W_OK), (
        f"{node} is not writable: the one-time privileged setup has not been run. "
        f"Run 'sudo ./setup.sh' to install the udev rule (see README)."
    )


# --------------------------------------------------------------------------- #
# Device tests
# --------------------------------------------------------------------------- #

def _device_present() -> bool:
    try:
        return magewell.channel_count() >= 1
    except Exception:
        return False


_skip_without_device = pytest.mark.skipif(
    not _device_present(), reason="no Magewell capture device present"
)


def requires_device(fn):
    """Tier 3 (``device`` marker, deselected by ``-m "not device"``) and
    auto-skipped when no device is attached. The marker matters on a box where
    monitor.py is running: it holds the SDK channel, so queries from another
    process (pytest) fail with MW_FAILED. See magewell.Channel."""
    return pytest.mark.device(_skip_without_device(fn))


@requires_device
def test_channel_count_positive():
    assert magewell.channel_count() >= 1


@requires_device
def test_read_signal_returns_valid_state():
    sig = magewell.read_signal()
    assert isinstance(sig, magewell.Signal)
    assert sig.state in set(SignalState)


@requires_device
def test_read_signal_index_out_of_range_raises():
    n = magewell.channel_count()
    with pytest.raises(magewell.MWError):
        magewell.read_signal(index=n + 5)


@requires_device
def test_locked_signal_is_sane():
    sig = magewell.read_signal()
    if not sig.locked:
        pytest.skip(f"no locked signal (state={sig.state.name})")
    assert 0 < sig.width <= 2048
    assert 0 < sig.height <= 2160
    assert sig.fps > 0
    assert sig.frame_duration_100ns > 0
    assert sig.fps == pytest.approx(10_000_000 / sig.frame_duration_100ns, rel=1e-3)
    assert isinstance(sig.interlaced, bool)
    assert isinstance(sig.segmented_frame, bool)
    assert isinstance(sig.color_format, magewell.VideoColorFormat)
    assert isinstance(sig.quant_range, magewell.VideoQuantizationRange)
    assert isinstance(sig.sat_range, magewell.VideoSaturationRange)
    assert isinstance(sig.frame_type, magewell.VideoFrameType)


@requires_device
def test_read_channel_info():
    info = magewell.read_channel_info()
    assert isinstance(info, magewell.ChannelInfo)
    assert isinstance(info.family, magewell.FamilyID)
    assert len(info.serial_no) > 0
    assert len(info.product_name) > 0


@requires_device
def test_read_audio_signal():
    audio = magewell.read_audio_signal()
    assert isinstance(audio, magewell.AudioSignal)
    assert isinstance(audio.lpcm, bool)
    assert isinstance(audio.channel_status_raw, bytes)
    assert len(audio.channel_status_raw) == 24
    if audio.sample_rate:
        assert audio.bits_per_sample > 0


@requires_device
def test_read_input_status():
    st = magewell.read_input_status()
    assert isinstance(st, magewell.InputStatus)
    assert isinstance(st.link_encrypted, bool)
    if st.is_hdmi:
        assert st.bit_depth in (8, 10, 12, 16)


@requires_device
def test_channel_polls_on_one_handle():
    with magewell.Channel() as ch:
        assert ch.is_open
        first, second = ch.signal(), ch.signal()
        assert isinstance(first, magewell.Signal) and isinstance(second, magewell.Signal)
        assert isinstance(ch.input_status(), magewell.InputStatus)
        assert isinstance(ch.audio_signal(), magewell.AudioSignal)
    assert not ch.is_open
