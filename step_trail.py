"""The steps of a task, in the answer window while "Do it" works.

The last few stand under each other: a tick at those that are done, a turning
arc at the one it is at. Once the task is over one quiet line is left ("4
steps · 6 s"); a click opens them all again. GUI thread only.
"""
import time

from PyQt6.QtCore import QEasingCurve, QPointF, QRectF, QSize, Qt, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen, QPolygonF
from PyQt6.QtWidgets import QSizePolicy, QWidget

import theme
from i18n import tr

ROW, LAST, MOST = 25, 4, 40     # height of a line; lines shown while it works; kept in all
TURN_MS = 1100


class StepTrail(QWidget):
    changed = pyqtSignal()      # its height is another one now

    def __init__(self, parent=None):
        super().__init__(parent)
        self.steps, self.state, self.open = [], "idle", False      # idle, working, waiting, done, stopped
        self._began = self._took = 0.0
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self._turn = QVariantAnimation(self)
        self._turn.setDuration(TURN_MS)
        self._turn.setStartValue(0.0)
        self._turn.setEndValue(360.0)
        self._turn.setLoopCount(-1)
        self._turn.setEasingCurve(QEasingCurve.Type.Linear)
        self._turn.valueChanged.connect(lambda _: self.update())
        self.hide()

    # ------------------------------------------------------------------ what happens
    def begin(self):
        """A new task: nothing done yet."""
        self.steps, self.open = [], False
        self._began = time.monotonic()
        self._set("working")

    def add(self, text):
        """The next step; the one before it is done."""
        text = " ".join(str(text).split())
        if not text or self.state in ("done", "stopped"):
            return
        if not self.steps or self.steps[-1] != text:
            self.steps.append(text)
        self._set("working")

    def wait(self):
        """It asks the person: nothing moves until they answer."""
        if self.state == "working":
            self._set("waiting")

    def resume(self):
        """The person answered: it goes on."""
        if self.state == "waiting":
            self._set("working")

    def finish(self, ok=True):
        if self.state in ("working", "waiting"):
            self._took = time.monotonic() - self._began
            self._set("done" if ok else "stopped")

    def _set(self, state):
        self.state = state
        turning = state == "working" and bool(self.steps)
        if turning and self._turn.state() != QVariantAnimation.State.Running:
            self._turn.start()
        elif not turning:
            self._turn.stop()
        over = state in ("done", "stopped")
        self.setCursor(Qt.CursorShape.PointingHandCursor if over else Qt.CursorShape.ArrowCursor)
        self.setVisible(bool(self.steps))
        self._again()

    def _again(self):
        self.setAccessibleName(", ".join(self._lines()))
        self.updateGeometry()
        self.setFixedHeight(self.sizeHint().height())
        self.update()
        self.changed.emit()

    def summary(self) -> str:
        n, s = len(self.steps), max(1, round(self._took))
        steps = tr("1 step") if n == 1 else tr("{n} steps", n=n)
        took = tr("{n} s", n=s) if s < 90 else tr("{n} min", n=round(s / 60))
        return f"{steps} · {took}" + ("" if self.state == "done" else " · " + tr("stopped"))

    def record(self) -> str:
        """All of it in one line, for the conversation that is kept: what was done stays to be looked up."""
        if not self.steps or self.state not in ("done", "stopped"):
            return ""
        return self.summary() + ": " + " \u2192 ".join(self.steps[-MOST:])

    def _lines(self) -> list:
        if self.state in ("done", "stopped"):
            return [self.summary()] + (self.steps[-MOST:] if self.open else [])
        return self.steps[-LAST:]

    # ------------------------------------------------------------------ how it looks
    def sizeHint(self):
        return QSize(200, ROW * len(self._lines()))

    def mouseReleaseEvent(self, event):
        if self.state in ("done", "stopped") and event.button() == Qt.MouseButton.LeftButton:
            self.open = not self.open
            self._again()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        f = QFont(self.font())
        f.setPixelSize(theme.TYPE["body"])
        p.setFont(f)
        m, over = QFontMetrics(f), self.state in ("done", "stopped")
        lines = self._lines()
        for n, line in enumerate(lines):
            box = QRectF(0, n * ROW, self.width(), ROW)
            mark = QRectF(1, box.center().y() - 7, 14, 14)
            now = not over and n == len(lines) - 1
            if over and n == 0:
                self._arrow(p, mark)
                colour = theme.TEXT_FAINT
            elif now:
                self._arc(p, mark)
                colour = theme.TEXT
            else:
                stopped = self.state == "stopped" and n == len(lines) - 1
                self._tick(p, mark, theme.TEXT_FAINT if stopped else theme.SIGNAL)
                colour = theme.TEXT_FAINT
            p.setPen(QColor(colour))
            text = m.elidedText(line, Qt.TextElideMode.ElideRight, int(box.width() - 26))
            p.drawText(box.adjusted(24, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
        p.end()

    def _pen(self, colour, width=1.8):
        pen = QPen(QColor(colour), width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        return pen

    def _tick(self, p, r, colour):
        p.setPen(self._pen(colour))
        p.drawPolyline(QPolygonF([QPointF(r.left() + 2.5, r.center().y() + .5), QPointF(r.left() + 5.8, r.bottom() - 3.2),
                                  QPointF(r.right() - 2, r.top() + 3.4)]))

    def _arrow(self, p, r):
        p.setPen(self._pen(theme.TEXT_FAINT, 1.6))
        c = r.center()
        ends = ([(-3.5, -1.7), (0, 1.8), (3.5, -1.7)] if self.open else [(-1.7, -3.5), (1.8, 0), (-1.7, 3.5)])
        p.drawPolyline(QPolygonF([QPointF(c.x() + x, c.y() + y) for x, y in ends]))

    def _arc(self, p, r):
        inner = r.adjusted(1.5, 1.5, -1.5, -1.5)
        p.setPen(self._pen(theme.LINE_STRONG, 2))
        p.drawEllipse(inner)
        if self.state == "waiting":
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.WARN))
            p.drawEllipse(r.adjusted(4, 4, -4, -4))
            p.setBrush(Qt.BrushStyle.NoBrush)
            return
        p.setPen(self._pen(theme.SIGNAL, 2))
        p.drawArc(inner, int(-(self._turn.currentValue() or 0.0) * 16), 100 * 16)
