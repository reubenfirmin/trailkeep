#!/usr/bin/env python3
"""Install TrailKeep for the current user using this Python interpreter."""

import os
import shlex
import shutil
import sys
from pathlib import Path


def desktop_command(path):
    # Desktop Exec has two layers of escaping, then expands percent field codes.
    value = str(path).replace("%", "%%")
    for char in ('\\', '"', '`', '$'):
        value = value.replace(char, '\\' + char)
    return '"' + value.replace('\\', '\\\\') + '"'


def main():
    if sys.version_info < (3, 11):
        sys.exit("TrailKeep needs Python 3.11 or newer.")
    try:
        from PySide6 import QtMultimedia, QtMultimediaWidgets, QtWidgets  # noqa: F401
    except ImportError as error:
        sys.exit(f"Install PySide6 with Qt Multimedia first. {error}")

    source = Path(__file__).resolve().parent
    home = Path.home()
    data = Path(os.environ.get("XDG_DATA_HOME", ""))
    if not data.is_absolute():
        data = home / ".local/share"
    package = data / "trailkeep/trailkeep"
    command = home / ".local/bin/trailkeep"
    desktop = data / "applications/trailkeep.desktop"
    icon = package / "trailkeep.png"
    for directory in (package, command.parent, desktop.parent):
        directory.mkdir(parents=True, exist_ok=True)

    for module in (source / "trailkeep").glob("*.py"):
        shutil.copyfile(module, package / module.name)
    shutil.copyfile(source / "trailkeep/trailkeep.png", icon)

    # Use the same interpreter that passed the Qt check, including a virtualenv.
    command.write_text(
        "#!/bin/sh\n"
        f"export PYTHONPATH={shlex.quote(str(package.parent))}\n"
        f'exec {shlex.quote(sys.executable)} -P -m trailkeep "$@"\n'
    )
    command.chmod(0o755)
    template = (source / "trailkeep.desktop").read_text()
    template = template.replace("Exec=trailkeep", "Exec=" + desktop_command(command))
    template = template.replace("Icon=trailkeep", "Icon=" + str(icon).replace('\\', '\\\\'))
    desktop.write_text(template)
    print(f"Installed {command}")
    print(f"Created {desktop}")
    print("Open TrailKeep from your applications menu.")


if __name__ == "__main__":
    main()
