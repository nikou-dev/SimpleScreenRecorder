import os
import tempfile
import unittest
from unittest import mock

from modules.audiorecorder import AudioRecorder


def device(index, **channels):
    return {"index": index, "defaultSampleRate": 48000.0, "maxInputChannels": 2, **channels}


class MuteTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.paths = [os.path.join(tmp.name, name) for name in ("headphones.wav", "mic.wav")]
        patcher = mock.patch("modules.audiorecorder.pyaudio.PyAudio")
        self.pa = patcher.start().return_value
        self.addCleanup(patcher.stop)
        self.pa.get_default_wasapi_device.side_effect = lambda d_out=False, d_in=False: device(
            1 if d_out else 2
        )
        self.pa.get_wasapi_loopback_analogue_by_dict.return_value = device(3)
        self.audio = AudioRecorder()
        self.addCleanup(self.audio.stop)

    def opened(self):
        """Return the devices sound was requested from."""
        calls = [call.kwargs for call in self.pa.open.call_args_list]
        return [call["input_device_index"] for call in calls if call.get("input")]

    def hear(self):
        """Deliver loud sound from the last opened device."""
        self.pa.open.call_args.kwargs["stream_callback"](b"\x00\x40" * 200, 100, None, 0)

    def test_both_are_recorded(self):
        self.audio.start(*self.paths)
        self.assertEqual(self.opened(), [3, 2])

    def test_muted_devices_are_never_opened(self):
        self.audio.set_muted("input", True)
        self.audio.start(*self.paths)
        self.assertEqual(self.opened(), [3])
        self.assertEqual(list(self.audio.start_times), self.paths[:1])
        self.assertFalse(os.path.exists(self.paths[1]))
        self.audio.stop()

        self.pa.open.reset_mock()
        self.audio.set_muted("output", True)
        self.audio.start(*(path + "2" for path in self.paths))
        self.pa.open.assert_not_called()

    def test_unmuting_starts_the_device_once(self):
        self.audio.set_muted("input", True)
        self.audio.set_muted("input", False)
        self.assertEqual(self.opened(), [])  # Not recording yet
        self.audio.set_muted("input", True)
        self.audio.start(*self.paths)
        for muted in (False, True, False):
            self.audio.set_muted("input", muted)
        self.assertEqual(self.opened(), [3, 2])
        self.audio.stop()
        self.assertEqual(os.path.getsize(self.paths[1]), 44)  # Only the header

    def test_muting_later_records_silence(self):
        self.audio.start(*self.paths)
        self.hear()
        self.audio.set_muted("input", True)
        self.hear()
        self.audio.stop()
        with open(self.paths[1], "rb") as file:
            sound = file.read()[44:]
        self.assertEqual(sound, b"\x00\x40" * 200 + bytes(400))


if __name__ == "__main__":
    unittest.main()
