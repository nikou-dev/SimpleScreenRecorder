# Builds dist/SimpleScreenRecorder.exe. From the project folder, run:
#   .\.venv\Scripts\python.exe -m pip install pyinstaller==6.22.3
#   .\.venv\Scripts\python.exe -m PyInstaller packaging/SimpleScreenRecorder.spec

import os

root = os.path.dirname(SPECPATH)

a = Analysis(
    [os.path.join(root, "main.py")],
    pathex=[root],
    datas=[(os.path.join(root, "modules", "icons"), "modules/icons")],
    excludes=["tkinter"],
)
# OpenCV's own video support is not used; ffmpeg.exe does that
a.binaries = [b for b in a.binaries if "opencv_videoio_ffmpeg" not in b[0]]

exe = EXE(
    PYZ(a.pure),
    a.scripts,
    a.binaries,
    a.datas,
    name="SimpleScreenRecorder",
    console=False,
    icon=os.path.join(root, "modules", "icons", "app.ico"),
    upx=False,
)
