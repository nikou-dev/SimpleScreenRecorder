import os
import threading
import time

from PySide6.QtCore import QRectF, QStandardPaths, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPainterPath, QPalette
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSlider,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from modules import settings as settings_file
from modules.audiorecorder import AudioRecorder
from modules.pyscreenrecorder import pyScreenRecorder
from modules.recorder import Recorder

APP_NAME = "SimpleScreenRecorder"
ICONS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons").replace("\\", "/")
TRACK_OPTIONS = {  # Setting: (name, explanation)
    "combine": ("Video with audio", "Saves 1 file: a video with all sound in it."),
    "mixed": (
        "Video and audio separately",
        "Saves 2 files: a silent video, and one audio file with all sound.",
    ),
    "separate": (
        "Every track separately",
        "Saves 3 files: a silent video, the headphones, and the microphone.",
    ),
}
STYLE = """
* { font-family: "Segoe UI"; font-size: 10pt; }
#card { background: #1f2126; border-radius: 10px; }
#card QLabel, #card QCheckBox { background: transparent; }
#muted, #status { color: #9aa0ab; }
#timer { font-size: 13pt; font-weight: 600; }
QPushButton {
    background: #2c2f36; border: 1px solid #3a3e47; border-radius: 7px; padding: 7px 16px;
}
QPushButton:hover { background: #363a43; }
QPushButton:focus { border-color: #6ea0ff; }
QPushButton:checked { background: #39465f; border-color: #6ea0ff; }
QPushButton:disabled { color: #6b7079; }
#mute { min-width: 62px; padding: 5px 10px; }
#mute:checked { background: #57292d; border-color: #e5616a; }
#record { background: #c93a45; border-color: #c93a45; color: white; font-weight: 600; min-width: 130px; }
#record:hover { background: #dc4a55; }
#record:focus { border-color: white; }
#record:disabled { background: #5b3034; border-color: #5b3034; color: #b9a5a7; }
QTabWidget::pane { border: none; }
QTabBar::tab { padding: 8px 14px; color: #9aa0ab; border-bottom: 2px solid transparent; }
QTabBar::tab:selected { color: white; border-bottom-color: #6ea0ff; }
QTabBar::tab:focus { color: #6ea0ff; }
QLineEdit {
    background: #24262b; border: 1px solid #3a3e47; border-radius: 7px; padding: 6px 10px;
}
QLineEdit:focus { border-color: #6ea0ff; }
QComboBox {
    background: #2c2f36; border: 1px solid #3a3e47; border-radius: 7px; padding: 0 10px;
}
QComboBox:hover { background: #363a43; }
QComboBox:focus { border-color: #6ea0ff; }
QComboBox:disabled { background: #24262b; color: #6b7079; }
QComboBox::drop-down { border: none; width: 28px; }
QComboBox::down-arrow { image: url(ICONS/arrow.svg); }
QComboBox QAbstractItemView {
    background: #2c2f36; border: 1px solid #3a3e47; selection-background-color: #4d7fe0;
}
QCheckBox { spacing: 8px; }
QCheckBox::indicator {
    width: 16px; height: 16px; background: #2c2f36; border: 1px solid #5a606c; border-radius: 4px;
}
QCheckBox::indicator:checked {
    background: #4d7fe0; border-color: #4d7fe0; image: url(ICONS/check.svg);
}
QCheckBox::indicator:focus { border-color: white; }
QSlider { min-height: 22px; background: transparent; }
QSlider::groove:horizontal { height: 4px; background: #3a3e47; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #4d7fe0; border-radius: 2px; }
QSlider::sub-page:horizontal:disabled { background: #4a4e57; }
QSlider::handle:horizontal {
    width: 14px; height: 14px; margin: -6px 0; background: #e6e8ec; border: 1px solid #e6e8ec;
    border-radius: 8px;
}
QSlider::handle:horizontal:focus { border-color: #6ea0ff; background: #6ea0ff; }
QSlider::handle:horizontal:disabled { background: #6b7079; border-color: #6b7079; }
""".replace("ICONS", ICONS)


def default_output_folder():
    videos = QStandardPaths.writableLocation(QStandardPaths.MoviesLocation)
    return os.path.join(os.path.normpath(videos), APP_NAME)


def dark_palette():
    palette = QPalette()
    text, disabled = QColor("#e6e8ec"), QColor("#6b7079")
    for role, color in (
        (QPalette.Window, "#16171a"),
        (QPalette.Base, "#2c2f36"),
        (QPalette.Button, "#2c2f36"),
        (QPalette.ToolTipBase, "#2c2f36"),
        (QPalette.Highlight, "#4d7fe0"),
    ):
        palette.setColor(role, QColor(color))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText, QPalette.ToolTipText):
        palette.setColor(role, text)
        palette.setColor(QPalette.Disabled, role, disabled)
    return palette


class Preview(QWidget):
    """Shows the newest captured frame, as large as fits."""

    def __init__(self, video):
        super().__init__()
        self._video = video
        self._frame = None
        self.setMinimumSize(480, 270)
        self.setAccessibleName("Screen preview")

    def show_frame(self, frame):
        self._frame = frame
        self.update()

    def resizeEvent(self, _event):
        ratio = self.devicePixelRatioF()
        self._video.preview_size = int(self.width() * ratio), int(self.height() * ratio)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        if self._frame is None:
            painter.setPen(QColor("#9aa0ab"))
            painter.drawText(self.rect(), Qt.AlignCenter, "Starting preview…")
        else:
            height, width = self._frame.shape[:2]
            image = QImage(self._frame.data, width, height, 3 * width, QImage.Format_BGR888)
            scale = min(self.width() / width, self.height() / height)
            area = QRectF(0, 0, width * scale, height * scale)
            area.moveCenter(QRectF(self.rect()).center())
            rounded = QPainterPath()
            rounded.addRoundedRect(area, 10, 10)
            painter.setClipPath(rounded)
            painter.drawImage(area, image)
        # Only asks for more while visible, so a minimized window costs nothing
        self._video.preview_wanted.set()


class MainWindow(QMainWindow):
    # Signals carry results from background threads to the window
    frame_ready = Signal(object)
    capture_failed = Signal(object)
    work_done = Signal(object, object, object)

    def __init__(self, settings_folder):
        super().__init__()
        self._settings_path = os.path.join(settings_folder, "settings.json")
        self.settings = settings_file.load(self._settings_path)
        self.recorder = Recorder(
            on_preview=self.frame_ready.emit, on_error=self.capture_failed.emit
        )
        self.state = "idle"  # idle, starting, recording or saving
        self._close_when_saved = False
        self._locked = []  # Controls that cannot change during a recording
        self._compress_controls = []  # Those that also need compression to be on

        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(f"{ICONS}/app.svg"))
        self.setPalette(dark_palette())
        self.setStyleSheet(STYLE)
        self.resize(1180, 760)

        self._save_timer = QTimer(self, interval=400, singleShot=True, timeout=self._save_settings)
        self._clock = QTimer(self, interval=200, timeout=self._show_time)

        self.preview = Preview(self.recorder.video)
        self.panel = self._build_panel()
        self.panel.hide()
        middle = QHBoxLayout()
        middle.setSpacing(14)
        middle.addWidget(self.preview, 1)
        middle.addWidget(self.panel)

        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(14)
        layout.addLayout(self._build_top_bar())
        layout.addLayout(middle, 1)
        layout.addWidget(self._build_mixer())
        layout.addLayout(self._build_bottom_bar())
        self.setCentralWidget(page)

        self.frame_ready.connect(self.preview.show_frame)
        self.capture_failed.connect(self._capture_error)
        self.work_done.connect(lambda done, result, error: done(result, error))
        self._apply_settings()
        self.recorder.video.open()

    # Building the window

    def _build_top_bar(self):
        monitors = [
            (
                f"Monitor {m['monitor']}: {m['width']} × {m['height']}" + (" (main)" if m["main"] else ""),
                m["monitor"],
            )
            for m in pyScreenRecorder.list_monitors()
        ]
        main = next((m["monitor"] for m in pyScreenRecorder.list_monitors() if m["main"]), 1)
        if self.settings["monitor"] not in [number for _, number in monitors]:
            self.settings["monitor"] = main
        box = self._combo("monitor", monitors)
        box.setMinimumWidth(270)
        box.setAccessibleName("Display")

        bar = QHBoxLayout()
        bar.setSpacing(12)
        bar.addWidget(QLabel("Display"))
        bar.addWidget(box)
        bar.addStretch()
        return bar

    def _build_mixer(self):
        card = QFrame(objectName="card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 12, 18, 12)
        layout.addLayout(self._volume_row("Headphones", "output"))
        layout.addLayout(self._volume_row("Microphone", "input"))
        return card

    def _volume_row(self, name, kind):
        label = QLabel(name)
        label.setFixedWidth(100)
        slider = self._slider(f"{kind}_volume", 0, 100, f"{name} volume")
        percent = self._percent_label(slider)
        mute = QPushButton(objectName="mute", checkable=True)
        mute.setAccessibleName(f"Mute {name.lower()}")

        def show_mute(muted):
            mute.setText("Muted" if muted else "Mute")
            percent.setEnabled(not muted)
            slider.setEnabled(not muted)

        mute.toggled.connect(show_mute)
        mute.toggled.connect(lambda muted: self._change(f"{kind}_muted", muted))
        mute.setChecked(self.settings[f"{kind}_muted"])
        show_mute(mute.isChecked())

        row = QHBoxLayout()
        row.setSpacing(12)
        for widget in (label, slider, percent, mute):
            row.addWidget(widget)
        return row

    def _build_bottom_bar(self):
        self.status = QLabel("Ready", objectName="status")
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        # Keeps a long message from widening the window
        self.status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.timer_label = QLabel("00:00:00", objectName="timer")
        settings_button = QPushButton("Settings", checkable=True)
        settings_button.toggled.connect(self.panel.setVisible)
        settings_button.clicked.connect(self._fill_devices)
        self.record_button = QPushButton("Start recording", objectName="record")
        self.record_button.clicked.connect(self.toggle_recording)

        bar = QHBoxLayout()
        bar.setSpacing(12)
        bar.addWidget(self.status, 1)
        for widget in (self.timer_label, settings_button, self.record_button):
            bar.addWidget(widget)
        return bar

    def _build_panel(self):
        brightness = self._slider("brightness", 50, 150, "Brightness")
        reset = QPushButton("Reset")
        reset.clicked.connect(lambda: brightness.setValue(100))
        brightness_row = QHBoxLayout()
        brightness_row.setSpacing(10)
        for widget in (brightness, self._percent_label(brightness), reset):
            brightness_row.addWidget(widget)
        cursor = QCheckBox("Show mouse cursor")
        cursor.setChecked(self.settings["show_cursor"])
        cursor.toggled.connect(lambda shown: self._change("show_cursor", shown))

        self._output_box = self._combo("output_device", [])
        self._input_box = self._combo("input_device", [])
        self._fill_devices()

        tracks = self._combo(
            "audio_tracks", [(name, key) for key, (name, _) in TRACK_OPTIONS.items()]
        )
        tracks_hint = self._hint("")

        def explain_tracks():
            explanation = TRACK_OPTIONS[tracks.currentData()][1]
            tracks_hint.setText(f"{explanation} Muted sources are left out.")

        tracks.currentIndexChanged.connect(explain_tracks)
        explain_tracks()

        self._folder_box = QLineEdit(self._output_folder(), readOnly=True)
        self._folder_box.setAccessibleName("Save recordings to")
        self._folder_box.setToolTip(self._output_folder())
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._choose_folder)
        self._locked.append(browse)
        folder_row = QHBoxLayout()
        folder_row.setSpacing(10)
        folder_row.addWidget(self._folder_box, 1)
        folder_row.addWidget(browse)

        tabs = QTabWidget()
        tabs.addTab(
            self._form(
                ("Brightness", brightness_row),
                ("", cursor),
            ),
            "Display",
        )
        tabs.addTab(
            self._form(
                ("Output device", self._output_box),
                ("Input device", self._input_box),
                ("Save as", tracks),
                ("", tracks_hint),
            ),
            "Audio",
        )
        tabs.addTab(
            self._form(
                ("Save recordings to", folder_row),
                ("Format", self._combo("format", [("MP4", "mp4"), ("MKV", "mkv")])),
                (
                    "Video codec",
                    self._combo(
                        "video_codec",
                        [("H.264 (plays anywhere)", "h264"), ("H.265 (smaller files)", "h265"),
                         ("MPEG-4 (old players)", "mpeg4")],
                    ),
                ),
                (
                    "Audio codec",
                    self._combo("audio_codec", [("MP3", "mp3"), ("AAC", "aac")]),
                ),
                ("Frame rate", self._combo("fps", [("30 FPS", 30), ("60 FPS", 60)])),
                (
                    "Resolution",
                    self._combo(
                        "resolution",
                        [("Original", 0), ("1440p", 1440), ("1080p", 1080), ("720p", 720)],
                    ),
                ),
                ("", self._hint("The audio codec is for videos with audio. Separate audio "
                                "files are uncompressed WAV.")),
            ),
            "Capture",
        )
        tabs.addTab(self._build_compress_tab(), "Compress")
        panel = QFrame(objectName="card")
        panel.setFixedWidth(370)
        QVBoxLayout(panel).addWidget(tabs)
        return panel

    def _build_compress_tab(self):
        enable = QCheckBox("Also save a compressed copy")
        enable.setChecked(self.settings["compress"])
        enable.toggled.connect(lambda enabled: self._change("compress", enabled))
        enable.toggled.connect(self._update_controls)
        self._locked.append(enable)

        quality = self._slider("compress_quality", 0, 100, "Compressed quality")
        quality_row = QHBoxLayout()
        quality_row.addWidget(quality)
        quality_row.addWidget(self._percent_label(quality))
        resolution = self._combo(
            "compress_resolution",
            [("Same as recording", 0), ("1440p", 1440), ("1080p", 1080), ("720p", 720),
             ("480p", 480)],
        )
        codec = self._combo(
            "compress_codec", [("H.264 (plays anywhere)", "h264"), ("H.265 (smaller files)", "h265")]
        )
        audio = self._combo(
            "compress_audio", [(f"{rate} kbit/s", rate) for rate in (64, 96, 128, 192)]
        )
        self._compress_controls = [quality, resolution, codec, audio]
        self._update_controls()
        return self._form(
            ("", enable),
            ("Quality", quality_row),
            ("Resolution", resolution),
            ("Video codec", codec),
            ("Audio quality", audio),
            ("", self._hint("The copy is compressed while you record and always has all sound in "
                            "it. Lower quality and resolution make smaller files.")),
        )

    def _update_controls(self):
        for control in self._locked:
            control.setEnabled(self.state == "idle")
        for control in self._compress_controls:
            control.setEnabled(self.state == "idle" and self.settings["compress"])

    def _form(self, *rows):
        page = QWidget()
        form = QFormLayout(page)
        form.setContentsMargins(6, 16, 6, 6)
        form.setVerticalSpacing(12)
        form.setRowWrapPolicy(QFormLayout.WrapAllRows)
        for label, field in rows:
            form.addRow(label, field) if label else form.addRow(field)
        return page

    def _hint(self, text):
        hint = QLabel(text, objectName="muted")
        hint.setWordWrap(True)
        return hint

    def _slider(self, key, low, high, name):
        slider = QSlider(Qt.Horizontal)
        slider.setRange(low, high)
        slider.setPageStep(10)
        slider.setAccessibleName(name)
        slider.setValue(self.settings[key])
        slider.valueChanged.connect(lambda value: self._change(key, value))
        return slider

    def _percent_label(self, slider):
        label = QLabel(f"{slider.value()}%")
        label.setFixedWidth(44)
        label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        slider.valueChanged.connect(lambda value: label.setText(f"{value}%"))
        return label

    def _combo(self, key, options):
        box = QComboBox()
        box.setMinimumHeight(32)
        for text, value in options:
            box.addItem(text, value)
        box.setCurrentIndex(box.findData(self.settings[key]))
        # "activated" only fires for the user's own choices, not while the list is filled
        box.activated.connect(lambda: self._change(key, box.currentData()))
        self._locked.append(box)
        return box

    def _fill_devices(self):
        """List the audio devices that are connected right now."""
        devices = AudioRecorder.list_devices()
        for box, key, names in (
            (self._output_box, "output_device", devices[0].values()),
            (self._input_box, "input_device", devices[1].values()),
        ):
            saved = self.settings[key]
            box.clear()
            box.addItem("Windows default", "")
            for name in names:
                box.addItem(name, name)
            if box.findData(saved) < 0:
                box.addItem(f"{saved} (not connected)", saved)
            box.setCurrentIndex(box.findData(saved))

    # Settings

    def _output_folder(self):
        return self.settings["output_folder"] or default_output_folder()

    def _choose_folder(self):
        folder = QFileDialog.getExistingDirectory(
            self, "Save recordings to", self._output_folder()
        )
        if folder:  # Empty if cancelled
            self._change("output_folder", os.path.normpath(folder))
            self._folder_box.setText(self._output_folder())
            self._folder_box.setToolTip(self._output_folder())

    def _change(self, key, value):
        self.settings[key] = value
        self._apply_settings()
        self._save_timer.start()

    def _apply_settings(self):
        """Pass on everything that may also change during a recording."""
        settings, video, audio = self.settings, self.recorder.video, self.recorder.audio
        video.monitor_number = settings["monitor"]
        video.brightness = settings["brightness"]
        self.recorder.set_draw_cursor(settings["show_cursor"])
        audio.output_gain = settings["output_volume"] / 100
        audio.input_gain = settings["input_volume"] / 100
        for kind in ("output", "input"):
            try:
                audio.set_muted(kind, settings[f"{kind}_muted"])
            except (OSError, LookupError) as error:  # Unmuted while recording, but cannot open
                self.status.setText(f"Could not start recording this device: {error}")

    def _save_settings(self):
        try:
            settings_file.save(self._settings_path, self.settings)
        except OSError as error:
            self.status.setText(f"Could not save settings: {error}")

    # Recording

    def toggle_recording(self):
        if self.state == "idle":
            self._start()
        elif self.state == "recording":
            self._stop()

    def _set_state(self, state, status):
        self.state = state
        self.status.setText(status)
        self.record_button.setText(
            {"idle": "Start recording", "starting": "Starting…", "recording": "Stop recording",
             "saving": "Saving…"}[state]
        )
        self.record_button.setEnabled(state in ("idle", "recording"))
        self._update_controls()

    def _in_background(self, work, done):
        """Run work() without freezing the window, then done(result, error) in the window."""

        def run():
            try:
                result, error = work(), None
            except Exception as failure:
                result, error = None, failure
            self.work_done.emit(done, result, error)

        # Not a daemon, so quitting never cuts off saving
        threading.Thread(target=run).start()

    def _start(self):
        settings = dict(self.settings)
        name = time.strftime("%Y-%m-%d %H-%M-%S") + "." + settings["format"]
        path = os.path.join(self._output_folder(), name)

        def work():
            outputs, inputs = AudioRecorder.list_devices()
            self.recorder.set_output_device(self._device_index(settings["output_device"], outputs))
            self.recorder.set_input_device(self._device_index(settings["input_device"], inputs))
            self.recorder.tracks = settings["audio_tracks"]
            self.recorder.audio_codec = settings["audio_codec"]
            self.recorder.video.codec = settings["video_codec"]
            self.recorder.video.fps = settings["fps"]
            self.recorder.video.height = settings["resolution"]
            self.recorder.compressed_audio = settings["compress_audio"]
            self.recorder.video.compression = settings["compress"] and {
                "codec": settings["compress_codec"],
                "quality": settings["compress_quality"],
                "height": settings["compress_resolution"],
            } or None
            self.recorder.start(path)

        self._set_state("starting", "Starting…")
        self._in_background(work, self._started)

    @staticmethod
    def _device_index(name, devices):
        if not name:
            return None
        for index, device in devices.items():
            if device == name:
                return index
        raise ValueError(f"“{name}” is not connected. Choose another device in Settings, Audio.")

    def _started(self, _result, error):
        if error:
            self._set_state("idle", "Recording did not start")
            self._show_error(error)
            return
        self._began = time.perf_counter()
        self._show_time()
        self._clock.start()
        self._set_state("recording", "Recording")
        if self._close_when_saved:
            self._stop()

    def _show_time(self):
        seconds = int(time.perf_counter() - self._began)
        self.timer_label.setText(
            f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}"
        )

    def _stop(self):
        self._clock.stop()
        self.timer_label.setText("00:00:00")
        self._set_state("saving", "Saving…")
        self._in_background(self.recorder.stop, self._stopped)

    def _stopped(self, files, error):
        if error:
            self._set_state("idle", "The recording was not saved completely")
            self._show_error(error)
        else:
            count = "1 file" if len(files) == 1 else f"{len(files)} files"
            self._set_state("idle", f"Saved {count} to {os.path.dirname(files[0])}")
        if self._close_when_saved:
            self.close()

    def _capture_error(self, error):
        if self.state == "recording":  # E.g. the disk is full; save what there is
            self._stop()
        elif self.state == "idle":
            self.status.setText(f"Screen capture problem: {error}")

    def _show_error(self, error):
        QMessageBox.warning(self, APP_NAME, str(error))

    def closeEvent(self, event):
        if self.state != "idle":  # Finish the recording first, then close
            event.ignore()
            self._close_when_saved = True
            if self.state == "recording":
                self._stop()
            return
        self._save_timer.stop()
        self._save_settings()
        self.recorder.video.close()
