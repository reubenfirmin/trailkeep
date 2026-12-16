import json

from PySide6.QtCore import QProcess, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QLabel, QPushButton, QWidget,
)

from .cards import Arrivals, LSBLK, cards_from


class Devices(QWidget):
    opened = Signal(object)
    releasing = Signal(object)
    notice = Signal(str)

    def __init__(self, settings):
        super().__init__()
        self.arrivals = Arrivals()
        self.cards = []
        self.busy = False
        self.pending = None
        self.skip_initial = False
        self.combo = QComboBox()
        self.combo.setMinimumContentsLength(23)
        self.combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.combo.setAccessibleName("Camera card")
        self.combo.currentTextChanged.connect(self.combo.setToolTip)
        self.combo.activated.connect(self.selected)
        self.action = QPushButton("Mount")
        self.action.clicked.connect(self.operate)
        self.auto = QCheckBox("Auto-mount")
        self.auto.setToolTip("Mount new removable FAT and exFAT volumes read-only")
        self.auto.setChecked(settings.value("automount", True, type=bool))
        self.auto.toggled.connect(lambda enabled: settings.setValue("automount", enabled))
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel("Card"))
        row.addWidget(self.combo, 1)
        row.addWidget(self.action)
        row.addWidget(self.auto)
        self.probe = QProcess(self)
        self.probe.finished.connect(self.scanned)
        self.probe.errorOccurred.connect(self.discovery_error)
        self.operation = QProcess(self)
        self.operation.finished.connect(self.completed)
        self.operation.errorOccurred.connect(self.operation_error)
        self.timer = QTimer(self, interval=1500)
        self.timer.timeout.connect(self.poll)
        self.update_controls()

    def start(self, *, skip_initial=False):
        self.skip_initial = skip_initial
        self.timer.start()
        self.poll()

    def poll(self):
        if not self.pending and self.probe.state() == QProcess.NotRunning:
            self.probe.start("lsblk", LSBLK)

    def discovery_error(self, *_):
        self.timer.stop()
        self.notice.emit("Card detection unavailable. Use Open folder or install util-linux.")

    def scanned(self, code, *_):
        if self.pending:
            return
        try:
            if code:
                self.discovery_error()
                return
            self.refresh(cards_from(json.loads(bytes(self.probe.readAllStandardOutput()))))
        except (ValueError, KeyError):
            self.discovery_error()

    def refresh(self, cards):
        if self.skip_initial:
            self.arrivals.seen.update(c.key for c in cards)
            self.skip_initial = False
        old = self.combo.currentData()
        if self.cards != cards:
            for previous in self.cards:
                if previous.root and previous not in cards:
                    self.releasing.emit(previous)
            self.cards = cards
            self.combo.clear()
            for i, card in enumerate(cards):
                self.combo.addItem(card.name, card)
                if old and card.key == old.key:
                    self.combo.setCurrentIndex(i)
            if cards and self.combo.currentIndex() < 0:
                self.combo.setCurrentIndex(0)
            self.update_controls()
            # A desktop automounter or a successful manual mount can supply the path.
            current = self.combo.currentData()
            if current and current.root and old and current.key == old.key and not old.root:
                self.arrivals.seen.add(current.key)
                self.opened.emit(current)
        if self.busy:
            self.arrivals.seen.intersection_update(c.key for c in cards)
            return
        arrival = self.arrivals.next(cards, self.auto.isChecked())
        if arrival:
            self.combo.setCurrentIndex(cards.index(arrival))
            self.selected()
            if not arrival.root:
                self.operate()

    def selected(self, *_):
        self.update_controls()
        card = self.combo.currentData()
        if card and card.root:
            self.opened.emit(card)

    def update_controls(self):
        card = self.combo.currentData()
        self.combo.setPlaceholderText("No camera card detected")
        self.combo.setEnabled(bool(card) and not self.pending and not self.busy)
        self.action.setEnabled(self.combo.isEnabled())
        self.action.setText("Unmount" if card and card.root else "Mount")

    def operate(self):
        card = self.combo.currentData()
        if not card or self.busy or self.pending:
            return
        self.pending = card
        self.arrivals.seen.add(card.key)
        self.update_controls()
        if card.root:
            self.releasing.emit(card)
        self.notice.emit("Unmounting…" if card.root else "Mounting read-only…")
        self.operation.start("udisksctl", card.command())

    def operation_error(self, error):
        if error == QProcess.FailedToStart:
            self.completed(1, message="Install udisks2 to mount or unmount cards.")

    def completed(self, code, *_, message=""):
        card = self.pending
        self.pending = None
        error = bytes(self.operation.readAllStandardError()).decode(errors="replace").strip()
        self.operation.readAllStandardOutput()
        if code:
            if card.root:
                self.opened.emit(card)
            self.notice.emit(message or error or "Card operation failed.")
        elif card.root:
            self.notice.emit("Unmounted. You can remove the card.")
        else:
            self.notice.emit("Card mounted.")
        self.update_controls()
        self.poll()
