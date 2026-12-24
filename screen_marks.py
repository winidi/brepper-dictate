"""Marks on the screen, over any program: a ring around the button that is
meant with a short sentence beside it, numbers for several of them, a circle or
an arrow drawn by hand. How Brepper answers "Where is …?" and "Show me how …"
(pc_show.py) without touching anything.

    board().show(marks, seconds=…) -> Showing      from any thread
        Showing.wait(…) -> why it ended: "click" (there), "esc", "time", "gone"
                           (the control is no longer there), "cleared"
    Mark(rect, text, number, kind, hwnd, follow)   rect in the screen's pixels

The marks are windows of their own, one as large as each mark, above all
others. They take no clicks, no focus and no keys: the click goes through to
the program, which is the point. A thread of its own looks where the marked
thing is: it goes along when its window is moved (compared sixty times a
second, which costs nothing), asks the program now and then where the control is
after scrolling (follow), and hides the mark while another window lies over the
place.

Everything is counted in the screen's real pixels, as UI Automation does, and
turned into Qt's units at the last moment, by the screen the mark is on: at
125 % or with two screens of different scaling the ring sits on the button.

A mark can bring Brepper's own drawn pointer along (Mark.pointer, pointer.py): it
glides there from where it was last, or from where the person's mouse is, the
ring closes as it arrives, and it stays, tapping gently.

The look is Brepper's (theme.py): the signal green on ink. A light page and a
dark one both have to show it, so the ring has a dark edge on either side and
the words stand on a plate of their own. It comes in within a quarter of a
second and then stands still. Where Windows is told to show no animations, it
is simply there.
"""
import ctypes
import math
import os
import sys
import threading
import time
from dataclasses import dataclass, field, replace

from PyQt6.QtCore import QEasingCurve, QObject, QPointF, QRectF, QSizeF, Qt, QThread, QTimer, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QGuiApplication, QPainter, QPainterPath, QPen, QPolygonF
from PyQt6.QtWidgets import QApplication, QWidget

import core
import pointer
import theme

WINDOWS = sys.platform == "win32"
COME_MS, GO_MS, DRAW_MS = 240, 160, 480
BREATHS, BREATH_MS = 2, 1100        # the ring glows up twice, then it is still
PAD = 5                             # between the control and its ring
ROOM = 22                           # around the ring, for its glow and the way it comes in
GAP = 12                            # between ring and label
WIDEST = 320                        # of a label
TICK_S, ASK_S, SOON_S, TOP_S = 0.016, 0.1, 0.03, 0.7        # a look; asking the program; while it scrolls; back above everything
READ_S = 0.055                      # per letter, on top of the seconds a mark stays


@dataclass
class Mark:
    rect: tuple                     # x, y, w, h in pixels of the screen
    text: str = ""                  # one short sentence beside it
    number: int = 0                 # 0: none
    kind: str = "ring"              # "ring", "circle" (drawn by hand), "arrow", "underline", "note" (only the words), "none" (the pointer alone)
    hwnd: int = 0                   # the window it belongs to: goes along with it
    follow: object = None           # () -> its rectangle now, None when it is gone; asked off the window's thread
    hint: str = ""                  # small, under the sentence
    pointer: bool = False           # Brepper's pointer glides there and stays
    big: float = 1.0                # "I cannot find it": the same once more, larger


@dataclass
class Showing:
    """One set of marks on the screen."""
    marks: list
    seconds: float = 12.0
    legend: bool = False            # the sentences in one list beside the marks, not each at its own
    avoid: list = field(default_factory=list)   # rectangles of the screen better not covered by words
    why: str = ""
    clicked: int = -1               # which mark was clicked
    missed: list = field(default_factory=list)  # where the person clicked instead: (x, y, when)
    quick: bool = False             # before a press of Brepper's own: nobody waits for the pointer
    over: threading.Event = field(default_factory=threading.Event)
    rects: list = field(default_factory=list)   # where they are now
    seen: list = field(default_factory=list)    # is the place in view, not covered by another window?
    base: list = field(default_factory=list)
    until: float = 0.0
    there: threading.Event = field(default_factory=threading.Event)     # the pointer has arrived
    on_over: object = None          # called with this when it ends, on the thread that noticed

    def wait(self, timeout=None) -> str:
        """Why it ended, "" while it still shows."""
        self.over.wait(timeout)
        return self.why

    def end(self, why):
        if not self.over.is_set():
            self.why = why
            self.over.set()
            if self.on_over is not None:
                try:
                    self.on_over(self)
                except Exception:  # noqa: BLE001 — the marks go all the same
                    core.log.exception("marks: after they ended")


# ---------------------------------------------------------------- the system: where windows are, keys, animations

if WINDOWS:
    from ctypes import wintypes
    _user32 = ctypes.WinDLL("user32")
    _H = ctypes.c_void_p
    for _name, _res, _args in (
            ("GetWindowRect", ctypes.c_bool, [_H, ctypes.POINTER(wintypes.RECT)]), ("IsWindow", ctypes.c_bool, [_H]), ("IsWindowVisible", ctypes.c_bool, [_H]),
            ("IsIconic", ctypes.c_bool, [_H]), ("WindowFromPoint", _H, [wintypes.POINT]), ("GetAncestor", _H, [_H, ctypes.c_uint]), ("GetWindow", _H, [_H, ctypes.c_uint]),
            ("GetAsyncKeyState", ctypes.c_short, [ctypes.c_int]), ("GetCursorPos", ctypes.c_bool, [ctypes.POINTER(wintypes.POINT)]),
            ("GetWindowThreadProcessId", ctypes.c_uint, [_H, ctypes.POINTER(ctypes.c_uint)]), ("GetSystemMetrics", ctypes.c_int, [ctypes.c_int]),
            ("SystemParametersInfoW", ctypes.c_bool, [ctypes.c_uint, ctypes.c_uint, _H, ctypes.c_uint]),
            ("SetWindowPos", ctypes.c_bool, [_H, _H] + [ctypes.c_int] * 4 + [ctypes.c_uint])):
        _f = getattr(_user32, _name)
        _f.restype, _f.argtypes = _res, _args


def calm() -> bool:
    """Has the person told the system to show no animations?"""
    if not WINDOWS:
        return False
    on = ctypes.c_int(1)
    _user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)        # SPI_GETCLIENTAREAANIMATION
    return not on.value


def _window_rect(hwnd):
    """Its place on the screen; None while it cannot be seen, () when it is gone."""
    if not WINDOWS or not hwnd:
        return 0, 0, 0, 0
    if not _user32.IsWindow(hwnd):
        return ()
    if not _user32.IsWindowVisible(hwnd) or _user32.IsIconic(hwnd):
        return None
    r = wintypes.RECT()
    _user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def _mouse_at() -> "QPointF | None":
    """Where the person's mouse pointer is, in Qt's units. It is looked at, never moved."""
    from PyQt6.QtGui import QCursor
    return QPointF(QCursor.pos())


def _process(hwnd):
    pid = ctypes.c_uint()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def _open_there(hwnd, rect) -> bool:
    """Is the place free of other windows? A menu or a dialog of the same program counts as its own."""
    if not WINDOWS or not hwnd:
        return True
    x, y, w, h = rect
    root, pid = _user32.GetAncestor(hwnd, 2), _process(hwnd)
    for px, py in ((x + w // 2, y + h // 2), (x + min(6, w // 2), y + h // 2), (x + max(w - 6, w // 2), y + h // 2)):
        top = _user32.WindowFromPoint(wintypes.POINT(int(px), int(py)))
        if not top or _user32.GetAncestor(top, 2) == root or _process(top) in (pid, os.getpid()):
            return True
    return False


class _Input:
    """Esc and the mouse button, looked at in passing: no hook, nothing is held back."""

    def __init__(self):
        self.esc, self.down = self._keys()      # what was pressed before does not count
        self.esc, self.down = False, True

    @staticmethod
    def _keys():
        if not WINDOWS:
            return False, False
        left = 0x02 if _user32.GetSystemMetrics(23) else 0x01        # the buttons may be swapped
        return bool(_user32.GetAsyncKeyState(0x1B) & 0x8001), _user32.GetAsyncKeyState(left)

    def look(self):
        """(was Esc pressed, where was clicked or None) since the last look."""
        if not WINDOWS:
            return False, None
        esc, button = self._keys()
        down = bool(button & 0x8000)
        at = None
        if (down or button & 1) and not self.down:
            p = wintypes.POINT()
            _user32.GetCursorPos(ctypes.byref(p))
            at = p.x, p.y
        self.down = down
        return esc, at


def _within(at, rect, by=4) -> bool:
    x, y, w, h = rect
    return x - by <= at[0] < x + w + by and y - by <= at[1] < y + h + by


# ---------------------------------------------------------------- pixels of the screen and Qt's units

def screen_of(rect):
    """The screen most of a rectangle (in pixels) is on, None without one."""
    best = None
    for s in QGuiApplication.screens():
        g, ratio = s.geometry(), s.devicePixelRatio() or 1.0
        w = min(rect[0] + rect[2], g.x() + g.width() * ratio) - max(rect[0], g.x())
        h = min(rect[1] + rect[3], g.y() + g.height() * ratio) - max(rect[1], g.y())
        if w > 0 and h > 0 and (best is None or w * h > best[0]):
            best = w * h, s
    return best[1] if best else None


def logical(rect, screen) -> QRectF:
    """A rectangle in pixels in Qt's units: each screen is scaled from its own
    upper left corner, which itself stays in pixels."""
    g, ratio = screen.geometry(), screen.devicePixelRatio() or 1.0
    return QRectF(g.x() + (rect[0] - g.x()) / ratio, g.y() + (rect[1] - g.y()) / ratio, rect[2] / ratio, rect[3] / ratio)


# ---------------------------------------------------------------- where the words go

def place_label(ring: QRectF, size: QSizeF, area: QRectF, avoid=(), rings=(), body=None) -> tuple:
    """(the label's rectangle, the side of the ring it is on). It has to be on
    the screen and off the marked things; of the places left the one that
    covers the least of what can be read there, below or beside first. body:
    where the pointer stands; the words move on until they are clear of it."""
    w, h = size.width(), size.height()
    cx, cy = ring.center().x(), ring.center().y()
    row = ring.width() > 2.6 * ring.height() and ring.width() > 150         # an entry of a list or menu: what is under it is wanted too
    left = min(max(cx - w / 2, area.left() + 6), area.right() - w - 6)
    top = min(max(cy - h / 2, area.top() + 6), area.bottom() - h - 6)
    places = {
        "below": QRectF(left, ring.bottom() + GAP, w, h), "above": QRectF(left, ring.top() - GAP - h, w, h),
        "right": QRectF(ring.right() + GAP, top, w, h), "left": QRectF(ring.left() - GAP - w, top, w, h)}
    if body is not None:
        for side, r in places.items():
            if _common(r, body) > 0:
                {"below": lambda: r.moveTop(body.bottom()), "above": lambda: r.moveBottom(body.top()), "right": lambda: r.moveLeft(body.right()), "left": lambda: r.moveRight(body.left())}[side]()
    order = ("right", "left", "below", "above") if row else ("below", "above", "right", "left")
    best = None
    for n, side in enumerate(order):
        r = places[side]
        out = max(0, area.left() - r.left()) + max(0, r.right() - area.right()) + max(0, area.top() - r.top()) + max(0, r.bottom() - area.bottom())
        hidden = sum(_common(r, o) / max(1.0, min(r.width() * r.height(), o.width() * o.height())) for o in avoid)
        cost = 1000 * out + 400 * sum(_common(r, o) > 0 for o in rings) + 1.0 * hidden + 0.7 * n
        if best is None or cost < best[0]:
            best = cost, r, side
    if best[0] >= 1000:                                                     # a control as large as the screen: inside it
        r = QRectF(cx - w / 2, min(ring.bottom(), area.bottom()) - h - 24, w, h)
        r.moveLeft(min(max(r.left(), area.left() + 6), area.right() - w - 6))
        return r, "inside"
    return best[1], best[2]


def _common(a: QRectF, b: QRectF) -> float:
    c = a.intersected(b)
    return max(0.0, c.width()) * max(0.0, c.height())


def _font(size, weight=QFont.Weight.Medium):
    f = QFont(QApplication.font().family())
    f.setPixelSize(size)
    f.setWeight(weight)
    return f


class Label:
    """The sentence, wrapped, with its number and the small line under it."""
    PADX, PADY, DOT = 14, 10, 22

    def __init__(self, text, number=0, hint="", big=1.0):
        big = big ** 0.7                        # the words grow a little less than the ring
        self.text, self.number, self.hint = " ".join(str(text).split()), number, " ".join(str(hint).split())
        self.big, self.small = _font(round(theme.TYPE["lead"] * big)), _font(round(theme.TYPE["caption"] * big), QFont.Weight.Normal)
        self.shift = self.DOT + 9 if number else 0
        fm, fs = QFontMetricsF(self.big), QFontMetricsF(self.small)
        flags = int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft)
        most = WIDEST * big - 2 * self.PADX - self.shift
        r = fm.boundingRect(QRectF(0, 0, most, 400), flags, self.text) if self.text else QRectF()
        if r.height() > fm.height() * 1.5:                                 # two lines of like length, not one word left over
            low, high = most * 0.45, most
            while high - low > 6:
                mid = (low + high) / 2
                t = fm.boundingRect(QRectF(0, 0, mid, 400), flags, self.text)
                low, high = (low, mid) if t.height() <= r.height() + 1 and t.width() <= mid else (mid, high)
            r = fm.boundingRect(QRectF(0, 0, high, 400), flags, self.text)
        self.words = QSizeF(math.ceil(r.width()) + 3, math.ceil(r.height()))
        k = fs.boundingRect(QRectF(0, 0, most, 200), flags, self.hint) if self.hint else QRectF()
        self.under = QSizeF(math.ceil(k.width()) + 1, math.ceil(k.height()))
        high = self.words.height() + (4 + self.under.height() if self.hint else 0)
        self.size = QSizeF(max(self.words.width(), self.under.width()) + self.shift + 2 * self.PADX, max(high, self.DOT if number else 0) + 2 * self.PADY)

    def paint(self, p: QPainter, r: QRectF, ring: QRectF, side: str):
        path = QPainterPath()
        path.addRoundedRect(r, 12, 12)
        if side in ("below", "above", "left", "right"):
            path = path.united(_tail(r, ring, side))
        p.setBrush(Qt.BrushStyle.NoBrush)
        for width, alpha in ((9, 14), (6, 22), (3, 36)):                   # a soft shadow, so it stands off a dark page too
            p.setPen(QPen(QColor(0, 0, 0, alpha), width))
            p.drawPath(path.translated(0, 1.5))
        p.setPen(QPen(QColor(theme.LINE_STRONG), 1))
        p.setBrush(QColor(theme.INK))
        p.drawPath(path)
        inner = r.adjusted(self.PADX, self.PADY, -self.PADX, -self.PADY)
        if self.number:
            badge(p, QPointF(inner.left() + self.DOT / 2, inner.top() + max(self.DOT / 2, QFontMetricsF(self.big).height() / 2)), self.number, self.DOT / 2)
        flags = int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft)
        p.setFont(self.big)
        p.setPen(QColor(theme.TEXT))
        y = inner.top() + (max(0.0, inner.height() - self.words.height()) / 2 if not self.hint else 0)
        p.drawText(QRectF(inner.left() + self.shift, y, self.words.width() + 1, self.words.height() + 1), flags, self.text)
        if self.hint:
            p.setFont(self.small)
            p.setPen(QColor(theme.TEXT_FAINT))
            p.drawText(QRectF(inner.left() + self.shift, y + self.words.height() + 4, self.under.width() + 1, self.under.height() + 1), flags, self.hint)


def _tail(r, ring, side) -> QPainterPath:
    """The point of the plate towards the ring."""
    path = QPainterPath()
    if side in ("below", "above"):
        x = min(max(ring.center().x(), r.left() + 18), r.right() - 18)
        y, d = (r.top(), -7) if side == "below" else (r.bottom(), 7)
        path.addPolygon(QPolygonF([QPointF(x - 8, y - d / 7), QPointF(x, y + d), QPointF(x + 8, y - d / 7)]))
    else:
        y = min(max(ring.center().y(), r.top() + 16), r.bottom() - 16)
        x, d = (r.left(), -7) if side == "right" else (r.right(), 7)
        path.addPolygon(QPolygonF([QPointF(x - d / 7, y - 8), QPointF(x + d, y), QPointF(x - d / 7, y + 8)]))
    path.closeSubpath()
    return path


def badge(p, centre, number, r=11.0):
    p.setPen(QPen(QColor(theme.INK), 1.5))
    p.setBrush(QColor(theme.SIGNAL))
    p.drawEllipse(centre, r, r)
    p.setPen(QColor(theme.INK))
    p.setFont(_font(round(r * 1.2), QFont.Weight.Bold))
    p.drawText(QRectF(centre.x() - r, centre.y() - r, 2 * r, 2 * r), Qt.AlignmentFlag.AlignCenter, str(number))


# ---------------------------------------------------------------- the windows

class _Over(QWidget):
    """A window over everything that takes neither clicks nor focus."""

    def __init__(self):
        flags = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.NoDropShadowWindowHint
                 | Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.WindowTransparentForInput)
        if core.IS_LINUX:
            flags |= Qt.WindowType.X11BypassWindowManagerHint
        super().__init__(None, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAccessibleName("")
        self.shown = 0.0                # how far it has come in, 0 to 1
        self.breath = 0.0
        self._come = QVariantAnimation(self, duration=COME_MS, startValue=0.0, endValue=1.0, easingCurve=QEasingCurve.Type.OutCubic)
        self._come.valueChanged.connect(self._on_come)
        self._breath = QVariantAnimation(self, duration=BREATH_MS, startValue=0.0, endValue=1.0, loopCount=BREATHS)
        self._breath.valueChanged.connect(self._on_breath)
        self.leaving = False

    def come(self, still, ms=COME_MS):
        self.leaving = False
        self.show()
        self.raise_()
        if still:
            self._on_come(1.0)
            return
        self._come.setDuration(ms)
        self._come.setDirection(QVariantAnimation.Direction.Forward)
        self._come.start()
        self._breath.start()

    def hold(self, ms):
        """It comes in a moment later."""
        self._come.stop()
        self._breath.stop()
        self._on_come(0.0)
        self._later = QTimer(self, singleShot=True)
        self._later.timeout.connect(lambda: None if self.leaving else (self._come.start(), self._breath.start()))
        self._later.start(ms)

    def go(self, still):
        self.leaving = True
        self._breath.stop()
        if still or not self.isVisible():
            self._gone()
            return
        self._come.stop()
        self._leave = QVariantAnimation(self, duration=GO_MS, startValue=self.shown, endValue=0.0)
        self._leave.valueChanged.connect(self._on_come)
        self._leave.finished.connect(self._gone)
        self._leave.start()

    def _gone(self):
        self.hide()
        self.deleteLater()

    def _on_come(self, v):
        self.shown = float(v)
        self.update()

    def _on_breath(self, v):
        self.breath = math.sin(math.pi * float(v)) if v < 1 else 0.0
        self.update()

    def on_top(self):
        if WINDOWS and self.isVisible():
            _user32.SetWindowPos(int(self.winId()), -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)        # no size, no move, no activation


class MarkWindow(_Over):
    """One mark with its words."""

    def __init__(self, mark: Mark, with_text=True):
        super().__init__()
        self.mark = mark
        self.label = Label(mark.text, mark.number, mark.hint, mark.big * (1.4 if mark.pointer else 1.0)) if with_text and (mark.text or mark.hint) else None          # a lesson is for older eyes, too
        self.side = ""
        self.ring, self.words = QRectF(), QRectF()      # in Qt's units, on the desktop
        self._placed = None
        self.seat = None                                # where the pointer stands beside it

    def put(self, rect, avoid=(), rings=(), keep_side=False):
        """Around a rectangle in pixels. keep_side: the window only moved, the words stay where they are beside it."""
        screen = screen_of(rect)
        if screen is None:
            return False
        ring = logical(rect, screen)
        near = [logical(o, screen) for o in rings]
        pad = PAD if not near else max(1.0, min([PAD, *(max(ring.left() - o.right(), o.left() - ring.right(), ring.top() - o.bottom(), o.top() - ring.bottom()) / 2 - 2 for o in near)]))
        ring = ring.adjusted(-pad, -pad, pad, pad)              # rings side by side do not run into each other
        g = QRectF(screen.geometry())
        ring = ring.intersected(g.adjusted(3, 3, -3, -3)) or ring
        if self.mark.kind == "circle":                  # an ellipse that has the whole of it inside
            dx, dy = min(ring.width() * 0.16, 22) + 4, min(ring.height() * 0.24, 22) + 4
            ring = ring.adjusted(-dx, -dy, dx, dy)
        if keep_side and self._placed == (screen, ring.size()) and not self.words.isNull():
            by = ring.topLeft() - self.ring.topLeft()
            if self.seat is not None:
                self.seat = replace(self.seat, tip=(self.seat.tip[0] + by.x(), self.seat.tip[1] + by.y()))
            words = self.words.translated(by)
            if QRectF(screen.availableGeometry()).contains(words):
                self.ring, self.words = ring, words
                self._fit()
                return True
        self.ring = ring
        area = QRectF(screen.availableGeometry())
        others = [logical(a, screen) for a in avoid]
        if self.mark.pointer and self.mark.kind != "note":
            self.seat = pointer.seat(ring, QRectF(screen.geometry()), others, self.mark.big)
        if self.label is not None:
            far = 50 if self.mark.kind == "arrow" else 0
            self.words, self.side = place_label(ring.adjusted(-far, -far, far, far), self.label.size, area, others,
                                                [r.adjusted(-PAD, -PAD, PAD, PAD) for r in near], self.seat.body.adjusted(-9, -9, 9, 9) if self.seat else None)
        else:
            self.words = QRectF()
        self._placed = screen, ring.size()
        self._fit()
        return True

    def _fit(self):
        box = self.ring.adjusted(-ROOM, -ROOM, ROOM, ROOM)
        if self.mark.kind == "arrow":
            box = box.united(QRectF(_arrow_from(self.ring, self.words, self.side), QSizeF(1, 1)).adjusted(-20, -20, 20, 20))
        if self.label is not None:
            box = box.united(self.words.adjusted(-8, -8, 8, 10))
        x, y = math.floor(box.left()), math.floor(box.top())
        self.setGeometry(x, y, math.ceil(box.right()) - x, math.ceil(box.bottom()) - y)
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(-QPointF(self.geometry().topLeft()))
        s = self.shown
        p.setOpacity(min(1.0, s * 1.4))
        {"circle": self._circle, "arrow": self._arrow, "underline": self._underline, "note": lambda *_: None, "none": lambda *_: None}.get(self.mark.kind, self._ring)(p, s)
        if self.mark.number and self.label is None:
            r = self.ring
            badge(p, QPointF(r.left() + 1, r.top() + 1), self.mark.number, 10)
        if self.label is not None:
            late = max(0.0, (s - 0.35) / 0.65)
            p.setOpacity(late)
            dy = (1 - late) * {"below": 7, "above": -7}.get(self.side, 0)
            dx = (1 - late) * {"right": 7, "left": -7}.get(self.side, 0)
            p.translate(dx, dy)
            self.label.paint(p, self.words, self.ring, self.side if self.mark.kind not in ("arrow", "note") else "")
        p.end()

    def _stroke(self, p, path, width=3.0):
        """A line that shows on white and on black: green, with a dark edge on both sides."""
        p.setBrush(Qt.BrushStyle.NoBrush)
        cap, join = Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin
        glow = QColor(theme.SIGNAL)
        for more, alpha in ((13, 16), (9, 26), (6, 40)):
            glow.setAlpha(int(alpha * (1 + 1.6 * self.breath)))
            p.setPen(QPen(glow, width + more, cap=cap, join=join))
            p.drawPath(path)
        edge = QColor(theme.INK)
        edge.setAlpha(205)
        p.setPen(QPen(edge, width + 2.4, cap=cap, join=join))
        p.drawPath(path)
        p.setPen(QPen(QColor(theme.SIGNAL), width, cap=cap, join=join))
        p.drawPath(path)

    def _ring(self, p, s):
        out = (1 - s) * 12                              # it closes in on the control
        r = self.ring.adjusted(-out, -out, out, out)
        corner = min(r.height() / 2, r.width() / 2, 10.0 + out)
        path = QPainterPath()
        path.addRoundedRect(r, corner, corner)
        self._stroke(p, path, 3.0 * self.mark.big)

    def _circle(self, p, s):
        """As a hand would draw it: a little askew, and the end runs past the beginning."""
        r, path, n = self.ring, QPainterPath(), 90
        cx, cy, rx, ry = r.center().x(), r.center().y(), r.width() / 2, r.height() / 2
        wide = max(rx, ry) / max(1.0, min(rx, ry))
        bend = 2 / min(5.0, max(2.0, 0.9 * wide))               # around a long word the ellipse becomes a long oval
        round_ = lambda v: math.copysign(abs(v) ** bend, v)  # noqa: E731
        for i in range(int(n * min(1.0, s)) + 1):
            t = i / n
            a = -2.25 + t * 6.75
            k = 1.02 - 0.055 * t + 0.012 * math.sin(3 * a)
            pt = QPointF(cx + rx * k * round_(math.cos(a)) - ry * 0.05 * math.sin(a), cy + ry * k * round_(math.sin(a)) + ry * 0.05 * math.cos(a))
            path.moveTo(pt) if i == 0 else path.lineTo(pt)
        self._stroke(p, path, 3.4)

    def _underline(self, p, s):
        r, path = self.ring, QPainterPath()
        x1 = r.left() + r.width() * min(1.0, s)
        path.moveTo(r.left(), r.bottom() + 1)
        path.quadTo((r.left() + x1) / 2, r.bottom() + 4, x1, r.bottom())
        self._stroke(p, path, 3.4)

    def _arrow(self, p, s):
        a = _arrow_from(self.ring, self.words, self.side)
        to = _edge(self.ring, a)
        mid = QPointF((a.x() + to.x()) / 2 + (to.y() - a.y()) * 0.16, (a.y() + to.y()) / 2 - (to.x() - a.x()) * 0.16)
        n, path = 40, QPainterPath()
        for i in range(int(n * min(1.0, s)) + 1):
            t = i / n
            pt = QPointF((1 - t) ** 2 * a.x() + 2 * (1 - t) * t * mid.x() + t * t * to.x(), (1 - t) ** 2 * a.y() + 2 * (1 - t) * t * mid.y() + t * t * to.y())
            path.moveTo(pt) if i == 0 else path.lineTo(pt)
        if s > 0.9:
            way = math.atan2(to.y() - mid.y(), to.x() - mid.x())
            for turn in (2.6, -2.6):
                path.moveTo(to)
                path.lineTo(to.x() + 15 * math.cos(way + turn), to.y() + 15 * math.sin(way + turn))
        self._stroke(p, path, 3.4)


def _arrow_from(ring, words, side) -> QPointF:
    """Where an arrow begins: at its words, or a hand's width up and to the side where there is room."""
    if not words.isNull() and side in ("below", "above", "left", "right"):
        return {"below": QPointF(words.center().x(), words.top()), "above": QPointF(words.center().x(), words.bottom()),
                "right": QPointF(words.left(), words.center().y()), "left": QPointF(words.right(), words.center().y())}[side]
    screen = QGuiApplication.screenAt(ring.center().toPoint()) or QGuiApplication.primaryScreen()
    g = screen.geometry()
    dx = -90 if ring.left() - 110 > g.left() else 90
    dy = -80 if ring.top() - 100 > g.top() else 80
    return QPointF((ring.left() if dx < 0 else ring.right()) + dx, ring.center().y() + dy)


def _edge(r, a) -> QPointF:
    """The nearest point of the ring's edge as seen from a."""
    c = r.center()
    dx, dy = a.x() - c.x(), a.y() - c.y()
    k = min((r.width() / 2 + 3) / abs(dx) if dx else 1e9, (r.height() / 2 + 3) / abs(dy) if dy else 1e9)
    return QPointF(c.x() + dx * k, c.y() + dy * k)


class PointerWindow(_Over, pointer.PointerMixin):
    """Brepper's pointer (pointer.py), above everything, without clicks and focus."""

    def __init__(self, big=1.0):
        super().__init__()
        self.begin(big)

    def paintEvent(self, event):
        pointer.PointerMixin.paintEvent(self, event)


class LegendWindow(_Over):
    """The sentences of several marks as one list: number, words."""
    PADX, PADY, ROW, DOT, WIDE = 16, 13, 7, 20, 360

    def __init__(self, marks):
        super().__init__()
        self.rows = []
        self.font_ = _font(theme.TYPE["lead"] - 1)
        fm = QFontMetricsF(self.font_)
        flags = int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft)
        y, wide = float(self.PADY), 0.0
        for m in marks:
            r = fm.boundingRect(QRectF(0, 0, self.WIDE - 2 * self.PADX - self.DOT - 10, 300), flags, m.text)
            h = max(math.ceil(r.height()), self.DOT)
            self.rows.append((m.number, m.text, y, h, math.ceil(r.height())))
            y += h + self.ROW
            wide = max(wide, r.width())
        self.size_ = QSizeF(math.ceil(wide) + 2 * self.PADX + self.DOT + 12, y - self.ROW + self.PADY)
        self.box = QRectF()

    def put(self, rects, avoid=()):
        left, top = min(r[0] for r in rects), min(r[1] for r in rects)
        every = left, top, max(r[0] + r[2] for r in rects) - left, max(r[1] + r[3] for r in rects) - top
        screen = screen_of(every) or QGuiApplication.primaryScreen()
        around = logical(every, screen).adjusted(-PAD - 10, -PAD - 10, PAD + 4, PAD + 4)
        self.box, _ = place_label(around, self.size_, QRectF(screen.availableGeometry()), [logical(a, screen) for a in avoid], [logical(r, screen) for r in rects])
        b = self.box.adjusted(-10, -10, 10, 12)
        self.setGeometry(math.floor(b.left()), math.floor(b.top()), math.ceil(b.width()), math.ceil(b.height()))
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(-QPointF(self.geometry().topLeft()))
        p.setOpacity(self.shown)
        path = QPainterPath()
        path.addRoundedRect(self.box, 14, 14)
        for width, alpha in ((9, 14), (6, 22), (3, 36)):
            p.setPen(QPen(QColor(0, 0, 0, alpha), width))
            p.drawPath(path.translated(0, 1.5))
        p.setPen(QPen(QColor(theme.LINE_STRONG), 1))
        p.setBrush(QColor(theme.INK))
        p.drawPath(path)
        for number, text, y, _, th in self.rows:
            x, top = self.box.left() + self.PADX, self.box.top() + y
            badge(p, QPointF(x + self.DOT / 2, top + self.DOT / 2), number, self.DOT / 2)
            p.setFont(self.font_)
            p.setPen(QColor(theme.TEXT))
            p.drawText(QRectF(x + self.DOT + 10, top + max(0, (self.DOT - th) / 2), self.box.right() - x - self.DOT - 14, th + 4), int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft), text)
        p.end()


# ---------------------------------------------------------------- the board

class Board(QObject):
    """What shows on the screen now. show and clear may be called from any
    thread; the windows live on the program's own."""
    _put = pyqtSignal(object)
    _moved = pyqtSignal(object)
    _off = pyqtSignal(object)

    def __init__(self):
        super().__init__()
        app = QApplication.instance()
        if app is not None and QThread.currentThread() is not app.thread():
            self.moveToThread(app.thread())
        self.now = None
        self.windows, self.legend, self.pointer = [], None, None
        self._tip = None                                    # where the pointer stood last, and when
        self._lock = threading.Lock()
        self._put.connect(self._on_put)
        self._moved.connect(self._on_moved)
        self._off.connect(self._on_off)

    # -- any thread
    def point(self, rect, hwnd=0, seconds=2.5) -> Showing:
        """The pointer alone glides to a place Brepper is about to press itself. Showing.there: it has arrived."""
        return self.show([Mark(tuple(rect), kind="none", hwnd=hwnd, pointer=True)], seconds, quick=True)

    def show(self, marks, seconds=12.0, legend=False, avoid=(), on_over=None, quick=False) -> Showing:
        """Marks these places, in place of what was marked before. seconds: as
        long, and a little longer for a longer text; 0: until something else
        ends it."""
        marks = list(marks)
        s = Showing(marks, seconds, legend, [tuple(a) for a in avoid], on_over=on_over, quick=quick)
        s.rects, s.seen = [tuple(m.rect) for m in marks], [True] * len(marks)
        s.base = [_window_rect(m.hwnd) or (0, 0, 0, 0) for m in marks]
        s.until = time.monotonic() + seconds + READ_S * sum(len(m.text) for m in marks) if seconds else 0.0
        with self._lock:
            before, self.now = self.now, s
        if before is not None:
            before.end("cleared")
        self._put.emit(s)
        threading.Thread(target=self._follow, args=(s,), name="marks", daemon=True).start()
        return s

    def clear(self, why="cleared"):
        with self._lock:
            s, self.now = self.now, None
        if s is not None:
            s.end(why)
            self._off.emit(s)

    @property
    def showing(self) -> bool:
        s = self.now
        return s is not None and not s.over.is_set()

    # -- the thread that looks where things are
    def _follow(self, s):
        if WINDOWS:
            try:
                _user32.SetThreadDpiAwarenessContext.argtypes = [_H]
                _user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
            except AttributeError:
                pass
        keys, asked, gone, topped = _Input(), time.monotonic(), [0] * len(s.marks), time.monotonic()
        asking = threading.Event()
        found, scrolled = {}, 0.0
        try:
            while not s.over.is_set():
                time.sleep(TICK_S)
                esc, at = keys.look()
                if esc:
                    s.end("esc")
                    break
                if at is not None:
                    hit = next((i for i, r in enumerate(s.rects) if s.seen[i] and _within(at, r)), None)
                    if hit is not None:
                        s.clicked = hit
                        s.end("click")
                        break
                    s.missed = s.missed[-20:] + [(*at, time.monotonic())]
                now = time.monotonic()
                if s.until and now > s.until:
                    s.end("time")
                    break
                rects, seen = list(s.rects), []
                for i, m in enumerate(s.marks):
                    win = _window_rect(m.hwnd)
                    if win == ():
                        gone[i] = 99
                        seen.append(False)
                        continue
                    if win is None:
                        seen.append(False)
                        continue
                    if win[:2] != s.base[i][:2]:            # its window was moved
                        dx, dy = win[0] - s.base[i][0], win[1] - s.base[i][1]
                        x, y, w, h = rects[i]
                        rects[i] = x + dx, y + dy, w, h
                    if win != s.base[i]:
                        s.base[i] = win
                        found.pop(i, None)                  # looked up before it moved
                    if i in found:
                        new, at_win = found.pop(i)
                        if new is None:
                            gone[i] += 1
                        elif at_win == win:
                            scrolled = now if tuple(new) != tuple(rects[i]) else scrolled
                            gone[i], rects[i] = 0, tuple(new)
                    seen.append(gone[i] < 2 and _open_there(m.hwnd, rects[i]))
                if all(g >= 5 for g in gone):
                    s.end("gone")
                    break
                if now - asked > (SOON_S if now - scrolled < 0.5 else ASK_S) and not asking.is_set() and any(m.follow for m in s.marks):
                    asked = now
                    asking.set()
                    threading.Thread(target=self._ask, args=(s, found, asking), name="marks-ask", daemon=True).start()
                top = now - topped > TOP_S
                if rects != s.rects or seen != s.seen or top:
                    topped = now if top else topped
                    s.rects, s.seen = rects, seen
                    self._moved.emit(s)
        except Exception:  # noqa: BLE001 — marks that cannot follow must not stay for ever
            core.log.exception("marks: following")
            s.end("gone")
        with self._lock:
            if self.now is s:
                self.now = None
        try:
            self._off.emit(s)
        except RuntimeError:                                # the program is closing, the board is gone
            pass

    @staticmethod
    def _ask(s, found, asking):
        """Asks the programs where the marked things are now: beside the following, a slow program must not make it stutter."""
        try:
            for i, m in enumerate(s.marks):
                if m.follow is None or s.over.is_set():
                    continue
                win = _window_rect(m.hwnd)
                try:
                    found[i] = m.follow(), win
                except Exception as e:  # noqa: BLE001 — not known this time
                    core.log.debug("marks: follow: %s", type(e).__name__)
        finally:
            asking.clear()

    # -- the program's thread
    def _on_put(self, s):
        self._drop()
        if s.over.is_set():
            return
        still = calm()
        self._set = s
        for i, m in enumerate(s.marks):
            w = MarkWindow(m, with_text=not s.legend)
            if w.put(s.rects[i], s.avoid, [r for k, r in enumerate(s.rects) if k != i]):
                self.windows.append(w)
                w.come(still, DRAW_MS if m.kind in ("circle", "arrow", "underline") else COME_MS)
            else:
                self.windows.append(None)
        self._point(s, still)
        if s.legend:
            self.legend = LegendWindow(s.marks)
            self.legend.put(s.rects, s.avoid)
            self.legend.come(still)

    def _point(self, s, still):
        """The pointer goes to the first mark that wants it; the ring closes when it is nearly there."""
        w = next((w for w in self.windows if w is not None and w.seat is not None), None)
        if w is None:
            s.there.set()
            return
        self.pointer = PointerWindow(w.mark.big)
        to = QPointF(*w.seat.tip)
        last = self._tip[0] if self._tip and time.monotonic() - self._tip[1] < 60 else None
        start = pointer.start_for(to, last, _mouse_at())
        ms = 0 if still or start is None else pointer.glide_ms(math.hypot(to.x() - start.x(), to.y() - start.y()), s.quick)
        self.pointer.aim(w.seat, start, ms, still, s.there.set)
        self.pointer.come(still, 140)
        if ms and not s.quick:
            w.hold(round(ms * 0.72))

    def _on_moved(self, s):
        if getattr(self, "_set", None) is not s or s.over.is_set():
            return
        moved = False
        for w, rect, seen in zip(self.windows, s.rects, s.seen):
            if w is None or w.leaving:
                continue
            if getattr(w, "at", None) != rect:
                w.at = rect
                moved = w.put(rect, s.avoid, [r for r in s.rects if r != rect], keep_side=True) or moved
            if seen != w.isVisible():
                w.setVisible(seen)
            w.on_top()
            if self.pointer is not None and w.seat is not None:
                if w.seat != self.pointer.seat:
                    self.pointer.move_to(w.seat)
                if seen != self.pointer.isVisible():
                    self.pointer.setVisible(seen)
                self.pointer.on_top()
        if self.legend is not None:
            if moved:
                self.legend.put(s.rects, s.avoid)
            if any(s.seen) != self.legend.isVisible():
                self.legend.setVisible(any(s.seen))
            self.legend.on_top()

    def _on_off(self, s):
        if getattr(self, "_set", None) is s:
            self._drop()

    def _drop(self):
        still = calm()
        if self.pointer is not None:
            self._tip = QPointF(self.pointer.at), time.monotonic()
        for w in [*self.windows, self.legend, self.pointer]:
            if w is not None:
                w.go(still)
        self.windows, self.legend, self.pointer, self._set = [], None, None, None


_board = None
_board_lock = threading.Lock()


def board() -> Board:
    """The one board of this program, made at first use, from any thread."""
    global _board
    with _board_lock:
        if _board is None:
            _board = Board()
        return _board


def forget():
    """For tests: the next board() is a new one."""
    global _board
    if _board is not None:
        _board.clear()
    _board = None


__all__ = ["Board", "Label", "LegendWindow", "Mark", "MarkWindow", "Showing", "board", "calm", "logical", "place_label", "screen_of"]
