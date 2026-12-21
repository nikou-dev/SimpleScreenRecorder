import ctypes
import os
import tempfile
import time
import unittest
from unittest import mock

import cv2
import numpy as np

from modules import pyscreenrecorder
from modules.pyscreenrecorder import pyScreenRecorder
from tests.fakes import MONITOR, patch_screen

ARROW, TEXT_BEAM = 32512, 32513  # Standard Windows cursor ids


class ScreenTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "out.mp4")
        self.sct = patch_screen(self)
        self.set_cursor(ARROW, 2020, 150)
        self.previews = []
        self.errors = []
        self.recorder = pyScreenRecorder(self.previews.append, self.errors.append)
        self.recorder.fps = 10

    def open(self):
        self.recorder.open()
        self.addCleanup(self.recorder.close)

    def set_cursor(self, cursor_id, x, y):
        load = ctypes.WinDLL("user32").LoadCursorW
        load.argtypes, load.restype = [ctypes.c_void_p, ctypes.c_void_p], ctypes.c_void_p
        patcher = mock.patch.object(
            pyscreenrecorder, "_get_cursor", return_value=(load(None, cursor_id), x, y)
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def draw(self, background):
        """Draw the cursor on a plain frame; return the changed (rows, columns)."""
        frame = np.full((240, 320, 4), background, np.uint8)
        pyscreenrecorder._draw_cursor(frame, MONITOR)
        return np.nonzero((frame[..., :3] != background).any(axis=2))

    def record(self, seconds=0.5):
        self.recorder.start_recording(self.path)
        time.sleep(seconds)
        return self.recorder.stop_recording()

    def frames(self):
        video = cv2.VideoCapture(self.path)
        frames = []
        while (result := video.read())[0]:
            frames.append(result[1])
        video.release()
        return frames

    def preview(self):
        self.previews.clear()
        self.recorder.preview_wanted.set()
        deadline = time.time() + 5
        while not self.previews and time.time() < deadline:
            time.sleep(0.01)
        return self.previews[-1]

    def test_records_cursor(self):
        self.open()
        self.record()
        frame = self.frames()[-1]
        self.assertGreater(frame[50:80, 100:120].max(), 100)
        self.assertLess(frame[120:, 200:].max(), 20)

    def test_preview_follows_cursor_and_brightness_settings(self):
        self.sct.grab.side_effect = lambda _monitor: np.full((240, 320, 4), 100, np.uint8)
        self.open()
        self.assertGreater(self.preview().max(), 200)
        self.recorder.set_draw_cursor(False)
        self.preview()
        self.assertEqual(np.unique(self.preview()).tolist(), [100])
        for brightness, expected in ((150, 150), (50, 50)):
            self.recorder.brightness = brightness
            self.preview()
            self.assertEqual(np.unique(self.preview()).tolist(), [expected])

    def test_preview_fits_its_size_and_only_comes_when_wanted(self):
        self.recorder.preview_size = (160, 1000)
        self.open()
        self.assertEqual(self.preview().shape, (120, 160, 3))
        self.previews.clear()
        time.sleep(0.2)
        self.assertEqual(self.previews, [])

    def test_recording_twice_and_scaled_down(self):
        self.open()
        self.record()
        self.assertEqual(self.frames()[0].shape, (240, 320, 3))
        self.path = self.path.replace("out", "small")
        self.recorder.height = 121  # Odd sizes are padded by one pixel
        self.record()
        self.assertEqual(self.frames()[0].shape, (122, 162, 3))

    def test_slow_capture_keeps_real_time(self):
        def slow(_monitor):
            time.sleep(0.25)
            return np.zeros((240, 320, 4), np.uint8)

        self.sct.grab.side_effect = slow
        self.open()
        _began, length = self.record(1)
        self.assertEqual(len(self.frames()), round(length * 10))
        self.assertAlmostEqual(length, 1.2, delta=0.35)
        self.assertLess(self.sct.grab.call_count, 9)

    def test_monitor_choice(self):
        second, main = {**MONITOR, "is_primary": False}, {**MONITOR, "is_primary": True}
        self.sct.monitors = [MONITOR, second, main]
        self.recorder.monitor_number = 1
        self.open()
        self.preview()
        self.sct.grab.assert_called_with(second)
        for number in (2, 0, 7):  # 0 and unknown monitors mean the main one
            self.recorder.monitor_number = number
            self.preview()
            self.preview()
            self.sct.grab.assert_called_with(main)

    def test_capture_problem_is_reported_and_retried(self):
        self.sct.grab.side_effect = ValueError("broken")
        self.open()
        self.recorder.preview_wanted.set()
        time.sleep(0.3)
        self.assertEqual(str(self.errors[0]), "broken")
        self.sct.grab.side_effect = lambda _monitor: np.zeros((240, 320, 4), np.uint8)
        self.assertEqual(self.preview().shape, (240, 320, 3))

    def test_does_not_overwrite(self):
        with open(self.path, "w") as file:
            file.write("keep")
        with self.assertRaises(FileExistsError):
            self.recorder.start_recording(self.path)

    def test_unwritable_path_is_reported(self):
        self.open()
        with self.assertRaises(OSError):
            self.recorder.start_recording(self.path.replace("out", "missing/out"))
            time.sleep(1)
            self.recorder.stop_recording()

    def test_cursor_position_is_relative_to_monitor(self):
        rows, columns = self.draw(0)
        self.assertTrue(50 <= rows.min() <= 55 and 100 <= columns.min() <= 105)

    def test_text_beam_is_visible_on_black_and_white(self):
        self.set_cursor(TEXT_BEAM, 2020, 150)
        for background in (0, 255):
            self.assertGreater(len(self.draw(background)[0]), 0)

    def test_cursor_at_edge_or_elsewhere(self):
        self.set_cursor(ARROW, 1920 + 315, 100 + 235)
        self.assertGreater(len(self.draw(0)[0]), 0)
        self.set_cursor(ARROW, 10, 10)
        self.assertEqual(len(self.draw(0)[0]), 0)


if __name__ == "__main__":
    unittest.main()
