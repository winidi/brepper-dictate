"""The two large downloads of the set-up, the speech recognition and the
language model. They belong to the program and not to a window: closing the
window does not end one, and every window shows the same state.

    load = Load(lambda say, share, stop: local_stt.download_model(say, share, model, stop))
    load.changed.connect(…)
    load.start()

Without internet it waits and goes on by itself. Anything else that goes wrong
is said, and start() tries again; what came already is kept (fetch.py)."""
import threading

from PyQt6.QtCore import QObject, pyqtSignal

import core
import fetch
from i18n import tr

WAITS = (5, 10, 20, 30)         # seconds until the internet is asked for again; the last one from then on
IDLE, LOADING, WAITING, FAILED, READY = "idle", "loading", "waiting", "failed", "ready"


class Load(QObject):
    changed = pyqtSignal()
    finished = pyqtSignal(bool)
    _news = pyqtSignal(int, str, str, object)

    def __init__(self, work, parent=None):
        super().__init__(parent)
        self.work = work
        self.state, self.text, self.share = IDLE, "", None      # share: 0..1, None while it is not known
        self._stop, self._run = threading.Event(), 0
        self._news.connect(self._take)

    def busy(self) -> bool:
        return self.state in (LOADING, WAITING)

    def start(self):
        if self.busy():
            return
        self._stop = threading.Event()
        self._run += 1
        self._take(self._run, LOADING, "", None)
        threading.Thread(target=self._go, args=(self._run, self._stop), name="load", daemon=True).start()

    def stop(self):
        """What came so far is kept for the next start."""
        self._stop.set()
        self._run += 1
        if self.busy():
            self.state, self.text, self.share = IDLE, "", None
            self.changed.emit()

    def _go(self, run, stop):
        seen = [None]

        def share(f):
            seen[0] = f
        tries = 0
        while True:
            try:
                self.work(lambda text: self._news.emit(run, LOADING, text, seen[0]), share, stop)
                return self._news.emit(run, READY, "", 1.0)
            except fetch.Trouble as e:
                if e.kind == "stopped":
                    return None
                if e.kind not in ("offline", "page"):
                    return self._news.emit(run, FAILED, str(e), seen[0])
                self._news.emit(run, WAITING, f"{e} {tr('It goes on by itself as soon as there is one.')}" if e.kind == "offline" else str(e), seen[0])
                if stop.wait(WAITS[min(tries, len(WAITS) - 1)]):
                    return None
                tries += 1
            except Exception as e:  # noqa: BLE001 — said in the window; the details are in the log
                core.log.exception("download failed")
                return self._news.emit(run, FAILED, str(e) or type(e).__name__, seen[0])

    def _take(self, run, state, text, share):
        if run != self._run:
            return                      # word from a download that was stopped
        self.state, self.text, self.share = state, text, share
        self.changed.emit()
        if state in (READY, FAILED):
            self.finished.emit(state == READY)
