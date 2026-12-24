"""The marks on the screen, offscreen: where they sit at any scaling, where the
words go, when they end, that they go along with their window."""
import time

import pytest
from PyQt6.QtCore import QRect, QRectF, QSizeF, Qt
from PyQt6.QtWidgets import QApplication

import screen_marks as sm


@pytest.fixture(scope="module")
def app():
    a = QApplication.instance() or QApplication([])
    a.setQuitOnLastWindowClosed(False)
    return a


@pytest.fixture
def world(monkeypatch, app):
    """A made-up desktop: windows by handle, keys, clicks."""
    class World:
        windows = {1: (100, 100, 600, 400)}
        esc, click, covered = False, None, False
    w = World()
    monkeypatch.setattr(sm, "_window_rect", lambda h: w.windows.get(h, ()) if h else (0, 0, 0, 0))
    monkeypatch.setattr(sm, "_open_there", lambda h, r: not w.covered)

    class Keys:
        def look(self):
            esc, at, w.esc, w.click = w.esc, w.click, False, None
            return esc, at
    monkeypatch.setattr(sm, "_Input", Keys)
    monkeypatch.setattr(sm, "calm", lambda: True)
    monkeypatch.setattr(sm, "ASK_S", 0.03)
    sm.forget()
    yield w
    sm.board().clear()
    app.processEvents()
    sm.forget()


def until(app, test, s=2.0):
    end = time.monotonic() + s
    while time.monotonic() < end:
        app.processEvents()
        if test():
            return True
        time.sleep(0.005)
    return False


class Screen:
    """A screen as Qt describes it: its corner in pixels, its size and everything on it in its own units."""

    def __init__(self, x, y, w, h, ratio):
        self.g, self.r = QRect(x, y, round(w / ratio), round(h / ratio)), ratio

    def geometry(self):
        return self.g

    availableGeometry = geometry

    def devicePixelRatio(self):
        return self.r


@pytest.mark.parametrize("ratio", [1.0, 1.25, 1.5, 2.0])
def test_pixels_become_units_of_the_screen(ratio):
    s = Screen(2560, 0, 3840, 2160, ratio)
    r = sm.logical((2560 + 300, 150, 60, 30), s)
    assert r == QRectF(2560 + 300 / ratio, 150 / ratio, 60 / ratio, 30 / ratio)


def test_the_screen_a_control_is_on(monkeypatch):
    left, right = Screen(0, 0, 2560, 1440, 1.0), Screen(2560, 0, 3840, 2160, 1.5)
    monkeypatch.setattr(sm.QGuiApplication, "screens", staticmethod(lambda: [left, right]))
    assert sm.screen_of((100, 100, 50, 20)) is left
    assert sm.screen_of((2540, 100, 100, 20)) is right          # most of it is there
    assert sm.screen_of((6000, 1900, 50, 20)) is right          # beyond what its units would say
    assert sm.screen_of((-900, 100, 50, 20)) is None


AREA = QRectF(0, 0, 1000, 700)


@pytest.mark.parametrize("ring", [QRectF(2, 2, 40, 30), QRectF(950, 2, 40, 30), QRectF(2, 660, 40, 30), QRectF(950, 660, 40, 30), QRectF(400, 300, 60, 30), QRectF(10, 300, 960, 30)])
def test_the_words_are_on_the_screen_and_off_the_ring(ring):
    r, side = sm.place_label(ring, QSizeF(220, 60), AREA)
    assert AREA.contains(r) and not r.intersects(ring) and side in ("below", "above", "left", "right")


def test_the_words_leave_free_what_can_be_read():
    ring = QRectF(400, 300, 60, 30)
    below = QRectF(300, 335, 300, 80)
    assert sm.place_label(ring, QSizeF(200, 50), AREA)[1] == "below"
    assert sm.place_label(ring, QSizeF(200, 50), AREA, [below])[1] == "above"
    assert sm.place_label(QRectF(100, 300, 300, 24), QSizeF(200, 50), AREA)[1] == "right"           # an entry of a list


def test_a_control_as_large_as_the_screen_has_the_words_inside():
    r, side = sm.place_label(QRectF(0, 0, 1000, 700), QSizeF(200, 50), AREA)
    assert side == "inside" and AREA.contains(r)


def test_it_takes_no_clicks_and_no_focus(app):
    w = sm.MarkWindow(sm.Mark((10, 10, 50, 20), "Hier."))
    f = w.windowFlags()
    for flag in (Qt.WindowType.WindowTransparentForInput, Qt.WindowType.WindowDoesNotAcceptFocus, Qt.WindowType.WindowStaysOnTopHint):
        assert f & flag
    assert w.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    w.deleteLater()


@pytest.mark.parametrize("kind", ["ring", "circle", "arrow", "underline", "note"])
def test_every_kind_is_drawn(app, kind):
    w = sm.MarkWindow(sm.Mark((200, 200, 80, 24), "Klick hier auf „Neu“.", 2, kind, hint="Schritt 2"))
    assert w.put((200, 200, 80, 24))
    w.shown = 1.0
    p = w.grab()
    assert not p.isNull() and w.geometry().contains(w.words.toRect())
    w.deleteLater()


def test_it_ends_with_esc_a_click_there_and_time(world, app):
    b = sm.board()
    m = sm.Mark((150, 150, 80, 24), "Hier.", hwnd=1)
    s = b.show([m], 0)
    assert until(app, lambda: b.windows and b.windows[0].isVisible())
    world.click = 500, 500                                      # somewhere else: it stays
    assert not until(app, lambda: s.over.is_set(), 0.15)
    world.click = 180, 160
    assert until(app, lambda: s.over.is_set()) and s.why == "click" and s.clicked == 0
    assert until(app, lambda: not b.windows) and not b.showing
    s = b.show([m], 0)
    world.esc = True
    assert until(app, lambda: s.over.is_set()) and s.why == "esc"
    s = b.show([sm.Mark((150, 150, 80, 24), "", hwnd=1)], 0.1)
    assert until(app, lambda: s.over.is_set()) and s.why == "time"


def test_new_marks_take_the_place_of_the_old_ones(world, app):
    b = sm.board()
    one = b.show([sm.Mark((150, 150, 80, 24), "Eins.", hwnd=1)], 0)
    two = b.show([sm.Mark((250, 150, 80, 24), "Zwei.", hwnd=1)], 0)
    assert one.why == "cleared" and b.now is two
    assert until(app, lambda: len(b.windows) == 1)


def test_it_goes_along_with_its_window(world, app):
    b = sm.board()
    s = b.show([sm.Mark((150, 150, 80, 24), "Hier.", hwnd=1)], 0)
    assert until(app, lambda: b.windows)
    before = b.windows[0].ring.topLeft()
    world.windows[1] = (140, 130, 600, 400)
    assert until(app, lambda: s.rects[0][:2] == (190, 180) and b.windows[0].ring.topLeft() != before)
    del world.windows[1]
    assert until(app, lambda: s.over.is_set()) and s.why == "gone"


def test_it_goes_along_when_the_program_scrolls(world, app):
    b, at = sm.board(), [(150, 150, 80, 24)]
    s = b.show([sm.Mark(at[0], "Hier.", hwnd=1, follow=lambda: at[0])], 0)
    at[0] = (150, 110, 80, 24)
    assert until(app, lambda: s.rects[0] == at[0])
    at[0] = None
    assert until(app, lambda: not s.seen[0] or s.over.is_set())
    assert until(app, lambda: s.why == "gone")


def test_it_hides_while_another_window_lies_over_it(world, app):
    b = sm.board()
    b.show([sm.Mark((150, 150, 80, 24), "Hier.", hwnd=1)], 0)
    assert until(app, lambda: b.windows and b.windows[0].isVisible())
    world.covered = True
    assert until(app, lambda: not b.windows[0].isVisible())
    world.covered = False
    assert until(app, lambda: b.windows[0].isVisible())


def test_several_marks_have_one_list(world, app):
    b = sm.board()
    b.show([sm.Mark((150 + 60 * i, 150, 40, 24), f"Knopf {i}", i + 1, hwnd=1) for i in range(4)], 0, legend=True)
    assert until(app, lambda: b.legend is not None and b.legend.isVisible())
    assert len(b.windows) == 4 and all(w.label is None for w in b.windows) and len(b.legend.rows) == 4
    assert not b.legend.box.intersects(b.windows[0].ring)
