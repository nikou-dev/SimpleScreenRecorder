"""
Screen capture with correct brightness for monitors that have HDR turned on.

The normal capture (mss) makes everything Windows draws through HDR, such as videos and
games, too bright there.
"""

import ctypes
import struct

import cv2
import numpy as np
from windows_capture import DxgiDuplicationSession

_user32 = ctypes.WinDLL("user32")

_QDC_ONLY_ACTIVE_PATHS = 2
_GET_TARGET_NAME = 2
_GET_ADVANCED_COLOR_INFO = 9
_GET_SDR_WHITE_LEVEL = 11


def _display_info(kind, size, target):
    """Ask Windows about a display; returns the raw struct after its 20-byte header."""
    buffer = ctypes.create_string_buffer(struct.pack("<iI", kind, size) + target, size)
    if _user32.DisplayConfigGetDeviceInfo(buffer) != 0:
        return bytes(size - 20)
    return buffer.raw[20:]


def sdr_white(monitor):
    """
    Return how bright normal white is on an mss monitor in HDR mode (1.0 = 80 nits, set by
    "SDR content brightness" in Windows), or None if HDR is off.
    """
    path_count, mode_count = ctypes.c_uint32(), ctypes.c_uint32()
    flags = _QDC_ONLY_ACTIVE_PATHS
    _user32.GetDisplayConfigBufferSizes(
        flags, ctypes.byref(path_count), ctypes.byref(mode_count)
    )
    paths = ctypes.create_string_buffer(72 * path_count.value)
    modes = ctypes.create_string_buffer(64 * mode_count.value)
    if _user32.QueryDisplayConfig(
        flags, ctypes.byref(path_count), paths, ctypes.byref(mode_count), modes, None
    ):
        return None
    for i in range(path_count.value):
        target = paths.raw[72 * i + 20 : 72 * i + 32]  # Adapter and display id
        device_path = _display_info(_GET_TARGET_NAME, 420, target)[144:]
        device_path = device_path.decode("utf-16-le", "replace").split("\0")[0]
        if device_path.lower() != monitor.get("unique_id", "").lower():
            continue
        (color_flags,) = struct.unpack_from("<I", _display_info(_GET_ADVANCED_COLOR_INFO, 32, target))
        (level,) = struct.unpack_from("<I", _display_info(_GET_SDR_WHITE_LEVEL, 24, target))
        return level / 1000 if color_flags & 2 and level else None
    return None


def brightness_table(white):
    """Return the 8-bit sRGB value for every possible 16-bit float, with white as 255."""
    values = np.nan_to_num(np.arange(65536, dtype=np.uint16).view(np.float16))
    values = np.clip(values.astype(np.float64) / white, 0, 1)
    srgb = np.where(values <= 0.0031308, values * 12.92, 1.055 * values ** (1 / 2.4) - 0.055)
    return np.round(srgb * 255).astype(np.uint8)


class HdrCapture:
    """Captures an HDR monitor as normal BGRA frames."""

    def __init__(self, monitor_number, monitor, white):
        self._shape = (monitor["height"], monitor["width"], 4)
        self._table = brightness_table(white)
        self._frame = None
        self._session = DxgiDuplicationSession(monitor_number)
        self._update(timeout_ms=500)

    def _update(self, timeout_ms):
        frame = self._session.acquire_frame(timeout_ms)
        if frame is None or frame.color_format != "rgba16f":
            return
        pixels = frame.to_numpy()
        if pixels.shape == self._shape:  # Differs if the monitor is rotated or changes mode
            pixels = cv2.LUT(np.ascontiguousarray(pixels.view(np.uint16)), self._table)
            self._frame = cv2.cvtColor(pixels, cv2.COLOR_RGBA2BGRA)

    def grab(self):
        """Return the newest frame, or None if this monitor cannot be captured this way."""
        try:
            self._update(timeout_ms=0)
        except RuntimeError:  # Lost for a moment, e.g. a permission prompt or mode change
            try:
                self._session.recreate()
            except RuntimeError:
                pass  # Repeat the last frame and try again on the next one
        return None if self._frame is None else self._frame.copy()
