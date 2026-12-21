import json
import os
import tempfile
import time
import unittest
from unittest import mock

os.environ["QT_QPA_PLATFORM"] = "offscreen"  # No windows pop up during the tests

from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QPushButton, QSlider

from modules import settings
from modules.app import MainWindow
from tests.fakes import FakeAudio, patch_screen


class SettingsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "new folder", "settings.json")

    def write(self, text):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as file:
            file.write(text)

    def test_round_trip(self):
        changed = {**settings.DEFAULTS, "input_device": "Mikrofón", "fps": 60}
        settings.save(self.path, changed)
        self.assertEqual(settings.load(self.path), changed)

    def test_missing_or_broken_file_gives_defaults(self):
        self.assertEqual(settings.load(self.path), settings.DEFAULTS)
        for text in ("{broken", "[]", "\x00"):
            self.write(text)
            self.assertEqual(settings.load(self.path), settings.DEFAULTS)

    def test_only_invalid_values_are_replaced(self):
        self.write(json.dumps(
            {"fps": 60, "brightness": 900, "output_volume": True, "format": "exe", "extra": 1}
        ))
        self.assertEqual(settings.load(self.path), {**settings.DEFAULTS, "fps": 60})


class AppTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = tmp.name
        patch_screen(self, color=90)
        for target in ("modules.app.AudioRecorder", "modules.recorder.AudioRecorder"):
            patcher = mock.patch(target, FakeAudio)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch(
            "modules.app.default_output_folder", return_value=os.path.join(self.folder, "output")
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.window = self.open()

    def open(self):
        window = MainWindow(self.folder)
        window.show()
        self.addCleanup(self.close, window)
        return window

    def close(self, window):
        window.close()
        self.wait(lambda: not window.isVisible())

    def wait(self, condition, seconds=15):
        deadline = time.time() + seconds
        while not condition():
            self.assertLess(time.time(), deadline, "Took too long")
            self.app.processEvents()
            time.sleep(0.005)

    def named(self, kind, name):
        return next(w for w in self.window.findChildren(kind) if w.accessibleName() == name)

    def choose(self, value):
        """Pick an option in whichever dropdown has it, as a user would."""
        for box in self.window.findChildren(QComboBox):
            if box.findData(value) >= 0:
                box.setCurrentIndex(box.findData(value))
                box.activated.emit(box.currentIndex())
                return
        self.fail(f"No option {value}")

    def test_preview_appears(self):
        self.wait(lambda: self.window.preview._frame is not None)

    def test_changes_apply_and_are_remembered(self):
        audio, video = self.window.recorder.audio, self.window.recorder.video
        self.named(QSlider, "Headphones volume").setValue(40)
        self.assertEqual(audio.output_gain, 0.4)
        mute = self.named(QPushButton, "Mute microphone")
        mute.click()
        self.assertEqual((audio._muted["input"], mute.text()), (True, "Muted"))
        self.named(QSlider, "Brightness").setValue(120)
        self.assertEqual(video.brightness, 120)
        self.choose("Microphone")
        self.choose("separate")
        self.close(self.window)

        self.window = self.open()
        self.assertEqual(self.window.settings, {
            **settings.DEFAULTS, "monitor": 1, "output_volume": 40, "input_muted": True,
            "brightness": 120, "input_device": "Microphone", "audio_tracks": "separate",
        })
        self.assertEqual(self.named(QSlider, "Headphones volume").value(), 40)
        self.assertTrue(self.window.recorder.audio._muted["input"])

    def test_record_and_stop(self):
        self.choose("Headphones")
        self.choose("separate")
        self.window.record_button.click()
        self.wait(lambda: self.window.state == "recording")
        self.assertFalse(self.window._input_box.isEnabled())
        self.wait(lambda: self.window.timer_label.text() == "00:00:01")
        self.window.record_button.click()
        self.assertEqual(self.window.timer_label.text(), "00:00:00")
        self.wait(lambda: self.window.state == "idle")
        self.assertEqual(self.window.timer_label.text(), "00:00:00")
        self.assertTrue(self.window._input_box.isEnabled())
        self.assertEqual(self.window.recorder.audio.output_device, 12)
        self.assertEqual(len(os.listdir(os.path.join(self.folder, "output"))), 3)

    def test_chosen_folder_is_used_and_remembered(self):
        chosen = os.path.join(self.folder, "My vidéos")
        with mock.patch("modules.app.QFileDialog.getExistingDirectory") as dialog:
            dialog.return_value = chosen.replace("\\", "/")
            self.window._choose_folder()
            dialog.return_value = ""  # Cancelling keeps the choice
            self.window._choose_folder()
        self.assertEqual(self.window._folder_box.text(), chosen)
        self.window.record_button.click()
        self.wait(lambda: self.window.state == "recording")
        self.window.record_button.click()
        self.wait(lambda: self.window.state == "idle")
        self.assertEqual(len(os.listdir(chosen)), 1)
        self.assertFalse(os.path.exists(os.path.join(self.folder, "output")))
        self.close(self.window)
        self.window = self.open()
        self.assertEqual(self.window._folder_box.text(), chosen)

    def test_unusable_folder_is_explained(self):
        blocked = os.path.join(self.folder, "file")
        open(blocked, "w").close()
        self.window.settings["output_folder"] = os.path.join(blocked, "videos")
        with mock.patch.object(self.window, "_show_error") as show:
            self.window.record_button.click()
            self.wait(lambda: self.window.state == "idle")
        show.assert_called_once()

    def test_compress_option(self):
        quality = self.named(QSlider, "Compressed quality")
        self.assertFalse(quality.isEnabled())
        enable = next(
            box for box in self.window.findChildren(QCheckBox) if "compressed" in box.text()
        )
        enable.click()
        self.assertTrue(quality.isEnabled())
        quality.setValue(20)
        self.window.record_button.click()
        self.wait(lambda: self.window.state == "recording")
        self.assertFalse(quality.isEnabled())
        self.assertEqual(
            self.window.recorder.video.compression, {"codec": "h264", "quality": 20, "height": 1080}
        )
        self.window.record_button.click()
        self.wait(lambda: self.window.state == "idle")
        names = os.listdir(os.path.join(self.folder, "output"))
        self.assertEqual([name.endswith(" compressed.mp4") for name in sorted(names)], [True, False])

    def test_closing_while_recording_saves_first(self):
        self.window.record_button.click()
        self.wait(lambda: self.window.state == "recording")
        self.window.close()
        self.assertTrue(self.window.isVisible())
        self.wait(lambda: not self.window.isVisible())
        (name,) = os.listdir(os.path.join(self.folder, "output"))
        self.assertRegex(name, r"^[\d-]+ [\d-]+\.mp4$")

    def test_disconnected_device_is_explained(self):
        self.window.settings["output_device"] = "Old headset"
        self.window._fill_devices()
        self.assertIn("not connected", self.window._output_box.currentText())
        with mock.patch.object(self.window, "_show_error") as show:
            self.window.record_button.click()
            self.wait(lambda: self.window.state == "idle")
        self.assertIn("Old headset", str(show.call_args.args[0]))

    def test_capture_failure_while_recording_saves(self):
        self.window.record_button.click()
        self.wait(lambda: self.window.state == "recording")
        self.window._capture_error(OSError("disk full"))
        self.wait(lambda: self.window.state == "idle")
        self.assertIn("Saved", self.window.status.text())


if __name__ == "__main__":
    unittest.main()
