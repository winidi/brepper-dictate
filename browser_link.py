"""The link to the Brepper browser extension (browser-extension/): it gives
"Do it" the controls of the page in front, with where each is on the screen
(page_tree.js), so a step clicks exactly what it means. Brepper listens on
127.0.0.1 only and takes only its own extension (by its Origin) as the
other end; without the extension, "Do it" goes by the picture alone.

Lives in the Qt main thread; request() is for the worker threads."""
from __future__ import annotations

import itertools
import json
import threading

from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtNetwork import QHostAddress
from PyQt6.QtWebSockets import QWebSocketServer

PORT = 8767
# Brepper's extension only: its ID is fixed by the key in browser-extension/manifest.json
EXTENSION_ID = "jnminmkbdigdimjghihcccpjokdkmpjc"
ORIGINS = (f"chrome-extension://{EXTENSION_ID}",)


class BrowserLink(QObject):
    _out = pyqtSignal(str)

    def __init__(self, port: int = PORT, parent=None):
        super().__init__(parent)
        self.server = QWebSocketServer("brepper-do", QWebSocketServer.SslMode.NonSecureMode, self)
        self.listening = self.server.listen(QHostAddress(QHostAddress.SpecialAddress.LocalHost), port)
        self.server.newConnection.connect(self._take)
        self.client = None
        self.version = ""
        self._ids = itertools.count(1)
        self._waiting: dict = {}        # request id -> [threading.Event, answer]
        self._lock = threading.Lock()
        self._out.connect(self._send, Qt.ConnectionType.QueuedConnection)

    def connected(self) -> bool:
        return self.client is not None

    def _take(self):
        sock = self.server.nextPendingConnection()
        if sock is None:
            return
        if sock.origin() not in ORIGINS:                 # a web page or another extension may not talk to Brepper
            sock.close()
            sock.deleteLater()
            return
        if self.client is not None:                      # the newest browser wins
            self.client.close()
        self.client = sock
        sock.textMessageReceived.connect(self._got)
        sock.disconnected.connect(lambda s=sock: self._gone(s))

    def _gone(self, sock):
        if self.client is sock:
            self.client = None
            with self._lock:
                for wait in self._waiting.values():
                    wait[1] = {"error": "the browser went away"}
                    wait[0].set()
        sock.deleteLater()

    def _got(self, text: str):
        try:
            msg = json.loads(text)
        except ValueError:
            return
        if not isinstance(msg, dict):
            return
        if "hello" in msg:
            self.version = str(msg.get("version") or "")
            return
        with self._lock:
            wait = self._waiting.get(msg.get("id"))
        if wait is not None:
            wait[1] = msg
            wait[0].set()

    def _send(self, text: str):
        if self.client is not None:
            self.client.sendTextMessage(text)

    def request(self, op: str, timeout: float = 4.0, **args) -> dict:
        """One request to the extension and its answer (worker thread); {}
        without an extension or answer."""
        if self.client is None:
            return {}
        number = next(self._ids)
        wait = [threading.Event(), {}]
        with self._lock:
            self._waiting[number] = wait
        try:
            self._out.emit(json.dumps({"id": number, "op": op, **args}))
            wait[0].wait(timeout)
            return wait[1] or {}
        finally:
            with self._lock:
                self._waiting.pop(number, None)

    def close(self):
        if self.client is not None:
            self.client.close()
        self.server.close()
