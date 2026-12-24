"""browser_link.py: Brepper's end of the browser extension, with a real
WebSocket on 127.0.0.1 and a fake extension."""
import json
import os
import socket
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PyQt6.QtCore import QUrl  # noqa: E402
from PyQt6.QtWebSockets import QWebSocket  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

import browser_link  # noqa: E402


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def free_port() -> int:
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        return so.getsockname()[1]


def spin(app, until, most_s=3.0):
    end = time.monotonic() + most_s
    while not until() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    return until()


def extension(port, origin=f"chrome-extension://{browser_link.EXTENSION_ID}"):
    """A fake extension: answers "tree" with a page and "choose" with what it chose."""
    ws = QWebSocket(origin)

    def answer(text):
        req = json.loads(text)
        out = {"tree": '{"controls": []}'} if req["op"] == "tree" else {"how": f"chose {req.get('option')}"}
        ws.sendTextMessage(json.dumps({"id": req["id"], **out}))
    ws.textMessageReceived.connect(answer)
    ws.open(QUrl(f"ws://127.0.0.1:{port}/brepper-do"))
    return ws


def test_a_request_from_a_worker_thread_gets_the_extension_s_answer(app):
    link = browser_link.BrowserLink(port=free_port())
    assert link.listening and not link.connected()
    ws = extension(link.server.serverPort())
    assert spin(app, link.connected)
    got = {}
    worker = threading.Thread(target=lambda: got.update(link.request("choose", number=2, option="Umzug")))
    worker.start()
    spin(app, lambda: not worker.is_alive())
    assert got == {"id": 1, "how": "chose Umzug"}
    ws.close()
    link.close()


def test_a_web_page_may_not_connect(app):
    link = browser_link.BrowserLink(port=free_port())
    ws = extension(link.server.serverPort(), origin="https://example.com")
    spin(app, link.connected, most_s=1.0)
    assert not link.connected()
    ws.close()
    link.close()


def test_without_the_extension_a_request_is_empty_at_once(app):
    link = browser_link.BrowserLink(port=free_port())
    started = time.monotonic()
    assert link.request("tree") == {} and time.monotonic() - started < 0.1
    link.close()


def test_another_extension_may_not_connect(app):
    link = browser_link.BrowserLink(port=free_port())
    ws = extension(link.server.serverPort(), origin="chrome-extension://abcdefghijklmnopabcdefghijklmnop")
    spin(app, link.connected, most_s=1.0)
    assert not link.connected()
    ws.close()
    link.close()
