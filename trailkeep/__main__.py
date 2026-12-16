import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from .window import Window


def main():
    app = QApplication(sys.argv)
    app.setOrganizationName("TrailKeep")
    app.setApplicationName("TrailKeep")
    app.setDesktopFileName("trailkeep")
    window = Window(audio=app.platformName() != "offscreen")
    window.show()
    args = app.arguments()[1:]
    if args:
        window.open_folder(Path(args[0]).expanduser().resolve())
    window.devices.start(skip_initial=bool(args))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
