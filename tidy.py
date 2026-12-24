"""Python looks for garbage wherever the program happens to be, also in the
thread that talks to a server or in the middle of painting. When it finds a
window there, one whose parts point at each other, Qt takes it apart in the
wrong thread: the program hangs for ever or ends without a word (seen
23.12.2026, once in a test's thread, once in a paint event).

So it is looked for from a timer of the thread the windows live in, between two
things it does, and nowhere else."""
import gc
import time

from PyQt6.QtCore import QObject, QTimer

EVERY_MS = 1000
FULL_S = 300                    # all of it (a tenth of a second and more) at most every five minutes


class Tidy(QObject):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.most = gc.get_threshold()
        self._full = time.monotonic()
        gc.disable()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.now)
        self._timer.start(EVERY_MS)

    def now(self) -> int:
        """The generation that was gone through, -1: nothing to do yet."""
        young, middle, old = gc.get_count()
        if old > self.most[2] and time.monotonic() - self._full > FULL_S:
            self._full, which = time.monotonic(), 2
        elif middle > self.most[1]:
            which = 1
        elif young > self.most[0]:
            which = 0
        else:
            return -1
        gc.collect(which)
        return which

    def stop(self):
        self._timer.stop()
        gc.enable()
