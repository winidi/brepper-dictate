"""Brepper's own pointer: a green arrow, larger than a mouse pointer, that glides
to a place on the screen and stays there, tapping gently. It is only drawn. The
real mouse is never touched, and a click goes through it.

    seat(ring, area, avoid, big) -> Seat     where it stands beside a ring: the
                                             tip at its edge, nothing covered
    PointerWindow(big)                       the window it is drawn in
        .aim(seat, start, ms)                glides there from start (None: it is
                                             simply there)

screen_marks.Board shows it together with a ring and a sentence (Mark.pointer),
or alone and quick, before Brepper presses something itself (Board.point).

It has to be found at once by somebody who sees badly, on a white page and on a
black one: signal green with a dark edge, and a light line around that. It never
lies over the word it points at: the arrow stands outside of the ring and only
its tip touches it. Which side, is worked out (seat): where there is room on the
screen, and where it covers the least of what can be read there.

One window, no larger than the arrow, is moved along the way. Between two
screens it does not glide: it comes in beside its place, for a window that
changes its scaling on the way jumps.
"""
import functools
import math
from dataclasses import dataclass

from PyQt6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QTimer, QVariantAnimation
from PyQt6.QtGui import QColor, QGuiApplication, QLinearGradient, QPainter, QPainterPath, QPen

import theme

TALL = 46.0                 # of the arrow, in Qt's units, at size 1
ROOM = 16                   # around it in its window: the light line, the shadow, the tapping
SLOW_MS, SLOW_MOST = 520, 950       # a lesson: the eye follows it
QUICK_MS, QUICK_MOST = 110, 170     # before a press of Brepper's own: nobody waits for it
TAP_MS, FRAME_MS = 2600, 33         # one gentle tap; how often it is drawn while it stands
TAP_PX = 6.0
# The arrow of every computer, its tip at 0,0, in shares of its height.
_SHAPE = ((0, 0), (0, .83), (.19, .66), (.315, .96), (.455, .90), (.33, .61), (.60, .60))


@dataclass(frozen=True)
class Seat:
    """Where the arrow stands: its tip, and to which side its body lies."""
    tip: tuple                  # x, y in Qt's units, on the desktop
    left: bool = False          # the body lies to the left of the tip
    up: bool = False            # ... above it
    big: float = 1.0

    @property
    def body(self) -> QRectF:
        """What the arrow covers."""
        w, h = 0.62 * TALL * self.big, 0.97 * TALL * self.big
        return QRectF(self.tip[0] - (w if self.left else 0), self.tip[1] - (h if self.up else 0), w, h)

    @property
    def away(self) -> QPointF:
        """One step from the ring towards the body."""
        return QPointF(-0.6 if self.left else 0.6, -0.8 if self.up else 0.8)


def seat(ring: QRectF, area: QRectF, avoid=(), big=1.0) -> Seat:
    """The best of the places around a ring: on the screen, and over as little as can be of what is marked in avoid."""
    x_in = min(max(ring.width() * 0.26, 8.0), 46.0)
    right, left = ring.right() - x_in, ring.left() + x_in
    places = [Seat((right, ring.bottom()), False, False, big), Seat((left, ring.bottom()), True, False, big),
              Seat((ring.right(), ring.center().y()), False, False, big), Seat((ring.left(), ring.center().y()), True, False, big),
              Seat((right, ring.top()), False, True, big), Seat((left, ring.top()), True, True, big)]
    best = None
    for n, s in enumerate(places):
        b = s.body
        out = max(0.0, area.left() - b.left()) + max(0.0, b.right() - area.right()) + max(0.0, area.top() - b.top()) + max(0.0, b.bottom() - area.bottom())
        hidden = sum(_share(b, a) for a in avoid if not a.contains(ring))
        inside = _share(b, ring.adjusted(3, 3, -3, -3))
        cost = 50 * out + 3 * hidden + 2 * inside + 0.25 * n
        if best is None or cost < best[0]:
            best = cost, s
    if best[0] > 50 * 12:                                   # a thing as large as the screen: in the middle of it
        return Seat((ring.center().x(), ring.center().y()), False, False, big)
    return best[1]


def _share(a: QRectF, b: QRectF) -> float:
    c = a.intersected(b)
    return c.width() * c.height() / max(1.0, min(a.width() * a.height(), b.width() * b.height())) if c.width() > 0 and c.height() > 0 else 0.0


def glide_ms(way: float, quick=False) -> int:
    """How long it is on its way: a little longer for a longer one, never long."""
    least, most = (QUICK_MS, QUICK_MOST) if quick else (SLOW_MS, SLOW_MOST)
    return round(min(most, least + way * (0.06 if quick else 0.45)))


@functools.lru_cache(16)
def _arrow(big, left, up) -> QPainterPath:
    path = QPainterPath()
    for i, (x, y) in enumerate(_SHAPE):
        p = QPointF(x * TALL * big * (-1 if left else 1), y * TALL * big * (-1 if up else 1))
        path.moveTo(p) if i == 0 else path.lineTo(p)
    path.closeSubpath()
    return path


def paint_arrow(p: QPainter, seat_: Seat, shown=1.0):
    """The arrow with its tip at 0,0 of the painter."""
    path = _arrow(seat_.big, seat_.left, seat_.up)
    k = seat_.big ** 0.5
    round_ = dict(cap=Qt.PenCapStyle.RoundCap, join=Qt.PenJoinStyle.RoundJoin)
    p.setBrush(Qt.BrushStyle.NoBrush)
    for width, alpha in ((15, 13), (11.5, 20), (8.5, 30)):          # it stands a little above the page
        p.setPen(QPen(QColor(0, 0, 0, round(alpha * shown)), width * k, **round_))
        p.drawPath(path.translated(0, 2.2 * k))
    p.setPen(QPen(QColor(255, 255, 255, 235), 7.4 * k, **round_))   # seen on black
    p.drawPath(path)
    p.setPen(QPen(QColor(theme.INK), 4.4 * k, **round_))            # seen on white
    p.drawPath(path)
    r = path.boundingRect()
    fill = QLinearGradient(r.topLeft(), r.bottomLeft())
    fill.setColorAt(1.0 if seat_.up else 0.0, QColor(theme.SIGNAL_BRIGHT))
    fill.setColorAt(0.0 if seat_.up else 1.0, QColor(theme.SIGNAL))
    p.setPen(QPen(QColor(theme.SIGNAL), 0.8, **round_))
    p.setBrush(fill)
    p.drawPath(path)


def tap(t: float) -> tuple:
    """(how far it is drawn back, 0..1; how far the ripple of the tap has gone, 0..1, None: there is none), t: 0..1 of one tap."""
    if t < 0.34:                                            # back a little ...
        return 0.5 - 0.5 * math.cos(math.pi * t / 0.34), None
    if t < 0.50:                                            # ... and there
        return 0.5 + 0.5 * math.cos(math.pi * (t - 0.34) / 0.16), None
    return 0.0, (t - 0.50) / 0.34 if t < 0.84 else None


class PointerMixin:
    """The arrow in a window of its own. screen_marks makes the window: one over everything that takes neither clicks nor focus."""

    def begin(self, big=1.0):
        self.seat = Seat((0, 0), big=big)
        self.at = QPointF()                 # the tip now
        self.t, self.gliding, self.arrived = 0.0, False, None
        self._way = QVariantAnimation(self, startValue=0.0, endValue=1.0, easingCurve=QEasingCurve.Type.InOutCubic)
        self._way.valueChanged.connect(self._on_way)
        self._way.finished.connect(self._there)
        self._beat = QTimer(self, interval=FRAME_MS)
        self._beat.timeout.connect(self._on_beat)
        self.taps = True

    def aim(self, seat_, start=None, ms=0, still=False, arrived=None):
        """To this seat. start: where the tip comes from; None or no time: it is there at once."""
        self._way.stop()
        self._beat.stop()
        self.seat, self.arrived, self.t = seat_, arrived, 0.0
        to = QPointF(*seat_.tip)
        if start is None or not ms or still:
            self.at = to
            self._fit()
            if still:
                self.taps = False
            self._there()
            return
        self.gliding = True
        d = to - start
        far = math.hypot(d.x(), d.y())
        side = QPointF(-d.y(), d.x()) / (far or 1.0) * min(70.0, 0.14 * far) * (1 if d.x() >= 0 else -1)      # a light curve, as a hand goes
        self._path = start, (start + to) / 2 - side, to
        self.at = QPointF(start)
        self._fit()
        self._way.setDuration(int(ms))
        self._way.setEasingCurve(QEasingCurve.Type.OutCubic if ms <= QUICK_MOST else QEasingCurve.Type.InOutCubic)     # a quick one is nearly there at half its time
        self._way.start()

    def move_to(self, seat_):
        """What it stands at was moved or scrolled: it goes along at once."""
        self.seat = seat_
        if self.gliding:                    # still on its way: to the new place
            a, m, b = self._path
            to = QPointF(*seat_.tip)
            self._path = a, m + (to - b) / 2, to
            return
        self.at = QPointF(*seat_.tip)
        self._fit()

    def _on_way(self, v):
        if not self.gliding:
            return
        a, m, b = self._path
        v = float(v)
        self.at = a * (1 - v) ** 2 + m * (2 * (1 - v) * v) + b * v ** 2
        self._fit()

    def _there(self):
        self.gliding = False
        if self.taps:
            self._beat.start()
        done, self.arrived = self.arrived, None
        if done is not None:
            done()

    def _on_beat(self):
        if not self.isVisible():
            return
        self.t = (self.t + FRAME_MS / TAP_MS) % 1.0
        back, ripple = tap(self.t)
        now = round(back, 2), ripple
        if now != getattr(self, "_drawn", None):            # it rests between two taps: nothing is drawn then
            self._drawn = now
            self.update()

    def _fit(self):
        b, pad = self.seat.body.translated(self.at - QPointF(*self.seat.tip)), ROOM * self.seat.big ** 0.5 + 8
        box = b.adjusted(-pad, -pad, pad, pad)
        x, y, w, h = math.floor(box.left()), math.floor(box.top()), math.ceil(box.width()) + 1, math.ceil(box.height()) + 1
        if (self.width(), self.height()) != (w, h):
            self.setGeometry(x, y, w, h)
        elif (self.x(), self.y()) != (x, y):
            self.move(x, y)
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setOpacity(min(1.0, self.shown))
        p.translate(self.at - QPointF(self.geometry().topLeft()))
        back, ripple = tap(self.t) if self.taps and not self.gliding else (0.0, None)
        if ripple is not None:                              # what a tap leaves: one quiet ring around the tip
            r, a = (5 + 13 * ripple) * self.seat.big ** 0.5, (1 - ripple) ** 1.5
            for colour, alpha, width in ((theme.INK, 120, 4.2), (theme.SIGNAL, 255, 2.2)):
                c = QColor(colour)
                c.setAlpha(round(alpha * a))
                p.setPen(QPen(c, width))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(QPointF(0, 0), r, r)
        p.translate(self.seat.away * (TAP_PX * back * self.seat.big))
        paint_arrow(p, self.seat, self.shown)
        p.end()


def start_for(to: QPointF, last, mouse) -> "QPointF | None":
    """Where a glide begins: where it was last, else at the person's own mouse pointer, for there they look. Only on the
    same screen; on another one, or with neither, a hand's width beside the place."""
    screen = QGuiApplication.screenAt(to.toPoint())
    for p in (last, mouse):
        if p is not None and screen is not None and QGuiApplication.screenAt(p.toPoint()) is screen:
            return QPointF(p)
    if screen is None:
        return None
    g = QRectF(screen.geometry())
    return QPointF(min(to.x() + 150, g.right() - 20), min(to.y() + 120, g.bottom() - 20))


__all__ = ["PointerMixin", "Seat", "glide_ms", "paint_arrow", "seat", "start_for", "tap"]
