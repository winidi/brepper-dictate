"""Text on the screen without a window around it, for "Do it" (doer.py):
the step it is on as a line beside the window it works in, and what came of
it (an answer, what was done) beside the pointer. Light letters with a dark
halo and a soft shadow keep it readable over any page; no box, no frame, no
buttons. The caption never takes a
click; the result is copied by a click on it and goes away by itself after
the time it takes to read (longer while the pointer rests on it)."""
from PyQt6.QtCore import QPoint, QPointF, QRect, Qt, QTimer
from PyQt6.QtGui import (QColor, QCursor, QFont, QFontMetrics, QGuiApplication, QPainter, QPainterPath, QPen,
                         QTextLayout, QTextOption)
from PyQt6.QtWidgets import QApplication, QGraphicsDropShadowEffect, QWidget

import core
import theme
from i18n import tr

PAD = 22               # room for the shadow around the letters
MAX_W = 560            # a result wraps at this width
OFFSET = (20, 18)      # from the pointer to the result's top left
GAP = 8                # between the window and the caption beside it
READ_S = (6.0, 60.0)   # a result stays at least / at most this long ...
PER_CHAR_S = 0.06      # ... and this long per character in between


def _flags(clicks: bool):
    flags = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
             | Qt.WindowType.WindowDoesNotAcceptFocus)
    if not clicks:
        flags |= Qt.WindowType.WindowTransparentForInput
    if core.IS_LINUX:
        flags |= Qt.WindowType.X11BypassWindowManagerHint
    return flags


class FloatingText(QWidget):
    """caption: one line, never in the way of a click; else a result."""

    def __init__(self, caption: bool):
        super().__init__(None, _flags(clicks=not caption))
        self.caption = caption
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        if caption:
            self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(26)
        shadow.setOffset(0, 1)
        shadow.setColor(QColor(0, 0, 0, 255))
        self.setGraphicsEffect(shadow)
        self.text = ""
        self.note = ""               # a result: the small line under it
        self.copied = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._maybe_hide)

    def _font(self, small=False):
        font = QFont(theme.heading_family() or QFont().family())
        font.setPixelSize(theme.TYPE["caption"] + 1 if small else theme.TYPE["lead"] if self.caption else 19)
        font.setWeight(QFont.Weight.Medium)
        return font

    def _lines(self, text, font, width):
        """The text broken into lines no wider than width: (x, baseline y, line text) each, and the height."""
        layout = QTextLayout(text, font)
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapMode.WordWrap)
        layout.setTextOption(option)
        lines, y, widest = [], 0.0, 0.0
        leading = QFontMetrics(font).leading() + 3
        layout.beginLayout()
        while True:
            line = layout.createLine()
            if not line.isValid():
                break
            line.setLineWidth(width)
            line.setPosition(QPointF(0, y))
            part = text[line.textStart():line.textStart() + line.textLength()].rstrip()
            lines.append((0.0, y + line.ascent(), part))
            widest = max(widest, line.naturalTextWidth())
            y += line.height() + leading
        layout.endLayout()
        return lines, widest, max(0.0, y - leading)

    def _size(self):
        font = self._font()
        if self.caption:
            width = min(QFontMetrics(font).horizontalAdvance(self.text) + 6, 900)
            return int(width) + 2 * PAD, QFontMetrics(font).height() + 2 * PAD - 12
        _, widest, height = self._lines(self.text, font, MAX_W)
        note = QFontMetrics(self._font(small=True)).height() + 8
        return int(max(widest, 160)) + 2 * PAD, int(height) + 2 * PAD + note

    def show_caption(self, text: str, area: QRect):
        """The step beside area (the window it works in, screen pixels):
        under it, else over it, else inside its bottom left corner."""
        self.text = " ".join(text.split())
        w, h = self._size()
        screen = QGuiApplication.screenAt(area.center()) or QGuiApplication.primaryScreen()
        g = screen.geometry()
        x = max(g.left(), min(area.left(), g.right() - w))
        if area.bottom() + GAP + h <= g.bottom():
            y = area.bottom() + GAP
        elif area.top() - GAP - h >= g.top():
            y = area.top() - GAP - h
        else:
            y = area.bottom() - h - GAP
            x = area.left() + GAP
        self.setGeometry(x, y, w, h)
        self.show()
        self.raise_()
        self.update()

    def show_result(self, text: str, anchor: QPoint | None = None):
        """What came of the task, beside the pointer, until read."""
        self.text = text.strip()
        self.copied = False
        self.note = tr("Do it · click to copy")
        w, h = self._size()
        anchor = anchor or QCursor.pos()
        screen = QGuiApplication.screenAt(anchor) or QGuiApplication.primaryScreen()
        g = screen.availableGeometry()
        x, y = anchor.x() + OFFSET[0], anchor.y() + OFFSET[1]
        if x + w > g.right():
            x = anchor.x() - OFFSET[0] - w
        if y + h > g.bottom():
            y = anchor.y() - OFFSET[1] - h
        self.setGeometry(max(x, g.left()), max(y, g.top()), w, h)
        self.show()
        self.raise_()
        self.update()
        self._timer.start(int(1000 * min(READ_S[1], max(READ_S[0], PER_CHAR_S * len(self.text)))))

    def _maybe_hide(self):
        if self.underMouse():
            self._timer.start(1500)          # still being read
            return
        self.hide()

    def mousePressEvent(self, event):
        if self.caption:
            return
        if self.copied:
            self.hide()
            return
        QApplication.clipboard().setText(self.text)
        self.copied = True
        self.note = tr("Copied. Click again to close.")
        self.update()
        self._timer.start(2500)

    def _draw(self, p, x, y, text, font, ink):
        """Letters with a dark halo: readable on white and on black."""
        path = QPainterPath()
        path.addText(QPointF(x, y), font, text)
        halo = QPen(QColor(8, 10, 16, 150), 1.8)
        halo.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.strokePath(path, halo)
        p.fillPath(path, ink)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = self._font()
        if self.caption:
            text = QFontMetrics(font).elidedText(self.text, Qt.TextElideMode.ElideRight, self.width() - 2 * PAD)
            self._draw(p, PAD, PAD - 6 + QFontMetrics(font).ascent(), text, font, QColor(theme.TEXT))
            p.end()
            return
        lines, _, height = self._lines(self.text, font, MAX_W)
        for x, y, part in lines:
            self._draw(p, PAD + x, PAD + y, part, font, QColor("#FFFFFF"))
        small = self._font(small=True)
        self._draw(p, PAD, PAD + height + 8 + QFontMetrics(small).ascent(), self.note, small,
                   QColor(theme.SIGNAL if self.copied else theme.TEXT_MUTED))
        p.end()
