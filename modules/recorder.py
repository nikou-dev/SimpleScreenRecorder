import os
import subprocess

import imageio_ffmpeg

from modules.audiorecorder import AudioRecorder
from modules.pyscreenrecorder import pyScreenRecorder

TRACKS = ("combine", "mixed", "separate")
AUDIO_CODECS = {"mp3": "libmp3lame", "aac": "aac"}  # VS Code cannot play aac


def _ffmpeg(*arguments):
    result = subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-n", "-loglevel", "error", *arguments],
        capture_output=True,
        text=True,
        errors="replace",
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip())


class Recorder:
    """
    Records the screen, headphones and microphone.

    Attributes:
        audio_codec (str): One of AUDIO_CODECS, for combined audio.
        compressed_audio (int): Sound quality of the compressed copy, in kbit/s. The copy is made
            if video.compression is set and always has all sound in it.
        tracks (str): "combine" saves a video with all audio, "mixed" a silent video and one
            WAV file with all audio, "separate" a silent video and one WAV file per device.
    """

    def __init__(self, **callbacks):
        self.video = pyScreenRecorder(**callbacks)
        self.audio = AudioRecorder()
        self.audio_codec = "mp3"
        self.tracks = "combine"
        self.compressed_audio = 128

    def set_output_device(self, index):
        """Choose the output (headphones) to record; None for the Windows default."""
        self.audio.set_output_device(index)

    def set_input_device(self, index):
        """Choose the input (microphone) to record; None for the Windows default."""
        self.audio.set_input_device(index)

    def set_draw_cursor(self, enabled):
        """Show (True) or hide (False) the mouse cursor in the video."""
        self.video.set_draw_cursor(enabled)

    def start(self, filename):
        """Record to filename (.mp4 or .mkv) until stop() is called."""
        if os.path.exists(filename):
            raise FileExistsError(f"Output file already exists: {filename}")
        os.makedirs(os.path.dirname(filename), exist_ok=True)
        self._filename = filename
        self._root, extension = os.path.splitext(filename)
        self._video_path = f"{self._root}.video{extension}"
        self._small_path = f"{self._root}.compressed{extension}"
        self._small_filename = f"{self._root} compressed{extension}"
        self._compress = self.video.compression is not None

        self.audio.start(f"{self._root}.headphones.wav", f"{self._root}.microphone.wav")
        try:
            self.video.start_recording(self._video_path, self._small_path)
        except BaseException:
            self.audio.stop()
            for path in self.audio.start_times:
                os.remove(path)
            raise

    def stop(self):
        """Stop recording and return the saved files."""
        try:
            began, length = self.video.stop_recording()
        finally:
            self.audio.stop()
        parts = [self._video_path, self._small_path, *self.audio.start_times]
        try:
            return self._save(began, length)
        except (RuntimeError, OSError) as error:
            kept = [path for path in parts if os.path.exists(path)]
            raise RuntimeError(f"Could not save the recording. Its parts were kept: {kept}\n{error}")

    def _save(self, began, length):
        inputs, filters = [], []
        for path, audio_began in self.audio.start_times.items():
            # Line up with the video: skip audio from before it, delay audio that began later
            early = began - (audio_began or began)
            inputs.append(["-ss", f"{max(0, early):.3f}", "-i", path])
            # The endless silence (apad) fills up audio that ended early
            filters.append(f"adelay={int(max(0, -early) * 1000)}:all=1,apad")

        graph = "".join(
            f"[{n}:a]aformat=channel_layouts=stereo,{audio_filter}[a{n}];"
            for n, audio_filter in enumerate(filters, 1)
        )
        tracks = "".join(f"[a{n}]" for n in range(1, len(filters) + 1))
        # The limiter prevents distortion when both are loud
        graph += f"{tracks}amix=inputs={len(filters)}:normalize=0,alimiter=level=0[audio]"

        def mix(video_path, *output):
            _ffmpeg(
                "-i", video_path, *sum(inputs, []), "-filter_complex", graph,
                "-map", "[audio]", "-t", str(length), *output,
            )

        def add_audio(video_path, bitrate, filename):
            if not inputs:
                os.rename(video_path, filename)
                return
            codec = AUDIO_CODECS[self.audio_codec]
            mix(video_path, "-map", "0:v", "-c:v", "copy", "-c:a", codec, "-b:a", f"{bitrate}k", filename)
            os.remove(video_path)

        saved = []
        if self.tracks == "separate":
            for path, source, audio_filter in zip(self.audio.start_times, inputs, filters):
                name = os.path.basename(path).split(".")[-2]
                saved.append(f"{self._root} {name}.wav")
                _ffmpeg(*source, "-af", audio_filter, "-t", str(length), "-rf64", "auto", saved[-1])
        elif self.tracks == "mixed" and inputs:
            saved.append(f"{self._root} audio.wav")
            mix(self._video_path, "-rf64", "auto", saved[-1])
        if self._compress:
            saved.append(self._small_filename)
            add_audio(self._small_path, self.compressed_audio, saved[-1])
        if self.tracks == "combine":
            add_audio(self._video_path, 192, self._filename)
        else:
            os.rename(self._video_path, self._filename)
        for path in self.audio.start_times:
            os.remove(path)
        return [self._filename, *saved]
