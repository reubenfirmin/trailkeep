"""One ordered queue for lookups, imports, and subsequent metadata edits."""

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot


class Task(QRunnable):
    def __init__(self, queue, function, callback):
        super().__init__()
        self.queue = queue
        self.function = function
        self.callback = callback

    def run(self):
        try:
            result = self.function()
        except Exception as error:
            self.queue.finished.emit(self.callback, None, error)
        else:
            self.queue.finished.emit(self.callback, result, None)


class Jobs(QObject):
    finished = Signal(object, object, object)
    changed = Signal()
    progress = Signal(object, int)

    def __init__(self, parent):
        super().__init__(parent)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self.count = 0
        self.finished.connect(self.complete)

    def submit(self, function, callback):
        self.count += 1
        self.changed.emit()
        self.pool.start(Task(self, function, callback))

    @Slot(object, object, object)
    def complete(self, callback, result, error):
        self.count -= 1
        callback(result, error)
        self.changed.emit()
