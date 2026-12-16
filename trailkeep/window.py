import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QSettings, QSignalBlocker, QTimer, QStandardPaths, QUrl
from PySide6.QtGui import QDesktopServices, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QBoxLayout, QCheckBox, QFileDialog, QFrame,
    QHeaderView, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QPlainTextEdit,
    QPushButton, QSizePolicy, QSplitter, QStyle, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from . import library
from .cards import start_folder
from .devices import Devices
from .jobs import Jobs
from .library import File, Notes
from .preview import Preview, button


@dataclass
class Clip:
    source: File
    row: QTreeWidgetItem
    notes: Notes = Notes()
    edited: bool = False
    loaded: bool = False
    looking: bool = False
    copying: bool = False
    target: File | None = None
    error: str = ""


def folder_caption(folder, metrics):
    if folder is None:
        return "Choose folder…"
    home = Path.home()
    if folder.is_relative_to(home):
        folder = Path("~") / folder.relative_to(home)
    limit = metrics.horizontalAdvance("0") * 42
    return metrics.elidedText(str(folder), Qt.ElideMiddle, limit).replace("&", "&&")


class NoteFields(QWidget):
    """Keep related fields together, even when the user moves the splitter."""

    def __init__(self, keep, title, reveal, description):
        super().__init__()
        self.fields = QBoxLayout(QBoxLayout.TopToBottom, self)
        self.fields.setContentsMargins(0, 0, 0, 0)
        gap = self.style().pixelMetric(QStyle.PM_LayoutHorizontalSpacing)
        title_row = QHBoxLayout()
        title_row.setSpacing(gap)
        title_label = QLabel("&Title")
        title_label.setBuddy(title)
        title_row.addWidget(keep)
        title_row.addWidget(title_label)
        title_row.addWidget(title, 1)
        title_row.addWidget(reveal)
        self.fields.addLayout(title_row)

        notes_row = QHBoxLayout()
        notes_row.setSpacing(gap)
        self.label = QLabel("&Description")
        self.label.setBuddy(description)
        notes_row.addWidget(self.label)
        notes_row.addWidget(description, 1)
        self.fields.addLayout(notes_row)
        self.description = description
        self.label_width = keep.sizeHint().width() + title_label.sizeHint().width() + gap
        self.unit = self.fontMetrics().horizontalAdvance("0")
        self.setMaximumWidth(self.label_width + self.label.sizeHint().width() + 131 * self.unit)
        self.wide = None

    def resizeEvent(self, event):
        super().resizeEvent(event)
        wide = self.width() >= self.label_width + self.label.sizeHint().width() + 94 * self.unit
        if self.wide == wide:
            return
        self.wide = wide
        self.fields.setDirection(QBoxLayout.LeftToRight if wide else QBoxLayout.TopToBottom)
        self.fields.setSpacing(3 * self.unit if wide else self.style().pixelMetric(QStyle.PM_LayoutVerticalSpacing))
        self.fields.setStretch(0, 2 if wide else 0)
        self.fields.setStretch(1, 3 if wide else 0)
        self.label.setAlignment(Qt.AlignVCenter if wide else Qt.AlignTop)
        self.label.setMinimumWidth(0 if wide else self.label_width)
        self.description.setFixedHeight(self.fontMetrics().lineSpacing() * (2 if wide else 4) + 12)


def lookup(source, folder):
    target = library.match(source, folder) if folder else None
    notes = library.read_notes(target.path) if target else None
    if notes is None:
        notes = library.read_notes(source.path)
    return target, notes


def reveal_file(path):
    """Ask the desktop to select the media file, even when sorted by capture date."""
    subprocess.run([
        "dbus-send", "--session", "--print-reply", "--dest=org.freedesktop.FileManager1",
        "/org/freedesktop/FileManager1", "org.freedesktop.FileManager1.ShowItems",
        "array:string:" + path.as_uri().replace(",", "%2C"), "string:",
    ], check=True, capture_output=True, timeout=4)


class Window(QMainWindow):
    def __init__(self, settings=None, *, audio=True):
        super().__init__()
        self.settings = settings or QSettings()
        last = self.settings.value("destination", "")
        self.destination = Path(last) if last else None
        self.source = None
        self.card_root = None
        self.current = None
        self.clips = {}
        self.jobs = Jobs(self)
        self.jobs.changed.connect(self.update_busy)
        self.jobs.progress.connect(self.progress)
        self.save_timer = QTimer(self, singleShot=True, interval=450)
        self.save_timer.timeout.connect(self.save)
        self.setWindowTitle("TrailKeep")
        self.setWindowIcon(QIcon(str(Path(__file__).with_name("trailkeep.png"))))
        self.resize(1180, 760)
        center = QWidget()
        self.setCentralWidget(center)
        layout = QVBoxLayout(center)
        layout.setContentsMargins(6, 4, 6, 0)
        top = QHBoxLayout()
        layout.addLayout(top)
        self.toolbar = QBoxLayout(QBoxLayout.TopToBottom)
        top.addLayout(self.toolbar)
        top.addStretch(1)
        self.devices = Devices(self.settings)
        self.devices.opened.connect(self.open_card)
        self.devices.releasing.connect(self.release)
        self.devices.notice.connect(self.notify)
        self.toolbar.addWidget(self.devices)
        self.divider = QFrame()
        self.divider.setFrameShape(QFrame.VLine)
        self.divider.setFrameShadow(QFrame.Sunken)
        self.toolbar.addWidget(self.divider)
        self.paths = self.path_controls()
        self.toolbar.addWidget(self.paths, 0, Qt.AlignLeft)
        self.update_destination()

        splitter = QSplitter()
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(self.browser())
        splitter.addWidget(self.editor(audio))
        splitter.setSizes([420, 740])
        splitter.setStretchFactor(1, 1)
        layout.addWidget(splitter, 1)
        self.name = QLabel()
        self.name.setTextFormat(Qt.PlainText)
        self.name.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        self.name.setMaximumWidth(self.fontMetrics().horizontalAdvance("M" * 24))
        self.hint = QLabel()
        self.hint.setTextFormat(Qt.PlainText)
        self.hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.count = QLabel("No folder open")
        self.summary = QLabel()
        self.statusBar().addWidget(self.count)
        self.statusBar().addWidget(self.name)
        self.statusBar().addWidget(self.hint, 1)
        self.statusBar().addPermanentWidget(self.summary)
        self.clear_source()
        QShortcut(QKeySequence("Ctrl+K"), self, activated=self.keep.click)
        QShortcut(QKeySequence.Open, self, activated=self.browse)
        QShortcut(QKeySequence("Alt+Up"), self, activated=self.up.click)
        QShortcut(QKeySequence("F5"), self, activated=self.refresh)
        self.preview.bind_keys(self.list)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.layout_toolbar()

    def layout_toolbar(self):
        gap = self.fontMetrics().height()
        needed = self.devices.sizeHint().width() + self.paths.sizeHint().width() + 2 * gap + 20
        wide = self.width() >= needed
        self.divider.setVisible(wide)
        self.toolbar.setSpacing(gap if wide else 4)
        self.toolbar.setDirection(QBoxLayout.LeftToRight if wide else QBoxLayout.TopToBottom)

    def path_controls(self):
        panel = QWidget()
        bar = QHBoxLayout(panel)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.addWidget(QLabel("Keep in"))
        self.choose = QPushButton()
        self.choose.setIcon(self.style().standardIcon(QStyle.SP_DirIcon))
        self.choose.clicked.connect(self.choose_destination)
        bar.addWidget(self.choose)
        return panel

    def update_destination(self):
        self.choose.setText(folder_caption(self.destination, self.choose.fontMetrics()))
        tip = "Choose destination folder"
        if self.destination:
            tip += f"\n{self.destination}"
        self.choose.setToolTip(tip)
        self.choose.setAccessibleName(tip)
        self.layout_toolbar()

    def browser(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        self.navigation = QWidget()
        bar = QHBoxLayout(self.navigation)
        bar.setContentsMargins(0, 0, 0, 0)
        self.folder = QLineEdit()
        self.folder.setReadOnly(True)
        self.folder.setAccessibleName("Source folder")
        self.folder.setPlaceholderText("Source folder")
        self.folder.textChanged.connect(self.folder.setToolTip)
        bar.addWidget(self.folder, 1)
        self.up = button(self, QStyle.SP_FileDialogToParent, "Parent folder (Alt+Up)")
        self.up.clicked.connect(self.parent_folder)
        bar.addWidget(self.up)
        self.open_button = QPushButton("Open…")
        self.open_button.setToolTip("Open a source folder (Ctrl+O)")
        self.open_button.clicked.connect(self.browse)
        bar.addWidget(self.open_button)
        layout.addWidget(self.navigation)
        self.list = QTreeWidget()
        self.list.setContextMenuPolicy(Qt.ActionsContextMenu)
        self.list.addAction("Open source folder…", self.browse)
        self.parent_action = self.list.addAction("Parent folder", self.parent_folder)
        self.list.setHeaderLabels(["Name", "Modified", "Status"])
        self.list.setRootIsDecorated(False)
        self.list.setUniformRowHeights(True)
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list.setAlternatingRowColors(True)
        header = self.list.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.list.setColumnWidth(2, 88)
        self.list.currentItemChanged.connect(self.select)
        self.list.itemActivated.connect(self.activate)
        layout.addWidget(self.list, 1)
        return panel

    def editor(self, audio):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(6, 0, 0, 0)
        self.preview = Preview(audio)
        self.preview.metadata.connect(self.metadata)
        layout.addWidget(self.preview, 1)
        self.keep = QCheckBox("Keep")
        self.keep.setToolTip("Copy once to the selected folder (Ctrl+K)")
        self.keep.clicked.connect(self.copy)
        self.title = QLineEdit()
        self.title.textEdited.connect(self.edit)
        self.reveal = QPushButton("Show in folder")
        self.reveal.setIcon(self.style().standardIcon(QStyle.SP_DirOpenIcon))
        self.reveal.clicked.connect(self.show_target)
        self.description = QPlainTextEdit()
        self.description.setTabChangesFocus(True)
        self.description.textChanged.connect(self.edit)
        self.notes = NoteFields(self.keep, self.title, self.reveal, self.description)
        layout.addWidget(self.notes)
        return panel

    def show_target(self):
        clip = self.current
        if not clip or not clip.target:
            return
        path = clip.target.path
        if not path.is_file():
            self.notify(f"Saved file missing. Checking for another copy of {path.name}.")
            clip.target = None
            self.check(clip)
            self.update_keep()
            return

        def revealed(_, error):
            if error and not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent))):
                self.notify(f"Could not open the file manager. Saved file: {path}")

        self.jobs.submit(lambda: reveal_file(path), revealed)

    def notify(self, text):
        self.statusBar().showMessage(text, 5000)

    def choose_destination(self):
        start = str(self.destination or QStandardPaths.writableLocation(QStandardPaths.MoviesLocation))
        selected = QFileDialog.getExistingDirectory(self, "Keep media in", start)
        if selected:
            self.set_destination(Path(selected).resolve())

    def set_destination(self, folder):
        if self.on_card(folder):
            self.notify("Choose a folder outside the camera card.")
            return
        if self.jobs.count or self.save_timer.isActive():
            self.notify("Wait for pending work to finish before changing the destination.")
            return
        self.destination = folder
        self.update_destination()
        self.settings.setValue("destination", str(folder))
        self.notify(f"Keeping media in {folder}")
        for clip in self.clips.values():
            clip.target = None
            clip.error = ""
            self.status(clip, "")
        if self.current:
            self.check(self.current)
        self.update_keep()

    def open_card(self, card):
        try:
            self.open_folder(start_folder(card.root), card.root)
        except OSError as error:
            self.notify(str(error))

    def release(self, card):
        if self.source and self.source.is_relative_to(card.root):
            self.clear_source()
            self.notify("Card disconnected.")

    def browse(self):
        if self.jobs.count or self.devices.pending:
            return
        chosen = QFileDialog.getExistingDirectory(
            self, "Open media folder", str(self.source or Path.home())
        )
        if chosen:
            path = Path(chosen).resolve()
            card = next((c for c in self.devices.cards if c.root and path.is_relative_to(c.root)), None)
            self.open_folder(path, card.root if card else None)

    def parent_folder(self):
        if self.source:
            self.open_folder(self.source.parent, self.card_root)

    def refresh(self):
        if self.source and not self.jobs.count and not self.devices.pending:
            self.open_folder(self.source, self.card_root)

    def clear_source(self):
        self.flush()
        self.current = self.source = self.card_root = None
        self.clips.clear()
        self.list.clear()
        self.folder.clear()
        self.navigation.show()
        self.count.setText("No folder open")
        self.select(None)
        self.preview.clear("Insert a camera card or open a folder to begin.")
        self.update_busy()

    def open_folder(self, folder, root=None):
        self.clear_source()
        self.source = folder
        self.card_root = root
        self.folder.setText(str(folder))
        card_dcim = root and folder.parent == root and folder.name.casefold() == "dcim"
        self.navigation.setVisible(not card_dcim)
        self.update_busy()
        self.preview.clear("Reading folder…")
        self.notify("")

        def ready(result, error):
            if self.source != folder:
                return
            if error:
                self.navigation.show()
                self.preview.clear(str(error))
                self.count.setText("Unable to read folder")
                return
            directories, files = result
            if not files:
                self.navigation.show()
            for path in directories:
                row = QTreeWidgetItem(self.list, [path.name])
                row.setIcon(0, self.style().standardIcon(QStyle.SP_DirIcon))
                row.setData(0, Qt.UserRole, path)
            for file in files:
                date = datetime.fromtimestamp(file.modified / 1e9).strftime("%Y-%m-%d %H:%M")
                row = QTreeWidgetItem(self.list, [file.path.name, date])
                row.setToolTip(0, str(file.path.relative_to(folder)))
                row.setData(0, Qt.UserRole, file.path)
                self.clips[file.path] = Clip(file, row)
            photos = sum(f.path.suffix.lower() in library.PHOTOS for f in files)
            self.count.setText(f"{len(files) - photos} videos   ·   {photos} photos")
            if files:
                self.preview.clear()
            elif directories:
                self.preview.clear("Double-click a folder to look inside.")
            else:
                self.preview.clear("No supported media here. Open another folder.")

        self.jobs.submit(lambda: library.list_folder(folder), ready)

    def activate(self, row, _column):
        path = row.data(0, Qt.UserRole)
        if path not in self.clips and not self.jobs.count:
            self.open_folder(path, self.card_root)

    def select(self, row, *_):
        self.flush()
        clip = self.clips.get(row.data(0, Qt.UserRole)) if row else None
        self.current = clip
        self.name.setText(clip.source.path.name if clip else "")
        self.name.setToolTip(self.name.text())
        self.title.setEnabled(bool(clip))
        self.description.setEnabled(bool(clip))
        self.show_notes()
        if clip:
            self.preview.load(clip.source)
            if not (clip.copying or clip.looking or clip.target):
                self.check(clip)
        else:
            self.preview.clear("Double-click a folder to look inside.")
        self.update_keep()

    def check(self, clip):
        folder = self.destination if self.valid_destination() else None
        clip.looking = True
        self.status(clip, "Checking")

        def checked(result, error):
            clip.looking = False
            if error:
                clip.error = str(error)
                self.status(clip, "Error")
            else:
                clip.error = ""
                clip.target, notes = result
                if notes is not None and not clip.edited:
                    clip.notes, clip.loaded = notes, True
                    if clip is self.current:
                        self.show_notes()
                self.status(clip, "Kept" if clip.target else "")
                if clip.target and clip.edited:
                    self.save(clip)
            self.update_keep()

        self.jobs.submit(lambda: lookup(clip.source, folder), checked)

    def metadata(self, file, notes):
        clip = self.current
        if clip and clip.source == file and not (clip.edited or clip.loaded or clip.copying):
            clip.notes = notes
            self.show_notes()

    def show_notes(self):
        notes = self.current.notes if self.current else Notes()
        with QSignalBlocker(self.description):
            self.title.setText(notes.title)
            self.description.setPlainText(notes.description)

    def edit(self, *_):
        clip = self.current
        if clip:
            clip.notes = Notes(self.title.text(), self.description.toPlainText())
            clip.edited = True
            if clip.target:
                self.save_timer.start()
                self.update_busy()

    def flush(self):
        if self.save_timer.isActive():
            self.save_timer.stop()
            self.save()

    def save(self, clip=None):
        clip = clip or self.current
        if not clip or not clip.target:
            return
        target, notes = clip.target, clip.notes
        self.status(clip, "Saving")

        def saved(_, error):
            clip.error = str(error) if error else ""
            self.status(clip, "Error" if error else "Kept")
            if error:
                self.notify(f"Metadata save failed for {target.path.name}. {error}")
            elif notes == clip.notes:
                clip.edited = False
            self.update_keep()

        self.jobs.submit(lambda: library.write_notes(target, notes), saved)

    def copy(self):
        clip = self.current
        if not clip or not self.valid_destination() or clip.target or clip.looking or clip.copying:
            self.update_keep()
            return
        clip.copying = True
        clip.error = ""
        self.status(clip, "Queued")
        self.update_keep()
        folder, notes, edited = self.destination, clip.notes, clip.edited

        def import_clip():
            def progress(done, size):
                self.jobs.progress.emit(clip, int(100 * done / max(1, size)))
            return library.keep(clip.source, folder, notes, edited, progress)

        def copied(result, error):
            clip.copying = False
            if error:
                clip.error = str(error)
                self.status(clip, "Error")
                self.notify(f"Could not keep {clip.source.path.name}. {error}")
            else:
                clip.target, saved_notes, duplicate = result
                self.status(clip, "Kept")
                verb = "Already kept" if duplicate else "Saved"
                self.notify(f"{verb}  ·  {clip.target.path}")
                clip.loaded = True
                if clip.notes != notes:
                    self.save(clip)
                else:
                    clip.notes, clip.edited = saved_notes, False
                    if self.current is clip:
                        self.show_notes()
            self.update_keep()

        self.jobs.submit(import_clip, copied)

    def progress(self, clip, percent):
        self.status(clip, f"{percent}%")

    def status(self, clip, text):
        if self.clips.get(clip.source.path) is clip:
            clip.row.setText(2, text)
            clip.row.setToolTip(2, clip.error or (str(clip.target.path) if clip.target else text))

    def on_card(self, folder):
        if self.card_root and folder.is_relative_to(self.card_root):
            return True
        return any(c.root and self.source and self.source.is_relative_to(c.root)
                   and folder.is_relative_to(c.root)
                   for c in self.devices.cards)

    def valid_destination(self):
        return (self.destination is not None and self.destination.is_dir()
                and not self.on_card(self.destination.resolve()))

    def update_keep(self):
        clip = self.current
        target = clip.target if clip else None
        self.reveal.setVisible(bool(target))
        if target:
            self.reveal.setToolTip(f"Show in folder\n{target.path}")
            name = self.fontMetrics().elidedText(target.path.name, Qt.ElideMiddle, 180)
            self.reveal.setText("Show " + name.replace("&", "&&"))
        self.keep.setChecked(bool(clip and (clip.target or clip.copying)))
        self.keep.setEnabled(bool(clip and not clip.target and not clip.copying
                                  and not clip.looking and self.valid_destination()))
        if clip and clip.error:
            text = clip.error
        elif not self.valid_destination():
            text = "Choose a destination folder outside the camera card."
        elif clip and clip.looking:
            text = "Checking for an existing copy…"
        elif clip and clip.copying:
            text = "Copying in the background. You can review the next clip."
        elif target:
            text = f"Kept {target.path.name} ({target.size / 1024**2:.1f} MiB). Metadata edits save automatically."
        else:
            text = "Check Keep to copy the original and save your notes in an XMP file."
        self.hint.setText(text)
        self.hint.setToolTip(text)

    def update_busy(self):
        busy = bool(self.jobs.count or self.save_timer.isActive())
        self.devices.busy = busy
        self.devices.update_controls()
        self.choose.setEnabled(not busy)
        self.open_button.setEnabled(not busy)
        self.up.setEnabled(bool(not busy and self.source and self.source != self.card_root
                                and self.source != self.source.parent))
        self.parent_action.setEnabled(self.up.isEnabled())
        self.summary.setText(f"Working  ·  {self.jobs.count} pending" if self.jobs.count else "")

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Space and QApplication.focusWidget() not in (self.title, self.description):
            self.preview.toggle()
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event):
        self.flush()
        if self.jobs.count or self.devices.pending:
            event.ignore()
            self.notify("Wait for pending work to finish before closing.")
            return
        self.devices.timer.stop()
        self.devices.probe.kill()
        self.preview.clear()
        super().closeEvent(event)
