"""Brepper's face: a small robot in the green of the logo, whose bars have
become its eyes. It tells at a glance what Brepper is at: listening, thinking,
speaking (the mouth follows the sound), asking something, done, or sorry.

    face = Face(44)
    face.level = speaker.level      # 0..1 while it speaks; what the mouth follows
    face.show_state("speaking")
    face.show_muted(True)           # it speaks and nobody can hear it: the crossed loudspeaker

Everything is drawn, nothing is a picture file. A state is a set of numbers
(POSES) the face glides to, so one never jumps into the next. While nothing
moves no timer runs, only the blink every few seconds. With the animations of
Windows switched off it holds still, apart from the mouth.
"""
import gc
import math
import random
import sys
import time

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PyQt6.QtWidgets import QWidget

import theme
from i18n import tr

FRAME_MS = 33
GLIDE = 11.0                        # how fast it goes from one state to the next (per second)
BLINK_S, BLINK_EVERY = 0.16, (3.0, 6.5)
#        eyes: height, look right, look down, closed into a smile; mouth: width, open, bent up; brow raised; head tilted; glow
POSES = {
    "calm":      dict(eye=.24, x=.0, y=.0, joy=.0, wide=.24, open=.0, bend=.055, brow=.0, tilt=0.0, glow=.15),
    "listening": dict(eye=.29, x=.0, y=-.01, joy=.0, wide=.18, open=.0, bend=.045, brow=.25, tilt=0.0, glow=.55),
    "thinking":  dict(eye=.21, x=.05, y=-.055, joy=.0, wide=.13, open=.0, bend=.0, brow=.35, tilt=0.0, glow=.35),
    "speaking":  dict(eye=.25, x=.0, y=-.015, joy=.0, wide=.25, open=.05, bend=.05, brow=.1, tilt=0.0, glow=.5),
    "asking":    dict(eye=.21, x=.0, y=.005, joy=.0, wide=.13, open=.035, bend=.0, brow=1.0, tilt=7.0, glow=.45),
    "happy":     dict(eye=.24, x=.0, y=-.01, joy=1.0, wide=.31, open=.0, bend=.1, brow=.0, tilt=0.0, glow=.5),
    "sorry":     dict(eye=.19, x=.0, y=.025, joy=.0, wide=.2, open=.0, bend=-.045, brow=.0, tilt=-4.0, glow=.0),
    "asleep":    dict(eye=.03, x=.0, y=.03, joy=.0, wide=.13, open=.0, bend=.02, brow=.0, tilt=0.0, glow=.0),
}
MOVES = ("listening", "thinking", "speaking")       # there is something to follow, or time passes


def names() -> dict:
    """The state in words, for a tool tip and for who has the screen read out."""
    return {"calm": tr("Brepper"), "listening": tr("Brepper is listening"), "thinking": tr("Brepper is thinking"), "speaking": tr("Brepper is speaking"),
            "asking": tr("Brepper asks something"), "happy": tr("Done"), "sorry": tr("That did not work."), "asleep": tr("Brepper is paused")}


def still() -> bool:
    """Has the person switched the animations of their computer off?"""
    if sys.platform != "win32":
        return False
    import ctypes
    on = ctypes.c_int(1)
    ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)      # SPI_GETCLIENTAREAANIMATION
    return not on.value


def paint(p, box, pose, level=0.0, blink=0.0, muted=False, waves=0.0, grey=False, spark=0.0):
    """The head in a square of the painter. pose: one of POSES or a mix; level: how loud it speaks; blink: 0..1; waves: how much of the sound
    beside it is seen; spark: how bright the dot on its antenna is."""
    s = box.width()
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(box.center())
    glow = pose["glow"] * (1 + .5 * level)
    if glow > .02:
        g = QRadialGradient(QPointF(0, s * .03), s * .5)
        c = QColor(theme.SIGNAL)
        for at, share in ((.55, .55), (.8, .2), (1.0, 0.0)):
            c.setAlphaF(min(1.0, glow * share))
            g.setColorAt(at, c)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(g)
        p.drawEllipse(QPointF(0, s * .03), s * .5, s * .5)
    if waves > .05 and not muted:   # what comes out of it, on both sides
        c = QColor(theme.SIGNAL)
        c.setAlphaF(max(0.0, min(1.0, waves * (level * 1.2 + .1))))
        p.setPen(QPen(c, max(1.3, s * .03), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.setBrush(Qt.BrushStyle.NoBrush)
        for start in (-20, 160):
            p.drawArc(QRectF(-s * .48, -s * .45, s * .96, s * .96), start * 16, 40 * 16)
    p.translate(0, s * .035)
    p.rotate(pose["tilt"])
    shell = [QColor(x) for x in ((theme.SIGNAL_BRIGHT, theme.SIGNAL, "#8FCF38") if not grey else ("#C9CDD8", theme.TEXT_MUTED, theme.TEXT_FAINT))]
    light = shell[1] if not grey else QColor(theme.TEXT_MUTED)
    # the antenna and the ears
    p.setPen(QPen(shell[2], max(1.2, s * .032), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(QPointF(0, -s * .3), QPointF(0, -s * .4))
    p.setPen(Qt.PenStyle.NoPen)
    dot = QColor(shell[1]) if spark <= 0 else QColor.fromRgbF(*(a + (b - a) * min(1.0, spark) for a, b in zip(shell[1].getRgbF()[:3], (1.0, 1.0, 1.0))))
    p.setBrush(dot)
    p.drawEllipse(QPointF(0, -s * .42), s * .047, s * .047)
    p.setBrush(shell[2])
    for side in (-1, 1):
        p.drawRoundedRect(QRectF(side * s * .385 - s * .045, -s * .1, s * .09, s * .2), s * .04, s * .04)
    # the shell, and the visor in it
    body = QLinearGradient(QPointF(-s * .1, -s * .32), QPointF(s * .1, s * .32))
    for at, c in zip((0, .5, 1), shell):
        body.setColorAt(at, c)
    p.setBrush(body)
    p.drawRoundedRect(QRectF(-s * .37, -s * .32, s * .74, s * .64), s * .25, s * .25)
    glass = QLinearGradient(QPointF(0, -s * .23), QPointF(0, s * .23))
    glass.setColorAt(0, QColor("#1F2536"))
    glass.setColorAt(1, QColor("#0B0D14"))
    p.setBrush(glass)
    p.drawRoundedRect(QRectF(-s * .295, -s * .235, s * .59, s * .47), s * .175, s * .175)

    line = max(1.5, s * .042)
    for side in (-1, 1):
        x, y = s * (.13 * side + pose["x"]), s * (-.055 + pose["y"])
        tall, broad = s * pose["eye"] * .68 * (1 - blink * .9), s * .078
        if pose["joy"] > .5:
            arc = QPainterPath(QPointF(x - s * .062, y + s * .03))
            arc.quadTo(QPointF(x, y - s * .085), QPointF(x + s * .062, y + s * .03))
            p.setPen(QPen(light, line, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(arc)
        else:
            tall = max(tall, line * .8)
            soft = QColor(light)
            soft.setAlphaF(.2)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(soft)
            edge = s * .022
            p.drawRoundedRect(QRectF(x - broad / 2 - edge, y - tall / 2 - edge, broad + 2 * edge, tall + 2 * edge), broad / 2 + edge, broad / 2 + edge)
            p.setBrush(light)
            p.drawRoundedRect(QRectF(x - broad / 2, y - tall / 2, broad, tall), min(broad, tall) / 2, min(broad, tall) / 2)
        if pose["brow"] > .55 and side == 1:
            p.setPen(QPen(light, line * .75, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            top = y - s * (pose["eye"] * .34 + .03)
            p.drawLine(QPointF(x - s * .045, top + s * .01), QPointF(x + s * .05, top - s * .02))
    wide, open_, y = s * pose["wide"] * .85 * (1 - .12 * level), s * (pose["open"] + .125 * level) * .85, s * .125
    if open_ > s * .025:            # it speaks: a lit mouth that opens as far as the voice is loud
        top, tall = y - s * .035, max(line * .6, open_)
        mouth = QPainterPath(QPointF(-wide / 2, top))
        mouth.quadTo(QPointF(0, top + s * .012), QPointF(wide / 2, top))
        mouth.cubicTo(QPointF(wide * .46, top + tall * 1.25), QPointF(-wide * .46, top + tall * 1.25), QPointF(-wide / 2, top))
        p.setPen(QPen(light, line * .8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(light)
        p.drawPath(mouth)
    else:
        mouth = QPainterPath(QPointF(-wide / 2, y - s * pose["bend"] * .5))
        mouth.quadTo(QPointF(0, y + s * pose["bend"] * 1.4), QPointF(wide / 2, y - s * pose["bend"] * .5))
        p.setPen(QPen(light, line, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(mouth)
    p.rotate(-pose["tilt"])
    p.translate(0, -s * .035)
    if muted:
        _crossed(p, QPointF(s * .32, s * .31), s * .175)
    p.restore()


def _crossed(p, at, r):
    """A loudspeaker, struck through, in a yellow dot."""
    p.setPen(QPen(QColor(theme.INK), max(1.0, r * .22)))
    p.setBrush(QColor(theme.WARN))
    p.drawEllipse(at, r, r)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(theme.INK))
    x, y, k = at.x() - r * .12, at.y(), r * .5
    cone = QPainterPath(QPointF(x - k * .75, y - k * .35))
    for px, py in ((-.25, -.35), (.45, -.9), (.45, .9), (-.25, .35), (-.75, .35)):
        cone.lineTo(QPointF(x + k * px, y + k * py))
    p.drawPath(cone)
    p.setPen(QPen(QColor(theme.INK), max(1.2, r * .2), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(QPointF(at.x() - r * .58, at.y() + r * .58), QPointF(at.x() + r * .58, at.y() - r * .58))


class Face(QWidget):
    def __init__(self, size=44, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.state, self.muted, self.level = "calm", False, (lambda: 0.0)
        self._then = ""             # the state after a short one ("happy")
        self._pose, self._loud, self._waves = dict(POSES["calm"]), 0.0, 0.0
        self._at = self._began = time.monotonic()
        self._blink_from = 0.0
        self._still = still()
        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self._tick)
        self._next = QTimer(self)
        self._next.setSingleShot(True)
        self._next.timeout.connect(self._blink)
        self._over = QTimer(self)
        self._over.setSingleShot(True)
        self._over.timeout.connect(lambda: self.show_state(self._then or "calm"))
        self._name()

    # ------------------------------------------------------------------ what it shows
    def show_state(self, state, for_ms=0, then="calm"):
        """One of POSES; for_ms: only so long, and then the other one."""
        self._over.stop()
        if for_ms:
            self._then = then
            self._over.start(for_ms)
        if state == self.state:
            return
        self.state, self._began = state, time.monotonic()
        self._name()
        self._wake()

    def show_muted(self, muted):
        if muted != self.muted:
            self.muted = muted
            self._name()
            self.update()

    def _name(self):
        text = names()[self.state] + (". " + tr("The sound of the computer is off.") if self.muted else "")
        self.setAccessibleName(text)
        self.setToolTip(text)

    # ------------------------------------------------------------------ how it moves
    def _wake(self):
        if not self.isVisible():
            self._pose = dict(POSES[self.state])
        elif not self._timer.isActive():
            self._at = time.monotonic()
            self._timer.start()
        self.update()

    def showEvent(self, _event):
        self._still = still()
        self._wake()
        self._plan_blink()

    # No hideEvent: both timers find out by themselves that nobody sees the face. A window thrown away while it is open hides its children when
    # their Python half is gone already, and an error in there ends the whole program.

    def _plan_blink(self):
        if not self._still:
            self._next.start(int(1000 * random.uniform(*BLINK_EVERY)))

    def _blink(self):
        if self.isVisible():
            self._blink_from = time.monotonic()
            self._wake()
            self._plan_blink()

    def _tick(self):
        now = time.monotonic()
        dt, self._at = min(0.1, now - self._at), now
        want = dict(POSES[self.state])
        t = now - self._began
        if self.state == "thinking" and not self._still:            # looks for it: up here, up there
            want["x"] = .055 * math.sin(t * 1.9)
            want["tilt"] = 3 * math.sin(t * 1.9)
        share = 1.0 if self._still else 1 - math.exp(-GLIDE * dt)
        self._pose = {k: v + (want[k] - v) * share for k, v in self._pose.items()}
        loud = max(0.0, min(1.0, float(self.level() or 0))) if self.state in ("speaking", "listening") else 0.0
        self._loud += (loud - self._loud) * min(1.0, dt * (34 if loud > self._loud else 20))      # opens faster than it closes
        self._waves += ((1.0 if self.state == "speaking" else 0.0) - self._waves) * share
        rest = max(abs(want[k] - v) * (.02 if k == "tilt" else 1) for k, v in self._pose.items())
        if self.state not in MOVES and rest < .002 and self._loud < .01 and self._waves < .02 and now - self._blink_from > BLINK_S or not self.isVisible():
            self._timer.stop()
        self.update()

    def blink(self) -> float:
        t = (time.monotonic() - self._blink_from) / BLINK_S
        return math.sin(math.pi * t) if 0 <= t <= 1 else 0.0

    def paintEvent(self, _event):
        p = QPainter()
        if not p.begin(self):
            return
        # Python may tidy up in the middle of this and throw away another window: Qt does not survive that while it draws.
        tidies = gc.isenabled()
        gc.disable()
        try:
            t = time.monotonic() - self._began
            spark = max(0.0, math.sin(t * 5)) if self.state == "thinking" and not self._still else self._loud
            paint(p, QRectF(self.rect()), self._pose, self._loud if self.state == "speaking" else 0.0, self.blink(), self.muted, self._waves,
                  grey=self.state == "asleep", spark=spark)
        finally:
            p.end()
            if tidies:
                gc.enable()
