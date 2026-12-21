import ctypes
import os
import sys

from PySide6.QtWidgets import QApplication

from modules.app import APP_NAME, MainWindow


def main():
    # Without its own ID, the taskbar shows Python's icon when run from source
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_NAME)
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    window = MainWindow(os.path.join(os.environ["APPDATA"], APP_NAME))
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
