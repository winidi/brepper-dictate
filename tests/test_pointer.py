"""Brepper's drawn pointer: where it stands, how it gets there, that it goes with its window, and that it never touches the mouse."""
import json
import os
import pathlib
import subprocess
import sys
import threading
import time
from types import SimpleNamespace as NS

import pytest
from PyQt6.QtCore import QPointF, QRectF
from PyQt6.QtGui import QCursor

import pc_agent
import pc_place
import pc_show
import pointer
import screen_marks as sm
from test_screen_marks import app, until, world  # noqa: F401 — fixtures

SCREEN = QRectF(0, 0, 1920, 1080)


@pytest.mark.parametrize("ring", [(300, 300, 120, 34), (0, 0, 60, 30), (1860, 0, 60, 30), (0, 1050, 60, 30), (1860, 1050, 60, 30), (900, 1040, 200, 40), (5, 500, 20, 20)])
@pytest.mark.parametrize("big", [1.0, 1.8])
def test_it_is_all_on_the_screen_and_not_over_the_thing(ring, big):
    r = QRectF(*ring)
    s = pointer.seat(r, SCREEN, big=big)
    b, c = s.body, s.body.intersected(r.adjusted(4, 4, -4, -4))
    assert SCREEN.adjusted(-12, -12, 12, 12).contains(b)
    assert max(0, c.width()) * max(0, c.height()) < 0.2 * r.width() * r.height()
    assert r.adjusted(-1, -1, 1, 1).contains(QPointF(*s.tip))


def test_it_keeps_off_the_words_beside_it():
    ring = QRectF(300, 300, 120, 34)
    below = QRectF(280, 336, 300, 60)
    assert pointer.seat(ring, SCREEN).body.intersects(below) and not pointer.seat(ring, SCREEN, [below]).body.intersects(below)


def test_on_a_screen_to_the_left_and_above():
    screen = QRectF(-1280, -400, 1280, 720)
    s = pointer.seat(QRectF(-40, -390, 30, 20), screen)
    assert screen.adjusted(-12, -12, 12, 12).contains(s.body)


def test_it_is_calm_in_a_lesson_and_quick_before_a_press():
    assert pointer.glide_ms(0) >= 500 and pointer.glide_ms(5000) <= 1000
    assert pointer.glide_ms(5000, quick=True) <= 180 < pointer.glide_ms(0)


def test_a_tap_begins_and_ends_at_rest():
    assert pointer.tap(0.0)[0] == pytest.approx(0, abs=0.01) and pointer.tap(1.0) == (0.0, None)
    steps = [pointer.tap(i / 200)[0] for i in range(201)]
    assert max(abs(a - b) for a, b in zip(steps, steps[1:])) < 0.08         # no jump: nothing flickers


def test_a_lesson_brings_it_along_and_it_goes_with_the_mark(app, world):  # noqa: F811
    b = sm.board()
    s = b.show([sm.Mark((200, 200, 80, 30), "Klick hier.", hwnd=1, pointer=True)], 0)
    assert until(app, lambda: b.pointer is not None and s.there.is_set(), 3)
    assert b.pointer.isVisible()
    world.windows.pop(1)                        # the program is closed
    assert until(app, lambda: s.over.is_set() and b.pointer is None, 3) and s.why == "gone"


def test_it_hides_while_something_lies_over_the_place(app, world):  # noqa: F811
    b = sm.board()
    b.show([sm.Mark((200, 200, 80, 30), "Klick hier.", hwnd=1, pointer=True)], 0)
    assert until(app, lambda: b.pointer is not None and b.pointer.isVisible(), 3)
    world.covered = True
    assert until(app, lambda: not b.pointer.isVisible(), 3)
    world.covered = False
    assert until(app, lambda: b.pointer.isVisible(), 3)


def test_alone_before_a_press_it_is_there_quickly(app, world):  # noqa: F811
    b, got = sm.board(), []

    def work():
        t = time.monotonic()
        s = b.point((200, 200, 80, 30), 1, 0.4)
        got.append((s.there.wait(2), time.monotonic() - t, s))
    threading.Thread(target=work, daemon=True).start()
    assert until(app, lambda: got, 3) and got[0][0] and got[0][1] < 0.6
    assert until(app, lambda: got[0][2].over.is_set() and b.pointer is None, 3)          # and it goes by itself


def test_the_mouse_is_never_touched(app, world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(QCursor, "setPos", lambda *a: pytest.fail("it moved the mouse"))
    before = QCursor.pos()
    s = sm.board().show([sm.Mark((200, 200, 80, 30), "Hier.", hwnd=1, pointer=True)], 0)
    until(app, s.there.is_set, 3)
    assert QCursor.pos() == before


TWO = """
import sys, time
from PyQt6.QtCore import QPointF, QRectF
from PyQt6.QtWidgets import QApplication
a = QApplication([])
import screen_marks as sm
class Keys:
    def look(self): return False, None
sm._Input, sm.calm = Keys, lambda: False
b = sm.board()
def there(rect, last):
    b._tip = (QPointF(*last), time.monotonic())
    s = b.show([sm.Mark(rect, "Klick hier.", pointer=True)], 0)
    at = []
    end = time.monotonic() + 3
    while time.monotonic() < end and not s.there.is_set():
        a.processEvents(); time.sleep(0.004)
        if b.pointer is not None: at.append(b.pointer.at.x())
    return b.pointer.seat.tip, at, a.screenAt(b.pointer.geometry().center())
# 1920 x 1080 as it is, and beside it one of 3840 x 2160 real pixels at 200 %: the box lies at 1000,500 of that one in Qt's units, 100 x 30.
tip, at, screen = there((1920 + 2000, 1000, 200, 60), (300, 300))
assert QRectF(1920 + 990, 490, 120, 50).contains(QPointF(*tip)), tip
assert screen is a.screens()[1] and min(at) >= 1920, min(at)       # it does not come over from the other screen
tip, at, screen = there((400, 400, 100, 30), (3000, 500))
assert QRectF(390, 390, 120, 50).contains(QPointF(*tip)) and screen is a.screens()[0] and max(at) < 1920, (tip, max(at))
print("fine", flush=True)
import os; os._exit(0)
"""


def test_two_screens_of_different_scaling(tmp_path):
    one = {"y": 0, "width": 1920, "height": 1080, "logicalDpi": 96, "logicalBaseDpi": 96}
    (tmp_path / "two.json").write_text(json.dumps({"screens": [{"name": "one", "x": 0, "dpr": 1, **one}, {"name": "two", "x": 1920, "dpr": 2, **one}]}))
    (tmp_path / "two.py").write_text(TWO, encoding="utf-8")
    root = pathlib.Path(pointer.__file__).parent
    r = subprocess.run([sys.executable, str(tmp_path / "two.py")], cwd=tmp_path, capture_output=True, text=True, timeout=60,
                       env={**os.environ, "QT_QPA_PLATFORM": "offscreen:configfile=two.json", "PYTHONPATH": str(root)})
    assert r.stdout.strip() == "fine", r.stderr[-800:]


# ---------------------------------------------------------------- the option for ordinary tasks (do_pointer)

def client(cfg, front=5, place=None):
    c = pc_agent.PcClient.__new__(pc_agent.PcClient)
    c.cfg, c.desk = cfg, NS(in_front=lambda w: w.hwnd == front)
    if place is not None:
        p = pc_place.Place.__new__(pc_place.Place)
        p.__dict__.update(desk=c.desk, behind=place == "behind", away=lambda: place == "away")
        c.desk = p
    return c


VIEW, ITEM = NS(window=NS(hwnd=5), kind="window"), NS(ref=NS(rect=(1, 2, 3, 4)))


@pytest.fixture
def pointed(monkeypatch):
    seen = []
    monkeypatch.setattr(pc_show, "rect_of", lambda item, view: (1, 2, 3, 4))
    monkeypatch.setattr(sm, "board", lambda: NS(point=lambda rect, hwnd: seen.append((rect, hwnd)) or NS(there=NS(wait=lambda s: seen.append(s)))))
    return seen


def test_it_is_off_until_asked_for(pointed):
    import core
    assert core.DEFAULT_CONFIG["do_pointer"] is False
    client({})._point_at(ITEM, VIEW)
    assert pointed == []


def test_it_points_before_a_press_and_waits_a_moment_only(pointed):
    client({"do_pointer": True})._point_at(ITEM, VIEW)
    assert pointed == [((1, 2, 3, 4), 5), pc_agent.POINT_S] and pc_agent.POINT_S <= 0.2


@pytest.mark.parametrize("c", [client({"do_pointer": True}, front=9), client({"do_pointer": True}, place="behind"), client({"do_pointer": True}, place="away")])
def test_what_works_behind_shows_nothing(pointed, c):
    c._point_at(ITEM, VIEW)
    assert pointed == []


def test_with_the_person_at_the_same_window_it_shows(pointed):
    client({"do_pointer": True}, place="here")._point_at(ITEM, VIEW)
    assert len(pointed) == 2


def test_a_pointer_that_fails_does_not_stop_the_step(monkeypatch):
    monkeypatch.setattr(pc_show, "rect_of", lambda *a: 1 / 0)
    client({"do_pointer": True})._point_at(ITEM, VIEW)
