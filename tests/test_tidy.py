"""A window that is garbage is taken apart in the thread of the windows, never in another one (tidy.py)."""
import gc
import threading
import weakref

import pytest
from PyQt6.QtWidgets import QApplication, QWidget

import tidy


@pytest.fixture
def tidies():
    app = QApplication.instance() or QApplication([])
    was = gc.isenabled()
    gc.collect()
    t = tidy.Tidy()
    yield t
    t.stop()
    (gc.enable if was else gc.disable)()
    app.processEvents()


def _window_that_points_at_itself(where):
    w = QWidget()
    w.me = w                    # as a window does whose button calls a function that knows the window
    weakref.finalize(w, lambda: where.append(threading.current_thread() is threading.main_thread()))


def _busy():
    keep = []
    for _ in range(60_000):     # more than enough for Python to go looking on its own
        a = []
        a.append(a)
        keep.append([a])


def test_another_thread_takes_no_window_apart(tidies):
    where = []
    _window_that_points_at_itself(where)
    t = threading.Thread(target=_busy)
    t.start()
    t.join()
    assert where == []
    while tidies.now() != -1:
        pass
    gc.collect()
    assert where == [True]


def test_all_of_it_only_now_and_then(tidies, monkeypatch):
    monkeypatch.setattr(tidy.gc, "get_count", lambda: (10_000, 50, 50))
    went = []
    monkeypatch.setattr(tidy.gc, "collect", went.append)
    now = tidies._full
    monkeypatch.setattr(tidy.time, "monotonic", lambda: now + 10)
    tidies.now()
    monkeypatch.setattr(tidy.time, "monotonic", lambda: now + tidy.FULL_S + 1)
    tidies.now()
    tidies.now()
    assert went == [1, 2, 1]


def test_little_garbage_is_left_alone(tidies, monkeypatch):
    monkeypatch.setattr(tidy.gc, "get_count", lambda: (3, 1, 1))
    assert tidies.now() == -1
