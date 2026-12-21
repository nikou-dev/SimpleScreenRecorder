import os
import subprocess
import tempfile
import time
import unittest
from unittest import mock

import cv2
import imageio_ffmpeg
import numpy as np

from modules.audiorecorder import scale
from modules.recorder import TRACKS, Recorder
from tests.fakes import RATE, FakeAudio, patch_screen


class RecorderTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.sct = patch_screen(self)
        self.recorder = Recorder()
        self.recorder.audio = FakeAudio()
        self.recorder.video.mouse = False
        self.recorder.video.fps = 10
        self.recorder.video.open()
        self.addCleanup(self.recorder.video.close)

    def record(self, name="out.mp4", seconds=1):
        self.recorder.start(os.path.join(self.dir, name))
        time.sleep(seconds)
        return self.recorder.stop()

    def audio_of(self, path):
        raw = subprocess.run(
            [imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", "-i", path,
             "-f", "s16le", "-ac", "1", "-ar", str(RATE), "-"],
            capture_output=True, check=True,
        ).stdout
        return np.frombuffer(raw, np.int16)

    def info_of(self, path):
        return subprocess.run(
            [imageio_ffmpeg.get_ffmpeg_exe(), "-i", path], capture_output=True, text=True
        ).stderr

    def loudness(self, audio):
        """Return how strong each fake device's tone is."""
        audio = audio[RATE // 4 : RATE * 3 // 4]
        spectrum = np.abs(np.fft.rfft(audio))
        return [spectrum[tone // 2] for tone in (1000, 2000)]

    def frames_of(self, path):
        video = cv2.VideoCapture(path)
        count = 0
        while video.read()[0]:
            count += 1
        video.release()
        return count

    def test_every_format_and_codec(self):
        names = {"h264": "h264", "h265": "hevc", "mpeg4": "mpeg4"}
        for extension in ("mp4", "mkv"):
            for codec, audio_codec in (("h264", "mp3"), ("h265", "aac"), ("mpeg4", "mp3")):
                with self.subTest(extension=extension, codec=codec):
                    self.recorder.video.codec = codec
                    self.recorder.audio_codec = audio_codec
                    (path,) = self.record(f"{codec}.{extension}", seconds=0.8)
                    info = self.info_of(path)
                    self.assertIn(f"Video: {names[codec]}", info)
                    self.assertIn(f"Audio: {audio_codec}", info)
                    frames, audio = self.frames_of(path), self.audio_of(path)
                    self.assertAlmostEqual(len(audio) / RATE, frames / 10, delta=0.15)
                    self.assertGreater(min(self.loudness(audio)), 1e6)
        self.assertEqual(len(os.listdir(self.dir)), 6)  # No temporary files left

    def test_separate_tracks(self):
        self.recorder.tracks = "separate"
        video, headphones, microphone = self.record()
        self.assertEqual(
            sorted(os.listdir(self.dir)), ["out headphones.wav", "out microphone.wav", "out.mp4"]
        )
        self.assertNotIn("Audio:", self.info_of(video))
        length = self.frames_of(video) / 10
        for path, own, other in ((headphones, 0, 1), (microphone, 1, 0)):
            audio = self.audio_of(path)
            self.assertAlmostEqual(len(audio) / RATE, length, delta=0.01)
            tones = self.loudness(audio)
            self.assertGreater(tones[own], 1000 * (tones[other] + 1))

    def test_late_microphone_is_delayed_in_every_mode(self):
        self.recorder.audio.late = 0.5
        self.recorder.audio.tones = (0, 2000)  # Silent headphones
        for tracks in TRACKS:
            self.recorder.tracks = tracks
            with mock.patch.object(self.recorder, "_save", wraps=self.recorder._save) as save:
                path = self.record(f"{tracks}.mp4")[-1]
            video_began = save.call_args.args[0]
            delay = list(self.recorder.audio.start_times.values())[1] - video_began
            audio = np.abs(self.audio_of(path))
            self.assertAlmostEqual(np.argmax(audio > 2000) / RATE, delay, delta=0.05)

    def test_short_or_empty_audio_does_not_cut_anything(self):
        self.recorder.audio.seconds = 0
        for tracks in TRACKS:
            self.recorder.tracks = tracks
            files = self.record(f"{tracks}.mp4")
            frames = self.frames_of(files[0])
            self.assertGreaterEqual(frames, 10)
            self.assertAlmostEqual(len(self.audio_of(files[-1])) / RATE, frames / 10, delta=0.15)

    def test_mixed_audio_file(self):
        self.recorder.tracks = "mixed"
        video, audio = self.record()
        self.assertEqual(sorted(os.listdir(self.dir)), ["out audio.wav", "out.mp4"])
        self.assertNotIn("Audio:", self.info_of(video))
        self.assertGreater(min(self.loudness(self.audio_of(audio))), 1e6)

    def test_compressed_copy(self):
        for extension, codec, tracks, others in (
            ("mp4", "h265", "separate", 3), ("mkv", "h264", "mixed", 2), ("mp4", "h264", "combine", 1)
        ):
            with self.subTest(tracks=tracks):
                self.recorder.tracks = tracks
                self.recorder.video.compression = {"codec": codec, "quality": 50, "height": 120}
                files = self.record(f"{tracks}.{extension}", seconds=0.8)
                self.assertEqual(len(files), others + 1)
                self.assertEqual(files[-1], os.path.join(self.dir, f"{tracks} compressed.{extension}"))
                info = self.info_of(files[-1])
                self.assertIn("160x120", info)
                self.assertIn({"h264": "Video: h264", "h265": "Video: hevc"}[codec], info)
                self.assertIn("320x240", self.info_of(files[0]))
                self.assertEqual(self.frames_of(files[-1]), self.frames_of(files[0]))
                self.assertGreater(min(self.loudness(self.audio_of(files[-1]))), 1e6)
        self.assertEqual(len(os.listdir(self.dir)), 4 + 3 + 2)  # No temporary files left

    def test_compressed_copy_quality_and_no_sound(self):
        noise = np.random.default_rng(0).integers(0, 255, (240, 320, 4), np.uint8)
        self.sct.grab.side_effect = lambda _monitor: np.roll(noise, int(time.time() * 100), 1)
        self.recorder.audio.tones = ()
        sizes = []
        for quality in (0, 50, 100):
            self.recorder.video.compression = {"codec": "h264", "quality": quality, "height": 0}
            video, small = self.record(f"{quality}.mp4", seconds=0.6)
            sizes.append(os.path.getsize(small) / self.frames_of(small))
            self.assertIn("320x240", self.info_of(small))
            self.assertNotIn("Audio:", self.info_of(small))
        self.assertEqual(sizes, sorted(sizes))

    def test_muted_sources_are_left_out(self):
        self.recorder.audio.set_muted("input", True)
        for tracks, count in (("combine", 1), ("mixed", 2), ("separate", 2)):
            self.recorder.tracks = tracks
            files = self.record(f"{tracks}.mp4", seconds=0.8)
            self.assertEqual(len(files), count)
            headphones, microphone = self.loudness(self.audio_of(files[-1]))
            self.assertGreater(headphones, 1000 * (microphone + 1))
        self.recorder.audio.set_muted("output", True)
        for tracks in TRACKS:
            self.recorder.tracks = tracks
            (video,) = self.record(f"silent {tracks}.mp4", seconds=0.3)
            self.assertNotIn("Audio:", self.info_of(video))

    def test_missing_devices(self):
        self.recorder.audio.tones = (1000,)
        self.assertGreater(self.loudness(self.audio_of(self.record("one.mp4")[0]))[0], 1e6)
        self.recorder.audio.tones = ()
        self.assertGreaterEqual(self.frames_of(self.record("none.mp4")[0]), 10)

    def test_never_overwrites(self):
        path = os.path.join(self.dir, "out.mp4")
        with open(path, "w") as file:
            file.write("keep")
        with self.assertRaises(FileExistsError):
            self.recorder.start(path)
        with open(path) as file:
            self.assertEqual(file.read(), "keep")

    def test_failed_start_leaves_no_files(self):
        self.recorder.video.codec = "nope"
        with self.assertRaises(ValueError):
            self.recorder.start(os.path.join(self.dir, "out.mp4"))
        self.assertEqual(os.listdir(self.dir), [])

    def test_failed_save_keeps_the_parts(self):
        failed = mock.Mock(returncode=1, stderr="")
        with mock.patch("modules.recorder.subprocess.run", return_value=failed):
            with self.assertRaisesRegex(RuntimeError, "were kept"):
                self.record()
        self.assertEqual(
            sorted(os.listdir(self.dir)),
            ["out.headphones.wav", "out.microphone.wav", "out.video.mp4"],
        )

    def test_device_setters(self):
        self.recorder.set_output_device(12)
        self.recorder.set_input_device(14)
        audio = self.recorder.audio
        self.assertEqual((audio.output_device, audio.input_device), (12, 14))
        for setter, wrong in (
            (self.recorder.set_output_device, 14),
            (self.recorder.set_input_device, 12),
        ):
            with self.assertRaises(ValueError):
                setter(wrong)
        self.recorder.set_output_device(None)
        self.assertIsNone(audio.output_device)

    def test_volume(self):
        data = np.array([100, -32768, 32767], np.int16).tobytes()
        for gain, expected in ((1, [100, -32768, 32767]), (0.5, [50, -16384, 16383]), (0, [0] * 3)):
            self.assertEqual(np.frombuffer(scale(data, gain), np.int16).tolist(), expected)


if __name__ == "__main__":
    unittest.main()
