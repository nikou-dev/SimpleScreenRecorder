<img src="modules/icons/app.svg" width="96" alt="">

# SimpleScreenRecorder

A small, clean screen recorder for Windows.

![The app with its live preview, volume sliders and settings](docs/screenshot.png)

## Features

- Live preview, with a choice of monitor
- Records headphone (system) and microphone sound, with volume sliders and mute buttons
- Saves one video with sound, or video and audio as separate files
- Optional smaller, compressed copy made while recording
- MP4 or MKV, in H.264, H.265 or MPEG-4, at 30 or 60 FPS

## Use

Open `SimpleScreenRecorder.exe` and press **Start recording**. Everything else is under
**Settings**.

- Recordings go to `Videos\SimpleScreenRecorder`, unless you choose another folder.
- Settings are kept in `%APPDATA%\SimpleScreenRecorder\settings.json`.

## Run from source

Made with Python 3.11 on Windows 11. In PowerShell, from this folder:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

Run the tests:

```powershell
.\.venv\Scripts\python.exe -m unittest
```

## Build the exe

```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller==6.22.3
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm packaging/SimpleScreenRecorder.spec
```

The result is `dist\SimpleScreenRecorder.exe`. It contains [FFmpeg](https://ffmpeg.org),
which is licensed under the [GPL v3](https://www.gnu.org/licenses/gpl-3.0.html).
