import ctypes
import os
import subprocess
import threading
from ctypes import wintypes

import cv2
import imageio_ffmpeg
import numpy as np
import mss
import time

from modules.hdrcapture import HdrCapture, sdr_white

# shortcut: Windows only, use mss's with_cursor option if Linux support is needed
_user32 = ctypes.WinDLL("user32")
_gdi32 = ctypes.WinDLL("gdi32")

_CURSOR_SHOWING = 1
_DI_NORMAL = 3
_REACH = 256  # Pixels drawn on each side of the hotspot; the largest Windows cursor is 256


class _CursorInfo(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hCursor", wintypes.HANDLE),
        ("pos", wintypes.POINT),
    ]


class _IconInfo(ctypes.Structure):
    _fields_ = [
        ("fIcon", wintypes.BOOL),
        ("xHotspot", wintypes.DWORD),
        ("yHotspot", wintypes.DWORD),
        ("hbmMask", wintypes.HBITMAP),
        ("hbmColor", wintypes.HBITMAP),
    ]


# Handles are pointer-sized, so ctypes needs the signatures on 64-bit Windows
_user32.GetCursorInfo.argtypes = [ctypes.POINTER(_CursorInfo)]
_user32.GetIconInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(_IconInfo)]
_user32.DrawIconEx.argtypes = [
    wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.HANDLE, ctypes.c_int,
    ctypes.c_int, wintypes.UINT, wintypes.HBRUSH, wintypes.UINT,
]
_gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
_gdi32.CreateCompatibleDC.restype = wintypes.HDC
_gdi32.CreateDIBSection.argtypes = [
    wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
    ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
]
_gdi32.CreateDIBSection.restype = wintypes.HBITMAP
_gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
_gdi32.SelectObject.restype = wintypes.HGDIOBJ
_gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
_gdi32.DeleteDC.argtypes = [wintypes.HDC]


def _get_cursor():
    """Return the visible cursor as (handle, x, y), or None if it is hidden."""
    info = _CursorInfo(cbSize=ctypes.sizeof(_CursorInfo))
    if not _user32.GetCursorInfo(ctypes.byref(info)) or info.flags != _CURSOR_SHOWING:
        return None
    return info.hCursor, info.pos.x, info.pos.y


def _draw_cursor(frame, monitor):
    """Draw the current cursor onto a BGRA frame captured from monitor."""
    cursor = _get_cursor()
    if cursor is None:
        return
    handle, x, y = cursor
    left = x - monitor["left"] - _REACH
    top = y - monitor["top"] - _REACH
    size = 2 * _REACH
    x0, x1 = max(left, 0), min(left + size, frame.shape[1])
    y0, y1 = max(top, 0), min(top + size, frame.shape[0])
    if x0 >= x1 or y0 >= y1:
        return  # Cursor is on another monitor

    icon = _IconInfo()
    if not _user32.GetIconInfo(handle, ctypes.byref(icon)):
        return  # The app destroyed this cursor since we asked for it
    # Windows blends onto the pixels itself, so inverting cursors (text beam) look right too
    dc = _gdi32.CreateCompatibleDC(None)
    bitmap = None
    try:
        # BITMAPINFOHEADER: 32-bit, negative height means top-down like the frame
        header = np.array([40, size, -size, 1 | 32 << 16, 0, 0, 0, 0, 0, 0], np.int32)
        bits = ctypes.c_void_p()
        bitmap = _gdi32.CreateDIBSection(
            dc, header.ctypes.data, 0, ctypes.byref(bits), None, 0
        )
        if not bitmap:
            raise OSError("Could not create a bitmap for the mouse cursor")
        previous = _gdi32.SelectObject(dc, bitmap)
        buffer = (ctypes.c_uint8 * (size * size * 4)).from_address(bits.value)
        pixels = np.frombuffer(buffer, np.uint8).reshape(size, size, 4)
        patch = pixels[y0 - top : y1 - top, x0 - left : x1 - left]
        patch[:] = frame[y0:y1, x0:x1]
        _user32.DrawIconEx(
            dc, _REACH - icon.xHotspot, _REACH - icon.yHotspot, handle, 0, 0, 0, None, _DI_NORMAL
        )
        _gdi32.GdiFlush()
        frame[y0:y1, x0:x1] = patch
        _gdi32.SelectObject(dc, previous)
    finally:
        for obj in (bitmap, icon.hbmMask, icon.hbmColor):
            if obj:
                _gdi32.DeleteObject(obj)
        _gdi32.DeleteDC(dc)


# ffmpeg options for each codec
VIDEO_CODECS = {
    "h264": ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "20"],  # Plays almost anywhere
    "h265": ["-c:v", "libx265", "-preset", "ultrafast", "-crf", "24", "-x265-params", "log-level=error"],
    "mpeg4": ["-c:v", "mpeg4", "-q:v", "4"],  # For old players
}


def compressed_codec(codec, quality):
    """Return ffmpeg options for a small file; quality is 0 (smallest) to 100 (best)."""
    crf = 40 - quality // 5
    if codec == "h265":
        return ["-c:v", "libx265", "-preset", "superfast", "-crf", str(crf), "-x265-params", "log-level=error"]
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf)]


class _Encoder:
    """Writes frames to a video file at a constant rate, in real time."""

    def __init__(self, filename, width, height, fps, codec, compressed_filename, compression):
        self.filename = filename
        self.size = width, height
        self.fps = fps
        self.start_time = None  # When the first frame was captured
        self.written = 0
        self.started = threading.Event()
        command = [
            imageio_ffmpeg.get_ffmpeg_exe(), "-n", "-loglevel", "error",
            "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{width}x{height}",
            "-r", str(fps), "-i", "-",
            *self._output(filename, codec, VIDEO_CODECS[codec]),
        ]
        if compression:
            small = compression["height"]
            command += self._output(
                compressed_filename,
                compression["codec"],
                compressed_codec(compression["codec"], compression["quality"]),
                f"scale=-2:{small}:flags=area," if 0 < small < height else "",
            )
        self._process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )

    @staticmethod
    def _output(filename, codec, codec_options, scale=""):
        # Apple players require this tag
        tag = ["-tag:v", "hvc1"] if codec == "h265" and filename.lower().endswith(".mp4") else []
        return [
            # These codecs need even dimensions; bt709 is the color standard players assume for HD
            "-map", "0:v", "-vf", f"{scale}pad=ceil(iw/2)*2:ceil(ih/2)*2,scale=out_color_matrix=bt709,"
            "setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709",
            "-pix_fmt", "yuv420p", *codec_options, *tag, filename,
        ]

    def next_frame_time(self):
        return 0 if self.start_time is None else self.start_time + self.written / self.fps

    def write(self, frame, captured_at):
        if self.start_time is None:
            self.start_time = captured_at
        if (frame.shape[1], frame.shape[0]) != self.size:
            frame = cv2.resize(frame, self.size, interpolation=cv2.INTER_AREA)
        # Repeat the frame if capture fell behind, to stay in sync with the audio
        due = int((time.perf_counter() - self.start_time) * self.fps) + 1
        for _ in range(max(1, due - self.written)):
            self._process.stdin.write(frame.data)
            self.written += 1
        self.started.set()

    def close(self):
        errors = self._process.communicate()[1].decode(errors="replace")
        if self._process.returncode != 0:
            raise OSError(f"Could not write video {self.filename}: {errors}")


class pyScreenRecorder:
    """
    Captures a monitor in the background, for a live preview and for recording.

    Attributes that also apply while recording:
        mouse (bool): Whether to capture the mouse cursor.
        brightness (int): Percent, 100 leaves the picture unchanged.

    Attributes that apply from the next recording on:
        fps (int): Frames per second.
        height (int): Height to scale the video down to, 0 for the original size.
        codec (str): One of VIDEO_CODECS.
        compression (dict): None, or the "codec" (h264 or h265), "quality" (0 to 100) and
            "height" (0 for the video's own) of a compressed copy made at the same time.

    monitor_number (int): Monitor to capture, 0 for the main one.
    preview_size (tuple): Largest (width, height) of preview frames.
    preview_wanted (Event): Set this to get one more preview frame.
    on_preview, on_error: Called from the capture thread with a BGR frame / an exception.
    """

    PREVIEW_FPS = 30

    def __init__(self, on_preview=lambda frame: None, on_error=lambda error: None):
        self.monitor_number = 0
        self.mouse = True
        self.brightness = 100
        self.fps = 30
        self.height = 0
        self.codec = "h264"
        self.compression = None
        self.preview_size = (960, 540)
        self.preview_wanted = threading.Event()
        self.on_preview = on_preview
        self.on_error = on_error
        self._size = None  # Of the captured monitor
        self._ready = threading.Event()
        self._closing = threading.Event()
        self._encoder = None
        self._lock = threading.Lock()  # Guards _encoder
        self._thread = threading.Thread(target=self._run, daemon=True)

    @staticmethod
    def list_monitors():
        """Return each monitor's number, width, height and whether it is the main one."""
        with mss.MSS() as sct:
            return [
                {
                    "monitor": number,
                    "width": monitor["width"],
                    "height": monitor["height"],
                    "main": monitor.get("is_primary", False),
                }
                for number, monitor in enumerate(sct.monitors)
                if number > 0  # mss puts all monitors combined at 0
            ]

    def set_draw_cursor(self, enabled):
        """Show (True) or hide (False) the mouse cursor; also works while recording."""
        self.mouse = enabled

    def open(self):
        """Start capturing in the background."""
        self._thread.start()

    def close(self):
        """Stop capturing for good."""
        self._closing.set()
        self._thread.join()

    def start_recording(self, filename, compressed_filename=None):
        """
        Record to a new file until stop_recording() is called. compressed_filename is for
        the compressed copy, if compression is set.
        """
        if self.codec not in VIDEO_CODECS:
            raise ValueError(f"Unsupported codec: {self.codec}. Supported codecs: {[*VIDEO_CODECS]}")
        if os.path.exists(filename):
            raise FileExistsError(f"Output file already exists: {filename}")
        if not self._ready.wait(5):
            raise OSError("The screen could not be captured")
        width, height = self._size
        if 0 < self.height < height:
            width, height = round(width * self.height / height), self.height
        encoder = _Encoder(
            os.path.abspath(filename), width, height, self.fps, self.codec,
            compressed_filename, self.compression,
        )
        with self._lock:
            self._encoder = encoder
        if not encoder.started.wait(10):
            self.stop_recording()
            raise OSError("The recording did not start")

    def stop_recording(self):
        """Finish the video and return (time of the first frame, length in seconds)."""
        with self._lock:
            encoder, self._encoder = self._encoder, None
        encoder.close()
        return encoder.start_time, encoder.written / encoder.fps

    def _run(self):
        while not self._closing.is_set():
            try:
                self._capture(self.monitor_number)
            except Exception as error:
                self.on_error(error)
                self._closing.wait(1)  # Then try again

    @staticmethod
    def _find_monitor(number):
        """Return (number, monitor, HDR white level) as Windows has it set up right now."""
        with mss.MSS() as sct:
            monitors = sct.monitors
        if not 0 < number < len(monitors):
            # Windows does not always number the main monitor 1
            number = next((i for i, m in enumerate(monitors) if m.get("is_primary")), 1)
        return number, monitors[number], sdr_white(monitors[number])

    def _capture(self, wanted_number):
        """Capture until another monitor is chosen or this one's display settings change."""
        setup = self._find_monitor(wanted_number)
        number, monitor, white = setup
        hdr = HdrCapture(number, monitor, white) if white else None
        self._size = monitor["width"], monitor["height"]
        self._ready.set()
        frame = None
        last_preview = 0
        next_check = time.perf_counter() + 2
        with mss.MSS() as sct:
            while not self._closing.is_set() and self.monitor_number == wanted_number:
                encoder = self._encoder
                if encoder:
                    due = encoder.next_frame_time()
                elif self.preview_wanted.wait(0.1):
                    due = last_preview + 1 / self.PREVIEW_FPS
                else:
                    continue  # Nobody is watching, e.g. the window is minimized
                time.sleep(max(0, due - time.perf_counter()))

                now = time.perf_counter()
                if now > next_check:
                    if self._find_monitor(wanted_number) != setup:
                        return
                    next_check = now + 2

                captured = hdr.grab() if hdr else None
                try:
                    if captured is None:
                        captured = np.array(sct.grab(monitor))
                except mss.ScreenShotError:  # E.g. while Windows shows a permission prompt
                    if frame is None:
                        time.sleep(0.1)
                        continue
                else:
                    if self.mouse:
                        _draw_cursor(captured, monitor)
                    frame = cv2.cvtColor(captured, cv2.COLOR_BGRA2BGR)
                    if self.brightness != 100:
                        levels = np.arange(256) * self.brightness / 100
                        frame = cv2.LUT(frame, np.clip(levels, 0, 255).astype(np.uint8))

                with self._lock:  # Keeps stop_recording() from closing it mid-frame
                    if self._encoder:
                        try:
                            self._encoder.write(frame, now)
                        except OSError as error:  # E.g. the disk is full
                            self.on_error(error)
                            self._closing.wait(0.5)

                if self.preview_wanted.is_set() and now - last_preview >= 0.9 / self.PREVIEW_FPS:
                    self.preview_wanted.clear()
                    last_preview = now
                    scale = min(
                        self.preview_size[0] / frame.shape[1],
                        self.preview_size[1] / frame.shape[0],
                        1,
                    )
                    size = [max(1, round(n * scale)) for n in (frame.shape[1], frame.shape[0])]
                    self.on_preview(cv2.resize(frame, size, interpolation=cv2.INTER_AREA))
