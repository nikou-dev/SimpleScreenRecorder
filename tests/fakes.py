"""Stand-ins, so the tests never record the real screen or real sound."""

import time
import wave
from unittest import mock

import numpy as np

from modules.audiorecorder import AudioRecorder

RATE = 48000
MONITOR = {"left": 1920, "top": 100, "width": 320, "height": 240}


def patch_screen(test, color=0):
    """Replace mss with a plain 320x240 screen."""
    sct = mock.MagicMock()
    sct.__enter__.return_value = sct
    sct.monitors = [MONITOR, MONITOR]
    sct.grab.side_effect = lambda _monitor: np.full((240, 320, 4), color, np.uint8)
    patcher = mock.patch("mss.MSS", return_value=sct)
    patcher.start()
    test.addCleanup(patcher.stop)
    return sct


class FakeAudio(AudioRecorder):
    """Writes a tone per device instead of recording real ones."""

    seconds = 4
    late = 0  # Seconds the microphone starts after the headphones
    tones = (1000, 2000)
    devices = {12: "Headphones"}, {14: "Microphone"}

    @classmethod
    def list_devices(cls):
        return cls.devices

    def start(self, *filenames):
        tracks = [
            (filename, tone)
            for filename, tone, muted in zip(filenames, self.tones, self._muted.values())
            if not muted
        ]
        filenames = [filename for filename, _ in tracks]
        now = time.perf_counter()
        self.start_times = dict(zip(filenames, (now, now + self.late)))
        for filename, tone in tracks:
            samples = np.sin(np.arange(self.seconds * RATE) * 2 * np.pi * tone / RATE) * 8000
            with wave.open(filename, "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(RATE)
                wav.writeframes(samples.astype(np.int16).tobytes())

    def stop(self):
        pass
