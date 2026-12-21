import os
import threading
import time
import wave

import numpy as np
import pyaudiowpatch as pyaudio


def scale(data, gain):
    """Return 16-bit audio with its volume multiplied by gain (0 to 1)."""
    if gain == 1:
        return data
    return (np.frombuffer(data, np.int16) * gain).astype(np.int16).tobytes()


class AudioRecorder:
    """
    Record what an output device (e.g. headphones) plays and what an input device
    (microphone) hears, each to its own WAV file.

    Attributes:
        output_device (int): Output device index, or None for the Windows default.
        input_device (int): Input device index, or None for the Windows default.
        output_gain, input_gain (float): Volume from 0 to 1; also works while recording.
        start_times (dict): When each file's first sample was captured, or None.
    """

    def __init__(self):
        self.output_device = None
        self.input_device = None
        self.output_gain = 1
        self.input_gain = 1
        self.start_times = {}
        self._muted = {"output": False, "input": False}
        self._pa = None
        self._lock = threading.Lock()  # Recording starts and stops outside the window's thread

    @staticmethod
    def list_devices():
        """Return (outputs, inputs), each a dict of device index to name."""
        pa = pyaudio.PyAudio()
        try:
            devices = [
                d
                for d in pa.get_device_info_generator_by_host_api(host_api_type=pyaudio.paWASAPI)
                if not d["isLoopbackDevice"]
            ]
        finally:
            pa.terminate()
        outputs = {d["index"]: d["name"] for d in devices if d["maxOutputChannels"] > 0}
        inputs = {d["index"]: d["name"] for d in devices if d["maxInputChannels"] > 0}
        return outputs, inputs

    def set_output_device(self, index):
        """Choose the output to record from the next recording on (None = default)."""
        outputs, _ = self.list_devices()
        if index is not None and index not in outputs:
            raise ValueError(f"Invalid output device {index}. Available: {outputs}")
        self.output_device = index

    def set_input_device(self, index):
        """Choose the microphone to record from the next recording on (None = default)."""
        _, inputs = self.list_devices()
        if index is not None and index not in inputs:
            raise ValueError(f"Invalid input device {index}. Available: {inputs}")
        self.input_device = index

    def _device(self, index, **default):
        """Return a device's details, or None if the PC has no such device."""
        if index is None:
            try:
                return self._pa.get_default_wasapi_device(**default)
            except OSError:
                return None
        return self._pa.get_device_info_by_index(index)

    def _open(self, device, **options):
        stream = self._pa.open(
            format=pyaudio.paInt16,
            channels=device["maxInputChannels"],
            rate=int(device["defaultSampleRate"]),
            **options,
        )
        self._streams.append(stream)

    def _record(self, device, kind):
        """Record an input or loopback device to a new WAV file in the background."""
        # shortcut: WAV files end at 4 GB (about 6 hours), split them if longer recordings are needed
        rate = int(device["defaultSampleRate"])
        filename = self._filenames[kind]
        file = open(filename, "xb")
        self.start_times[filename] = None
        wav = wave.open(file, "wb")
        self._files += [wav, file]
        wav.setnchannels(device["maxInputChannels"])
        wav.setsampwidth(2)
        wav.setframerate(rate)

        def write(data, frames, _time, _status):
            if self.start_times[filename] is None:
                self.start_times[filename] = time.perf_counter() - frames / rate
            gain = 0 if self._muted[kind] else getattr(self, f"{kind}_gain")
            wav.writeframes(scale(data, gain))
            return None, pyaudio.paContinue

        self._open(device, input=True, input_device_index=device["index"], stream_callback=write)

    def _record_output(self, output):
        loopback = self._pa.get_wasapi_loopback_analogue_by_dict(output)
        frame_size = loopback["maxInputChannels"] * 2  # 16-bit samples

        def play_silence(_data, frames, _time, _status):
            return bytes(frames * frame_size), pyaudio.paContinue

        # Windows sends no data while nothing plays, which would shorten the audio
        self._open(
            loopback,
            output=True,
            output_device_index=output["index"],
            stream_callback=play_silence,
        )
        self._record(loopback, "output")

    def _start_track(self, kind):
        self._tried.add(kind)
        if kind == "output":
            output = self._device(self.output_device, d_out=True)
            if output:
                self._record_output(output)
        else:
            microphone = self._device(self.input_device, d_in=True)
            if microphone:
                self._record(microphone, "input")

    def set_muted(self, kind, muted):
        """
        Mute or unmute "output" or "input". A device that is muted from the start is not
        opened at all; unmuting it during a recording starts it from that moment.
        """
        with self._lock:
            self._muted[kind] = muted
            if self._pa and not muted and kind not in self._tried:
                self._start_track(kind)

    def start(self, output_filename, input_filename):
        """Start recording to new WAV files. Muted and missing devices are skipped."""
        with self._lock:
            self._start({"output": output_filename, "input": input_filename})

    def _start(self, filenames):
        self.start_times = {}
        self._filenames = filenames
        self._tried = set()
        self._streams = []
        self._files = []
        self._pa = pyaudio.PyAudio()
        try:
            for kind, muted in self._muted.items():
                if not muted:
                    self._start_track(kind)
        except BaseException:
            self._stop()
            for filename in self.start_times:  # Leave no unusable files behind
                os.remove(filename)
            raise

    def stop(self):
        """Stop recording and finish the WAV files. Does nothing if already stopped."""
        with self._lock:
            self._stop()

    def _stop(self):
        if self._pa is None:
            return
        try:
            for stream in reversed(self._streams):
                stream.close()
        finally:
            self._pa.terminate()
            self._pa = None
            for file in self._files:
                file.close()
