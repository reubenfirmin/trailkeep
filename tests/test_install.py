import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class InstallTests(unittest.TestCase):
    def test_install_and_refresh_launcher(self):
        source = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "test user"
            data = Path(tmp) / "xdg data"
            env = dict(os.environ, HOME=str(home), XDG_DATA_HOME=str(data))
            command = home / ".local/bin/trailkeep"
            desktop = data / "applications/trailkeep.desktop"
            package = data / "trailkeep/trailkeep"
            for _ in range(2):
                subprocess.run([sys.executable, source / "install.py"], check=True,
                               env=env, cwd=tmp, stdout=subprocess.PIPE)
                self.assertTrue(os.access(command, os.X_OK))
                self.assertIn(f'Exec="{command}"', desktop.read_text())
                self.assertIn(f"Icon={package / 'trailkeep.png'}", desktop.read_text())
                for file in (source / "trailkeep").iterdir():
                    if file.suffix in {".py", ".png"}:
                        self.assertEqual((package / file.name).read_bytes(), file.read_bytes())
                if shutil.which("desktop-file-validate"):
                    subprocess.run(["desktop-file-validate", desktop], check=True)
