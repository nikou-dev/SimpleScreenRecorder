import unittest
from unittest import mock

import numpy as np

from modules import hdrcapture
from modules.hdrcapture import HdrCapture, sdr_white

WHITE = 3.0  # 240 nits
MONITOR = {"width": 4, "height": 2}


def hdr_frame(red, green, blue, shape=(2, 4)):
    """Build a captured frame from sRGB values the way Windows shows them in HDR."""
    srgb = np.array([red, green, blue]) / 255
    linear = np.where(srgb <= 0.04045, srgb / 12.92, ((srgb + 0.055) / 1.055) ** 2.4)
    pixels = np.ones((*shape, 4), np.float16)
    pixels[..., :3] = linear * WHITE
    return mock.Mock(color_format="rgba16f", to_numpy=lambda: pixels)


class HdrTest(unittest.TestCase):
    def capture(self, *frames):
        patcher = mock.patch.object(hdrcapture, "DxgiDuplicationSession")
        self.session = patcher.start().return_value
        self.addCleanup(patcher.stop)
        self.session.acquire_frame.side_effect = frames
        return HdrCapture(1, MONITOR, WHITE)

    def test_colors_match_what_is_shown(self):
        for color in ((0, 0, 0), (128, 128, 128), (255, 255, 255), (200, 40, 80)):
            frame = self.capture(hdr_frame(*color), None).grab()
            difference = frame[0, 0, :3].astype(int) - color[::-1]
            self.assertLessEqual(np.abs(difference).max(), 1, color)

    def test_brighter_than_white_and_invalid_values(self):
        table = hdrcapture.brightness_table(WHITE)
        values = np.array([10, -1, np.inf, np.nan], np.float16).view(np.uint16)
        self.assertEqual(table[values].tolist(), [255, 0, 255, 0])

    def test_unchanged_or_lost_screen_repeats_last_frame(self):
        capture = self.capture(hdr_frame(9, 9, 9), None, RuntimeError, hdr_frame(50, 50, 50))
        self.session.recreate.side_effect = RuntimeError
        capture.grab()[:] = 0  # Drawing on a frame must not change the next one
        self.assertAlmostEqual(int(capture.grab()[0, 0, 0]), 9, delta=1)
        self.assertAlmostEqual(int(capture.grab()[0, 0, 0]), 50, delta=1)

    def test_rotated_monitor_is_not_captured(self):
        self.assertIsNone(self.capture(hdr_frame(9, 9, 9, shape=(4, 2)), None).grab())

    def test_unknown_monitor_is_not_hdr(self):
        self.assertIsNone(sdr_white({}))


if __name__ == "__main__":
    unittest.main()
