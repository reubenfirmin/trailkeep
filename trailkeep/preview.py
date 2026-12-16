from PySide6.QtCore import Qt, QUrl, Signal, QSignalBlocker, QSize, QTimer
from PySide6.QtGui import QImageReader, QKeySequence, QPixmap, QShortcut
from PySide6.QtMultimedia import QAudioOutput, QMediaMetaData, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QComboBox, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QSlider, QStackedWidget,
    QStyle, QStyleOptionSlider, QToolButton, QToolTip, QVBoxLayout, QWidget,
)

from .library import Notes, PHOTOS


def button(parent, icon, tip):
    widget = QPushButton(parent)
    widget.setIcon(parent.style().standardIcon(icon))
    widget.setToolTip(tip)
    widget.setAccessibleName(tip)
    widget.setIconSize(QSize(22, 22))
    return widget


def clock(ms):
    minutes, seconds = divmod(ms // 1000, 60)
    return f"{minutes:02}:{seconds:02}.{ms % 1000:03}"


class Timeline(QSlider):
    """Scrub from anywhere on the track, including outside the handle."""

    def __init__(self):
        super().__init__(Qt.Horizontal)
        self.setAccessibleName("Playback position")
        self.setMouseTracking(True)
        self.setMinimumWidth(100)
        self.setSingleStep(500)
        self.setPageStep(5000)

    def at(self, event):
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        handle = self.style().subControlRect(
            QStyle.CC_Slider, option, QStyle.SC_SliderHandle, self
        )
        return QStyle.sliderValueFromPosition(
            0, self.maximum(), round(event.position().x() - handle.width() / 2),
            self.width() - handle.width(), option.upsideDown,
        )

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.setSliderDown(True)
            self.setSliderPosition(self.at(event))
        else:
            event.ignore()

    def mouseMoveEvent(self, event):
        ms = self.at(event)
        if self.isSliderDown():
            self.setSliderPosition(ms)
        else:
            QToolTip.showText(event.globalPosition().toPoint(), clock(ms), self)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.isSliderDown():
            self.setSliderPosition(self.at(event))
            self.setSliderDown(False)


class Preview(QWidget):
    metadata = Signal(object, object)

    def __init__(self, audio=True):
        super().__init__()
        self.file = None
        self.original = None
        self.last_frame = None
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self) if audio else None
        if self.audio:
            self.player.setAudioOutput(self.audio)
        self.stack = QStackedWidget()
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.PlainText)
        self.message.setAlignment(Qt.AlignCenter)
        self.video = QVideoWidget()
        self.video.setFocusPolicy(Qt.ClickFocus)
        self.photo = QLabel()
        self.photo.setAlignment(Qt.AlignCenter)
        for page in (self.message, self.video, self.photo):
            page.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
            self.stack.addWidget(page)
        self.stack.setMinimumSize(280, 160)
        self.player.setVideoOutput(self.video)

        self.play = button(self, QStyle.SP_MediaPlay, "Play or pause (Space)")
        self.play.clicked.connect(self.toggle)
        self.seek = Timeline()
        self.scrub_timer = QTimer(self, singleShot=True, interval=45)
        self.scrub_timer.timeout.connect(self.scrub_preview)
        self.seek.sliderPressed.connect(self.begin_scrub)
        self.seek.sliderMoved.connect(self.scrub)
        self.seek.sliderReleased.connect(self.end_scrub)
        self.seek.actionTriggered.connect(
            lambda _: self.seek_to(self.seek.sliderPosition())
            if not self.seek.isSliderDown() else None
        )
        self.time = QLabel()
        self.time.setMinimumWidth(self.fontMetrics().horizontalAdvance("00:00.000 / 00:00.000"))
        self.speed = QComboBox()
        self.speed.setAccessibleName("Playback speed")
        self.speed.setToolTip("Playback speed")
        for rate in (0.25, 0.5, 1, 1.5, 2, 4):
            self.speed.addItem(f"{rate}×", rate)
        self.speed.setCurrentIndex(2)
        self.speed.currentIndexChanged.connect(
            lambda _: self.player.setPlaybackRate(self.speed.currentData())
        )
        self.mute = button(self, QStyle.SP_MediaVolume, "Mute or restore audio")
        self.mute.setVisible(audio)
        self.mute.clicked.connect(self.toggle_mute)
        self.controls = QWidget()
        row = QHBoxLayout(self.controls)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.back = self.step_button("−0.5 s", "Back half a second (Left)", lambda: self.jump(-500))
        self.previous = self.step_button("−1f", "Previous frame (,)", lambda: self.step(-1))
        self.next = self.step_button("+1f", "Next frame (.)", lambda: self.step(1))
        self.forward = self.step_button("+0.5 s", "Forward half a second (Right)", lambda: self.jump(500))
        for widget in (self.back, self.previous, self.play, self.next, self.forward,
                       self.seek, self.time, self.speed, self.mute):
            row.addWidget(widget, int(widget is self.seek))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.stack, 1)
        layout.addWidget(self.controls)
        self.player.positionChanged.connect(self.position)
        self.player.durationChanged.connect(self.duration)
        self.player.playbackStateChanged.connect(self.play_state)
        self.player.errorOccurred.connect(self.error)
        self.player.metaDataChanged.connect(self.read_metadata)
        self.player.videoSink().videoFrameChanged.connect(self.frame_changed)
        self.player.mediaStatusChanged.connect(self.media_status)
        self.bind_keys(self)
        self.clear()

    def step_button(self, label, tip, action):
        control = QToolButton()
        control.setText(label)
        control.setToolTip(tip)
        control.setAccessibleName(tip)
        control.setAutoRepeat(True)
        control.setAutoRepeatInterval(120)
        control.clicked.connect(action)
        return control

    def bind_keys(self, widget):
        for key, action in (
            ("Space", self.toggle),
            ("Left", lambda: self.jump(-500)), ("Right", lambda: self.jump(500)),
            ("Shift+Left", lambda: self.jump(-5000)), ("Shift+Right", lambda: self.jump(5000)),
            (",", lambda: self.step(-1)), (".", lambda: self.step(1)),
        ):
            shortcut = QShortcut(QKeySequence(key), widget, activated=action)
            shortcut.setContext(Qt.WidgetWithChildrenShortcut)
            shortcut.setAutoRepeat(key != "Space")

    def frame_changed(self, frame):
        if self.file and frame.isValid():
            self.last_frame = frame

    def media_status(self, status):
        # Qt clears the video sink at EOF. Leave the last image available for review.
        if status == QMediaPlayer.EndOfMedia and self.last_frame is not None:
            self.player.videoSink().setVideoFrame(self.last_frame)

    def clear(self, message="Select a video or photo to preview it."):
        self.scrub_timer.stop()
        self.resume = False
        with QSignalBlocker(self.seek):
            self.seek.setSliderDown(False)
        self.last_frame = None
        self.file = self.original = None
        self.photo.clear()
        self.player.stop()
        self.player.setSource(QUrl())
        self.controls.hide()
        self.message.setText(message)
        self.stack.setCurrentWidget(self.message)

    def load(self, file):
        self.clear()
        self.file = file
        if file.path.suffix.lower() in PHOTOS:
            reader = QImageReader(str(file.path))
            reader.setAutoTransform(True)
            size = reader.size()
            if size.isValid() and max(size.width(), size.height()) > 3200:
                reader.setScaledSize(size.scaled(3200, 3200, Qt.KeepAspectRatio))
            image = reader.read()
            if image.isNull():
                self.message.setText(reader.errorString())
                return
            self.original = QPixmap.fromImage(image)
            self.stack.setCurrentWidget(self.photo)
            self.scale_photo()
            return
        self.stack.setCurrentWidget(self.video)
        self.controls.show()
        self.duration(0)
        self.player.setSource(QUrl.fromLocalFile(str(file.path)))
        self.player.play()

    def scale_photo(self):
        if self.original:
            self.photo.setPixmap(self.original.scaled(
                self.stack.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation
            ))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.scale_photo()

    def read_metadata(self):
        if self.file and self.player.source().toLocalFile() == str(self.file.path):
            data = self.player.metaData()
            self.metadata.emit(self.file, Notes(
                data.stringValue(QMediaMetaData.Title),
                data.stringValue(QMediaMetaData.Description),
            ))

    def error(self, code, message):
        if self.file and code != QMediaPlayer.NoError:
            self.message.setText(f"Cannot play {self.file.path.name}\n{message}")
            self.stack.setCurrentWidget(self.message)

    def play_state(self, state):
        icon = QStyle.SP_MediaPause if state == QMediaPlayer.PlayingState else QStyle.SP_MediaPlay
        self.play.setIcon(self.style().standardIcon(icon))

    def toggle(self):
        if self.player.isPlaying():
            self.player.pause()
        elif self.controls.isVisible():
            self.player.play()

    def toggle_mute(self):
        self.audio.setMuted(not self.audio.isMuted())
        icon = QStyle.SP_MediaVolumeMuted if self.audio.isMuted() else QStyle.SP_MediaVolume
        self.mute.setIcon(self.style().standardIcon(icon))

    def seek_to(self, ms):
        if not self.player.isSeekable():
            return
        if self.player.playbackState() == QMediaPlayer.StoppedState:
            self.player.pause()
        self.player.setPosition(max(0, min(ms, self.player.duration())))

    def jump(self, delta):
        self.seek_to(self.player.position() + delta)

    def step(self, direction):
        if not self.player.isSeekable():
            return
        self.player.pause()
        frame = self.last_frame
        fps = self.player.metaData().value(QMediaMetaData.VideoFrameRate) or 25
        period = 1000 / fps if fps > 0 else 40
        if frame and frame.startTime() >= 0 and frame.endTime() > frame.startTime():
            # A frame boundary can belong to either image. Seek inside the adjacent
            # frame, using actual timestamps for cameras with uneven frame durations.
            if direction > 0:
                ms = frame.endTime() // 1000 + 1
            else:
                ms = round(frame.startTime() / 1000 - period / 2)
        else:
            ms = self.player.position() + round(direction * period)
        self.seek_to(ms)

    def begin_scrub(self):
        self.resume = self.player.isPlaying()
        self.player.pause()

    def scrub(self, ms):
        self.show_time(ms)
        if not self.scrub_timer.isActive():
            self.scrub_timer.start()

    def scrub_preview(self):
        self.seek_to(self.seek.sliderPosition())

    def end_scrub(self):
        self.scrub_timer.stop()
        self.scrub_preview()
        if self.resume:
            self.player.play()

    def position(self, ms):
        if not self.seek.isSliderDown():
            self.seek.setValue(ms)
            self.show_time(ms)

    def show_time(self, ms):
        self.time.setText(f"{clock(ms)} / {clock(self.seek.maximum())}")

    def duration(self, ms):
        self.seek.setRange(0, ms)
        self.seek.setEnabled(ms > 0)
        self.position(self.player.position())
