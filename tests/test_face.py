"""Brepper's face: every state can be drawn, it says in words what it shows, and it costs nothing while it is calm."""
import gc
import time

import pytest
from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QImage, QPainter
from PyQt6.QtWidgets import QApplication

import face
from test_gui import window  # noqa: F401 — the fixture


@pytest.fixture(scope="module")
def app():
    yield QApplication.instance() or QApplication([])


def drawn(size=48, **kw):
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(0)
    p = QPainter(img)
    face.paint(p, QRectF(0, 0, size, size), face.POSES[kw.pop("state", "calm")], **kw)
    p.end()
    return img


def spin(app, until, seconds=3.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        app.processEvents()
        time.sleep(.005)
    return until()


def test_every_state_looks_different(app):
    looks = {s: bytes(drawn(state=s, grey=s == "asleep").constBits().asarray(48 * 48 * 4)) for s in face.POSES}
    assert len(set(looks.values())) == len(face.POSES)
    assert set(face.names()) == set(face.POSES)


def test_the_mouth_opens_with_the_voice(app):
    def lit(level):         # the green in the lower half of the visor
        img = drawn(96, state="speaking", level=level)
        return sum(img.pixelColor(x, y).green() > 180 for x in range(32, 64) for y in range(56, 72))
    assert lit(0) < lit(.5) < lit(1)


def test_it_says_in_words_what_it_does_and_that_the_sound_is_off(app):
    f = face.Face(40)
    f.show_state("speaking")
    assert "speaking" in f.accessibleName()
    f.show_muted(True)
    assert "sound" in f.accessibleName() and f.toolTip() == f.accessibleName()
    f.show_muted(False)
    assert "sound" not in f.accessibleName()


def test_nothing_runs_while_it_is_calm(app):
    f = face.Face(40)
    f._still = True
    f.show()
    f.show_state("thinking")
    assert f._timer.isActive()
    f.show_state("happy", for_ms=60)
    assert spin(app, lambda: f.state == "calm" and not f._timer.isActive())
    f.show_state("speaking")
    f.close()
    assert spin(app, lambda: not f._timer.isActive())           # nobody sees it


def test_no_tidying_up_while_it_draws(app, monkeypatch):
    f, seen = face.Face(40), []
    monkeypatch.setattr(face, "paint", lambda *a, **k: seen.append(gc.isenabled()))
    gc.enable()
    f.grab()
    assert seen == [False] and gc.isenabled()
    gc.disable()                    # as conftest has it


def test_the_main_window_wears_it(app, window):
    for state, looks in (("recording", "listening"), ("transcribing", "thinking"), ("error", "sorry"), ("paused", "asleep"), ("ready", "calm")):
        window.set_status(state, "x")
        assert window.face.state == looks
