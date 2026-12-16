import tempfile
import unittest
from pathlib import Path

from trailkeep.library import (
    File, Notes, keep, list_folder, match, read_notes, sidecar, write_notes,
)
from trailkeep.cards import Arrivals, cards_from, start_folder


class LibraryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.card = self.root / "card"
        self.folder = self.root / "archive"
        self.card.mkdir()
        self.folder.mkdir()
        self.path = self.card / "DSCF001.MP4"
        self.path.write_bytes(b"original")
        self.source = File.at(self.path)
        self.notes = Notes("Peccary & calf", "Río <trail>\n5:30 am")

    def test_keep_metadata_and_reimport(self):
        target, notes, dup = keep(self.source, self.folder, self.notes)
        self.assertFalse(dup)
        self.assertEqual(target.path.read_bytes(), self.path.read_bytes())
        self.assertEqual(target.modified, self.source.modified)
        self.assertEqual(read_notes(target.path), self.notes)
        self.assertEqual(list(self.card.iterdir()), [self.path])
        revised = Notes("Collared peccary", "Three adults")
        write_notes(target, revised)
        self.path = self.path.rename(self.card / "renamed.mov")
        again, notes, dup = keep(File.at(self.path), self.folder, Notes())
        self.assertTrue(dup)
        self.assertEqual(again, target)
        self.assertEqual(notes, revised)
        self.assertEqual(len(list(self.folder.iterdir())), 2)

    def test_same_size_and_name_different_content(self):
        original = self.folder / self.path.name
        original.write_bytes(b"another!")
        target, _, dup = keep(self.source, self.folder, self.notes)
        self.assertFalse(dup)
        self.assertEqual(original.read_bytes(), b"another!")
        self.assertEqual(target.path.name, "DSCF001 (2).MP4")
        self.assertEqual(match(self.source, self.folder), target)

    def test_preexisting_renamed_copy(self):
        original = self.folder / "wildlife.mp4"
        original.write_bytes(self.path.read_bytes())
        kept, _, dup = keep(self.source, self.folder, self.notes)
        self.assertTrue(dup)
        self.assertEqual(kept.path, original)
        self.assertEqual(read_notes(original), self.notes)

    def test_interrupted_import_leaves_no_partial_copy(self):
        def disconnect(*_):
            self.path.unlink()
        with self.assertRaises(OSError):
            keep(self.source, self.folder, self.notes, progress=disconnect)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_replaced_target_does_not_receive_notes(self):
        target, _, _ = keep(self.source, self.folder, self.notes)
        target.path.write_bytes(b"changed file")
        with self.assertRaises(OSError):
            write_notes(target, Notes("wrong"))
        self.assertEqual(read_notes(target.path), self.notes)

    def test_avoid_orphaned_sidecar_and_symlink(self):
        previous = sidecar(self.folder / self.path.name)
        previous.write_text("unrelated")
        alias = self.folder / "alias.mp4"
        alias.symlink_to(self.path)
        target, _, _ = keep(self.source, self.folder, self.notes)
        self.assertEqual(target.path.name, "DSCF001 (2).MP4")
        self.assertEqual(previous.read_text(), "unrelated")
        self.assertFalse(sidecar(alias).exists())

    def test_dcim_and_fallback(self):
        self.assertEqual(start_folder(self.card), self.card)
        folder = self.card / "Dcim" / "100MEDIA"
        folder.mkdir(parents=True)
        self.path.rename(folder / self.path.name)
        (folder / "image.JpG").touch()
        (folder / "ignore.txt").touch()
        (folder / "loop").symlink_to(self.card)
        self.assertEqual(start_folder(self.card), folder.parent)
        self.assertEqual(list_folder(self.card), ([folder.parent], []))
        dirs, files = list_folder(folder.parent)
        self.assertEqual(dirs, [])
        self.assertEqual([file.path.name for file in files], ["DSCF001.MP4", "image.JpG"])


class CardTests(unittest.TestCase):
    def devices(self, seq=1, mount=None, fs="vfat"):
        part = dict(fstype=fs, path="/dev/sdc1", label="Camera",
                    size=8000000000, uuid="abcd", mountpoint=mount)
        disk = {"disk-seq": seq, "type": "disk", "rm": True, "name": "sdc", "children": [part]}
        devices = [dict(disk, rm=False), disk, dict(disk, children=[], size=0, fstype=None, mountpoint=None)]
        return cards_from({"blockdevices": devices})

    def test_swap_and_manual_unmount(self):
        arrivals = Arrivals()
        cards = self.devices()
        self.assertEqual(len(cards), 1)
        self.assertIsNone(arrivals.next(cards, False))
        card = arrivals.next(cards, True)
        self.assertIn("ro", card.command())
        mounted = self.devices(mount="/run/media/user/Camera")
        self.assertEqual(mounted[0].command(), ["unmount", "--block-device", "/dev/sdc1"])
        self.assertIsNone(arrivals.next(mounted, True))
        self.assertIsNone(arrivals.next(cards, True))
        self.assertIsNotNone(arrivals.next(self.devices(seq=2), True))
        self.assertIsNone(arrivals.next([], True))
        self.assertIsNotNone(arrivals.next(cards, True))

    def test_auto_mount_only_camera_formats(self):
        self.assertIsNone(Arrivals().next(self.devices(fs="ext4"), True))
        self.assertEqual(self.devices(mount="/boot/efi"), [])
        self.assertIsNotNone(Arrivals().next(self.devices(fs="exfat"), True))
