import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from shutil import which
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_PLATFORMTHEME"] = "generic"
os.environ["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=/nonexistent"

from PySide6.QtCore import QEvent, QSettings, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from trailkeep.cards import Card
from trailkeep.library import Notes, read_notes
from trailkeep.window import Window


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.card = self.root / "card"
        self.dest = self.root / "videos" / "Ecochontales" / "1"
        self.dest.mkdir(parents=True)
        self.folder = self.card / "DCIM" / "100MEDIA"
        self.folder.mkdir(parents=True)
        self.settings = QSettings(str(self.root / "prefs.ini"), QSettings.IniFormat)
        self.w = Window(self.settings, audio=False)
        self.w.show()
        self.addCleanup(self.dispose_window, self.w)
        self.volume = Card("/dev/example", "abc", 123, "Camera", self.card, "vfat")

    def dispose_window(self, window):
        # Destroy Qt objects on the GUI thread before the next test starts workers.
        window.close()
        window.jobs.pool.waitForDone()
        window.deleteLater()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)

    def wait(self, predicate=None):
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            time.sleep(0.002)  # Let Python workers run between Qt event batches.
            QTest.qWait(10)
            if not self.w.jobs.count and not self.w.save_timer.isActive():
                if predicate is None or predicate():
                    return
        self.fail(f"Operation timed out. {self.w.hint.text()}")

    def photos(self):
        for name, color in (("1.jpg", "blue"), ("2.jpg", "green")):
            image = QImage(90, 70, QImage.Format_RGB32)
            image.fill(QColor(color))
            self.assertTrue(image.save(str(self.folder / name)))
        self.w.devices.refresh([self.volume])
        self.wait()
        self.assertEqual(self.w.source, self.folder.parent)
        self.assertEqual(self.w.list.topLevelItemCount(), 2)

    def select(self, index):
        tree = self.w.list
        pos = tree.visualItemRect(tree.topLevelItem(index)).center()
        QTest.mouseClick(tree.viewport(), Qt.LeftButton, pos=pos)
        self.wait()

    def test_keep_while_switching_and_reopen(self):
        self.photos()
        self.select(0)
        self.assertFalse(self.w.keep.isEnabled())
        self.assertIsNotNone(self.w.preview.original)
        self.w.set_destination(self.dest)
        self.wait()
        QTest.keyClicks(self.w.title, "Coati")
        QTest.keyClicks(self.w.description, "at dawn")
        self.w.keep.click()
        self.assertFalse(self.w.devices.action.isEnabled())
        QTest.keyClicks(self.w.description, " by the river")
        self.select(1)
        saved = self.dest / "1.jpg"
        self.assertEqual(read_notes(saved), Notes("Coati", "at dawn by the river"))
        self.assertTrue(self.w.devices.action.isEnabled())
        self.assertEqual(self.w.title.text(), "")
        self.select(0)
        self.assertTrue(self.w.keep.isChecked())
        self.assertFalse(self.w.keep.isEnabled())
        self.w.description.setPlainText("Revised")
        self.select(1)
        self.assertEqual(read_notes(saved), Notes("Coati", "Revised"))
        self.w.devices.refresh([])
        self.assertIsNone(self.w.current)
        self.assertIsNone(self.w.preview.file)
        self.w.close()
        self.settings.sync()
        self.w = Window(QSettings(self.settings.fileName(), QSettings.IniFormat), audio=False)
        self.addCleanup(self.dispose_window, self.w)
        self.w.show()
        self.assertEqual(self.w.destination, self.dest)
        self.w.devices.refresh([self.volume])
        self.wait()
        self.select(0)
        self.assertTrue(self.w.keep.isChecked())
        self.assertEqual(self.w.description.toPlainText(), "Revised")
        self.assertEqual(len(list(self.dest.glob("*.jpg"))), 1)
        self.assertEqual(len(list(self.folder.iterdir())), 2)

    def test_card_cannot_be_destination(self):
        self.photos()
        self.select(1)
        self.w.set_destination(self.folder)
        self.assertIsNone(self.w.destination)
        self.assertFalse(self.w.keep.isEnabled())

    def test_compact_toolbar(self):
        self.photos()
        self.w.set_destination(self.dest)
        self.w.resize(1920, 1080)
        QTest.qWait(30)
        self.assertEqual(self.w.devices.y(), self.w.paths.y())
        self.assertFalse(self.w.navigation.isVisible())
        self.assertTrue(self.w.divider.isVisible())
        self.assertLess(self.w.paths.geometry().right(), self.w.width() // 2)
        self.assertIn("Ecochontales/1", self.w.choose.text())
        self.assertIn(str(self.dest), self.w.choose.toolTip())
        width = self.w.choose.width()
        self.w.resize(2560, 1080)
        QTest.qWait(30)
        self.assertEqual(self.w.choose.width(), width)
        self.assertEqual(self.w.list.mapToGlobal(self.w.list.rect().topLeft()).y(),
                         self.w.preview.mapToGlobal(self.w.preview.rect().topLeft()).y())
        keep = self.w.keep.mapToGlobal(self.w.keep.rect().center())
        title = self.w.title.mapToGlobal(self.w.title.rect().center())
        self.assertLess(keep.x(), title.x())
        self.assertAlmostEqual(keep.y(), title.y(), delta=4)
        self.assertGreater(self.w.description.x(), self.w.title.geometry().right())
        self.assertLess(self.w.notes.width(), self.w.preview.width())
        self.w.resize(640, 600)
        QTest.qWait(30)
        self.assertGreater(self.w.paths.y(), self.w.devices.y())
        self.assertFalse(self.w.divider.isVisible())
        self.assertGreater(self.w.description.y(), self.w.title.geometry().bottom())
        self.assertEqual(self.w.title.x(), self.w.description.x())

    def test_folder_button_changes_and_restores_destination(self):
        folder = self.dest / ("Forest reserve " * 8) / "Camera 12"
        folder.mkdir(parents=True)
        self.assertEqual(self.w.choose.text(), "Choose folder…")
        with patch("trailkeep.window.QFileDialog.getExistingDirectory", return_value=str(folder)):
            self.w.choose.click()
        self.assertEqual(self.w.destination, folder)
        self.assertIn("…", self.w.choose.text())
        self.assertTrue(self.w.choose.text().endswith("Camera 12"))
        self.assertIn(str(folder), self.w.choose.toolTip())
        restored = Window(self.settings, audio=False)
        self.addCleanup(self.dispose_window, restored)
        self.assertEqual(restored.choose.text(), self.w.choose.text())
        self.assertEqual(restored.destination, folder)

    def test_browse_outside_dcim(self):
        self.photos()
        self.w.list.setFocus()
        self.wait()  # Focus selects the first item and starts its duplicate check.
        QTest.keyClick(self.w.list, Qt.Key_Up, Qt.AltModifier)
        self.wait()
        self.assertEqual(self.w.source, self.card)
        self.assertTrue(self.w.navigation.isVisible())
        self.assertFalse(self.w.up.isEnabled())
        self.assertTrue(self.w.open_button.isEnabled())
        self.w.open_folder(self.folder)
        self.wait()
        self.assertTrue(self.w.navigation.isVisible())
        self.assertEqual(self.w.folder.text(), str(self.folder))

    def test_reveal_existing_match_under_other_name(self):
        self.photos()
        existing = self.dest / "renamed photo.jpg"
        existing.write_bytes((self.folder / "1.jpg").read_bytes())
        self.w.set_destination(self.dest)
        self.select(0)
        self.assertIn(existing.name, self.w.reveal.text())
        self.assertTrue(self.w.reveal.isVisible())
        with patch("trailkeep.window.reveal_file") as reveal:
            self.w.reveal.click()
            self.wait()
            reveal.assert_called_once_with(existing)
        self.select(1)
        self.assertFalse(self.w.reveal.isVisible())
        self.select(0)
        existing.unlink()
        self.w.reveal.click()
        self.wait()
        self.assertTrue(self.w.keep.isEnabled())
        self.assertFalse(self.w.reveal.isVisible())

    def test_manual_mount_available_and_desktop_mount_detected(self):
        devices = self.w.devices
        devices.auto.setChecked(False)
        devices.refresh([Card("/dev/example", "abc", 123, "Camera", None, "vfat")])
        self.assertEqual(devices.combo.currentIndex(), 0)
        self.assertTrue(devices.action.isEnabled())
        self.assertEqual(devices.action.text(), "Mount")
        self.assertIsNone(self.w.source)
        devices.refresh([self.volume])
        self.wait()
        self.assertEqual(self.w.source, self.folder.parent)
        self.assertEqual(devices.action.text(), "Unmount")

    def video(self):
        if not which("ffmpeg"):
            self.skipTest("ffmpeg required to generate test video")
        subprocess.run([
            "ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
            "testsrc2=size=320x180:duration=3", "-metadata", "title=Forest",
            "-c:v", "mpeg4", str(self.folder / "video.mp4"),
        ], check=True)
        self.w.set_destination(self.dest)
        self.w.devices.refresh([self.volume])
        self.wait()
        self.select(0)
        player = self.w.preview.player
        self.wait(lambda: player.position() > 0 and player.videoSink().videoFrame().isValid())
        return player

    def test_scrubbing_and_shortcuts(self):
        player = self.video()
        view = self.w.preview
        player.pause()
        player.setPosition(1000)
        self.w.list.setFocus()
        QTest.keyClick(self.w.list, Qt.Key_Right)
        self.assertEqual(player.position(), 1500)
        QTest.keyClick(self.w.list, Qt.Key_Left)
        self.assertEqual(player.position(), 1000)
        view.forward.click()
        self.assertEqual(player.position(), 1500)
        view.back.click()
        self.assertEqual(player.position(), 1000)
        self.w.title.setFocus()
        QTest.keyClick(self.w.title, Qt.Key_Right)
        QTest.keyClick(self.w.title, Qt.Key_Period)
        self.assertEqual(player.position(), 1000)
        self.w.description.setFocus()
        QTest.keyClick(self.w.description, Qt.Key_Left)
        self.assertEqual(player.position(), 1000)

        slider = view.seek
        slider.setFocus()
        QTest.mouseClick(slider, Qt.LeftButton, pos=slider.rect().center())
        self.assertAlmostEqual(player.position(), 1500, delta=30)
        self.assertFalse(player.isPlaying())
        before = player.position()
        QTest.keyClick(slider, Qt.Key_Left)
        self.assertEqual(player.position(), before - 500)
        QTest.keyClick(slider, Qt.Key_Left, Qt.ShiftModifier)
        self.assertEqual(player.position(), 0)
        self.wait(lambda: view.last_frame.startTime() == 0)
        QTest.keyClick(slider, Qt.Key_Period)
        self.wait(lambda: view.last_frame.startTime() == 40000)
        QTest.keyClick(slider, Qt.Key_Comma)
        self.wait(lambda: view.last_frame.startTime() == 0)

        view.speed.setCurrentIndex(1)
        self.assertEqual(player.playbackRate(), 0.5)
        player.play()
        QTest.mousePress(slider, Qt.LeftButton, pos=slider.rect().center())
        self.assertFalse(player.isPlaying())
        point = slider.rect().center()
        point.setX(slider.width() * 3 // 4)
        QTest.mouseMove(slider, point)
        self.wait(lambda: 2150 < player.position() < 2400)
        QTest.mouseRelease(slider, Qt.LeftButton, pos=point)
        self.assertTrue(player.isPlaying())
        player.setPosition(2900)
        self.wait(lambda: player.mediaStatus() == player.MediaStatus.EndOfMedia)
        self.assertTrue(player.videoSink().videoFrame().isValid())
        view.back.click()
        self.assertEqual(player.position(), player.duration() - 500)
        self.assertFalse(player.isPlaying())

    def test_video_click_playback_and_unload(self):
        player = self.video()
        self.assertEqual(self.w.title.text(), "Forest")
        self.w.list.setFocus()
        QTest.keyClick(self.w.list, Qt.Key_Space)
        self.assertFalse(player.isPlaying())
        self.w.title.selectAll()
        QTest.keyClicks(self.w.title, "Tapir")
        self.w.description.setPlainText("Night crossing")
        self.w.keep.click()
        self.wait()
        saved = self.dest / "video.mp4"
        self.assertEqual(saved.read_bytes(), (self.folder / "video.mp4").read_bytes())
        self.assertEqual(read_notes(saved), Notes("Tapir", "Night crossing"))
        self.assertTrue(self.w.reveal.isVisible())
        self.assertIn(saved.name, self.w.reveal.text())
        with patch("trailkeep.window.subprocess.run") as send:
            self.w.reveal.click()
            self.wait()
            send.assert_called_once()
            self.assertIn("array:string:" + saved.as_uri(), send.call_args.args[0])
        self.w.devices.refresh([])
        self.assertTrue(player.source().isEmpty())
