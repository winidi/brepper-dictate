"""What a person sees of a live session (live_session.py), and how it is
joined to the main window.

    Live           starts and ends the session, hands questions and tasks to
                   the answer windows and tells the sign what goes on
    Pill           the sign at the screen's edge: there as long as the session
                   runs. A click pauses it (the microphone is closed), a right
                   click ends it, dragging moves it. Above it the words just
                   heard, what they were taken for, and a button to change that
    LiveSettings   its part of a settings page
    NotesDialog    the notes that were kept while Recall was off

The sign cannot be switched off: who opens a microphone for longer than a
key is held owes that to everybody in the room.
"""
import threading
import time

from PyQt6.QtCore import QObject, QPoint, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter, QPen
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
                             QVBoxLayout, QWidget)

import core
import live_around
import live_desk
import live_notes
import live_sense
import live_session
import speech_out
import theme
from i18n import tr

CARD_S, OPEN_CARD_S, FAIL_CARD_S = 6.0, 12.0, 9.0      # how long a sentence stays: done, nobody was sure, did not work
WIDEST = 380
KEY_AGAIN_S = 0.6               # a key held down repeats: one press all the same
WATCH_MS = 300
MODEL_AGAIN_S = 60.0


def state_text(state, always=False, silent=False, itself=False, call="") -> str:
    """itself: it decides itself what is for it (and there is a model for that). call: but not now, this program uses the microphone."""
    if silent and state in ("listening", "hearing"):
        return tr("The microphone gives no sound")
    waits = tr("Call: waits for \"Brepper\"") if itself and call else tr("Listens for commands") if itself else tr("Waits for \"Brepper\"")
    return {"starting": tr("Starting …"), "listening": waits if always else tr("Listening"), "hearing": tr("Listening"),
            "thinking": tr("Understanding …"), "doing": tr("Working …"), "speaking": tr("Speaking"), "paused": tr("Paused, microphone off"),
            "held": tr("You are dictating"), "off": tr("Ended, microphone off")}.get(state, "")


def taken_for(entry) -> str:
    """"→ Note": what a sentence was taken for."""
    kind, deed = entry.heard.kind, entry.deed
    if entry.undone:
        return tr("Taken back")
    if not entry.heard.sure:
        return tr("Not sure what this is for")
    if kind == "write" and deed is not None and deed.ok:
        return tr("→ written")
    if kind == "note" and deed is not None and deed.ok:
        return "→"                          # "→ Noted."
    return {"write": tr("→ Text"), "note": tr("→ Note"), "command": tr("→ Command"), "do": tr("→ Task"), "ask": tr("→ Question"),
            "past": tr("→ Recall"), "stop": tr("→ Stop"), "yes": tr("→ Yes"), "no": tr("→ No"), "name": tr("Yes?"),
            "dictation": tr("→ Dictation"), "other": tr("→ not for me"), "end": tr("→ Ended")}.get(kind, "")


def buttons_for(entry) -> list:
    """What can be done about a sentence with one click: (words, what), at most three."""
    kind, deed = entry.heard.kind, entry.deed
    note, write, do = (tr("As a note"), "note"), (tr("Write it"), "write"), (tr("Do it"), "do")
    if deed is not None and deed.asks:
        return [(tr("Yes"), "yes"), (tr("No"), "no")]
    if deed is not None and entry.heard.guessed and not entry.undone:       # nobody said the name: this one word takes it back and makes it stricter
        return [(tr("Stop"), "stop")] * deed.running + [(tr("Not for you"), "none")]
    if deed is not None and deed.running:
        return [(tr("Stop"), "stop")]
    if kind not in ("write", "note", "command", "do", "ask", "past", "other"):
        return []
    if entry.undone:
        return [b for b in (write, note, do) if b[1] != kind][:2]
    if not entry.heard.sure or kind == "other":
        return [write, note, do]
    if deed is None:
        return []
    out = [(tr("Undo"), "undo")] if deed.undo is not None else []
    if kind == "write":
        out.append(note)
    elif kind == "note":
        out.append(write)
    elif not deed.ok:
        out.append(note)
    return out


def _font(size, weight=QFont.Weight.DemiBold, heading=True) -> QFont:
    f = QFont(theme.heading_family() or QFont().family()) if heading else QFont()
    f.setPixelSize(size)
    f.setWeight(weight)
    return f


class _Sign(QWidget):
    """Four small bars: they follow the voice while somebody speaks, a wave
    runs through them while Brepper works, two grey strokes are a pause."""
    CALM = ("listening", "paused", "held", "off")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(26, 18)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.state, self.level, self.bad = "listening", (lambda: 0.0), False
        self._heights = [0.25] * 4
        self._timer = QTimer(self)
        self._timer.setInterval(60)
        self._timer.timeout.connect(self._tick)

    def show_state(self, state, bad=False):
        self.state, self.bad = state, bad
        if state in self.CALM or not self.isVisible():
            self._timer.stop()
            self._heights = [0.25, 0.45, 0.45, 0.25]
        else:
            self._timer.start()
        self.update()

    def hideEvent(self, _event):
        self._timer.stop()

    def _tick(self):
        t = time.monotonic()
        if self.state in ("hearing", "speaking"):
            level = min(1.0, self.level() * 4) if self.state == "hearing" else 0.6
            want = [0.2 + level * w * (0.7 + 0.3 * abs(((t * 3 + i * 0.37) % 2) - 1)) for i, w in enumerate((0.55, 0.8, 0.75, 0.5))]
            self._heights = [h + (w - h) * 0.5 for h, w in zip(self._heights, want)]
        else:
            self._heights = [0.25 + 0.5 * max(0.0, 1 - abs((t * 2.2) % 2.4 - 0.4 * i - 0.4) * 1.6) for i in range(4)]
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        open_ = self.state not in ("paused", "off", "starting")
        p.setBrush(QColor(theme.WARN if self.bad else theme.SIGNAL if open_ and self.state != "held" else theme.TEXT_FAINT))
        h = self.height()
        if self.state == "off":
            p.drawEllipse(QRectF(self.width() / 2 - 3.5, h / 2 - 3.5, 7, 7))
        elif self.state == "paused":
            for x in (8, 15):
                p.drawRoundedRect(QRectF(x, 3, 3.5, h - 6), 1.5, 1.5)
        else:
            for i, share in enumerate(self._heights):
                tall = max(4.0, share * h)
                p.drawRoundedRect(QRectF(1 + i * 6.5, (h - tall) / 2, 3.5, tall), 1.75, 1.75)
        p.end()


class Pill(QWidget):
    """The sign. Never takes the focus: the words go where the person writes."""
    clicked = pyqtSignal()
    ended = pyqtSignal()
    chosen = pyqtSignal(str)            # a button of the card: undo, note, write, do, yes, no, stop
    moved = pyqtSignal(int, int)
    BAR, MARGIN = 38, 18

    def __init__(self):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.state, self.always, self.silent, self.entry = "off", False, False, None
        self._at = None                 # the upper left corner of the bar on the screen, once it was placed
        self._grab = None
        self._dragged = False
        sp = theme.SPACE
        self.sign = _Sign(self)
        self.label = QLabel(self)
        self.label.setFont(_font(theme.TYPE["body"]))
        self.label.setStyleSheet(f"color: {theme.TEXT}; background: transparent;")
        self.close_btn = QPushButton("×", self)
        self.close_btn.setToolTip(tr("End the session (or right-click)"))
        self.close_btn.setAccessibleName(tr("End the session"))
        self.close_btn.setFixedSize(24, 24)
        self.close_btn.setStyleSheet(f"QPushButton {{ border: none; background: transparent; color: {theme.TEXT_MUTED}; padding: 0;"
                                     f" min-height: 0; font-size: 17px; }} QPushButton:hover {{ color: {theme.TEXT}; }}")
        self.close_btn.clicked.connect(self.ended.emit)
        self.bar = QWidget(self)
        row = QHBoxLayout(self.bar)
        row.setContentsMargins(sp["m"], 0, sp["s"], 0)
        row.setSpacing(sp["s"])
        row.addWidget(self.sign)
        row.addWidget(self.label)
        row.addWidget(self.close_btn)
        self.bar.setFixedHeight(self.BAR)
        self.card = QWidget(self)
        box = QVBoxLayout(self.card)
        box.setContentsMargins(sp["l"], sp["m"], sp["l"], sp["m"])
        box.setSpacing(sp["xs"])
        self.words = QLabel(self.card)
        self.words.setTextFormat(Qt.TextFormat.PlainText)
        self.words.setWordWrap(True)
        self.words.setStyleSheet(f"color: {theme.TEXT}; background: transparent; font-size: {theme.TYPE['body']}px;")
        self.what = QLabel(self.card)
        self.what.setTextFormat(Qt.TextFormat.PlainText)
        self.what.setWordWrap(True)
        self.what.setFont(_font(theme.TYPE["body"]))
        self.row = QHBoxLayout()
        self.row.setContentsMargins(0, sp["xs"], 0, 0)
        self.row.setSpacing(sp["s"])
        box.addWidget(self.words)
        box.addWidget(self.what)
        box.addLayout(self.row)
        self.card.hide()
        self.buttons = []
        for w in (self, self.bar, self.card):
            w.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.close_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._card_over)
        self._gone = QTimer(self)
        self._gone.setSingleShot(True)
        self._gone.timeout.connect(self.hide)

    # ------------------------------------------------------------------ what it says
    def show_state(self, state, always=False, silent=False, text="", itself=False, call=""):
        """text: said instead of the state's own words (why it ended)."""
        self.state, self.always, self.silent = state, always, silent
        self.label.setText(text or state_text(state, always, silent, itself, call))
        self.setToolTip(tr("Click: pause. Right click: end. Drag: move.") if state not in ("paused", "off") else
                        tr("Click: go on. Right click: end.") if state == "paused" else "")
        if itself and call and state == "listening":
            self.setToolTip(tr("{name} uses the microphone. Until it is done, only what is said with the name \"Brepper\" counts.",
                               name=tr("Another program") if call == live_around.UNKNOWN else call) + "\n" + self.toolTip())
        self._gone.stop()
        self.close_btn.setVisible(state != "off")
        self.bar.layout().setContentsMargins(theme.SPACE["m"], 0, theme.SPACE["l"] if state == "off" else theme.SPACE["s"], 0)
        if state == "off":
            self._hide_card()
        self._fit()
        if not self.isVisible():
            self.show()
        self.sign.show_state(state, silent)
        if state == "off":
            self._gone.start(6000 if text else 1500)

    def show_entry(self, entry):
        """A sentence and what became of it; the same one again is brought up to date."""
        self.entry = entry
        deed = entry.deed
        offer = deed is not None and deed.offer             # its own words are the question
        words = "" if offer else " ".join(entry.heard.text.split())
        self.words.setText(self._short(words))
        self.words.setVisible(bool(words))
        kind = taken_for(entry)
        said = deed.text if deed is not None and not entry.undone else ""
        bad = deed is not None and not deed.ok
        self.what.setText(self._short(said) if offer else said if deed is not None and deed.asks else (" " if kind == "→" else " · ").join(x for x in (kind, said) if x))
        quiet = offer or entry.heard.kind == "other" or not entry.heard.sure or entry.undone
        colour = theme.ERROR if bad else theme.TEXT_MUTED if quiet else theme.SIGNAL
        self.what.setStyleSheet(f"color: {colour}; background: transparent;")
        self._buttons(buttons_for(entry))
        self.card.show()
        self._fit()
        self._timer.start(int(1000 * (self.seconds(entry) + 0.03 * max(0, len(words) + len(said) - 60))))

    @staticmethod
    def seconds(entry) -> float:
        deed = entry.deed
        if deed is not None and deed.offer:
            return live_session.OFFER_S
        if deed is not None and deed.asks:
            return live_desk.ASK_S
        if deed is not None and not deed.ok:
            return FAIL_CARD_S
        return OPEN_CARD_S if not entry.heard.sure else CARD_S

    def _short(self, text) -> str:
        """At most two lines, left out in the middle: the beginning says what it is, the end was said last."""
        m, room = QFontMetrics(self.words.font()), int((WIDEST - 2 * theme.SPACE["l"]) * 1.75)
        words = text.split(" ")
        first, last = words[:len(words) // 2], words[len(words) // 2:]
        short = text
        while m.horizontalAdvance(short) > room and len(first) + len(last) > 2:
            (first.pop() if len(" ".join(first)) > len(" ".join(last)) else last.pop(0))
            short = " ".join(first) + " … " + " ".join(last)
        return m.elidedText(short, Qt.TextElideMode.ElideMiddle, room)

    def _buttons(self, wanted):
        while self.row.count():
            w = self.row.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self.buttons = []
        for words, what in wanted:
            b = QPushButton(words, self.card)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(f"QPushButton {{ min-height: 0; padding: 4px 12px; border-radius: 13px; font-size: {theme.TYPE['caption']}px; }}")
            b.clicked.connect(lambda _=False, w=what: self._choose(w))
            self.row.addWidget(b)
            b.show()                        # in a card that is open already Qt shows it later, and until then it counts as no height
            self.buttons.append(b)
        self.row.addStretch(1)

    def _choose(self, what):
        self._timer.stop()
        self._hide_card()
        self.chosen.emit(what)

    def _card_over(self):
        if self.card.isVisible() and self.card.underMouse():
            self._timer.start(1500)             # somebody is about to click
            return
        self._hide_card()

    def _hide_card(self):
        self.card.hide()
        self.entry = None
        self._fit()

    # ------------------------------------------------------------------ where it is
    def place(self, x=None, y=None):
        """The corner of the bar; without one the lower left of the main screen, clear of the answer window's corner."""
        if x is None or y is None:
            self._at = None
        else:
            self._at = QPoint(int(x), int(y))
        self._fit()

    def _screen(self):
        return (QGuiApplication.screenAt(self._at) if self._at is not None else None) or QGuiApplication.primaryScreen()

    def _fit(self):
        """The bar stays where it is; the card opens above it, or below when it lies in the upper half."""
        g = self._screen().availableGeometry()
        self.bar.adjustSize()
        bw = max(self.bar.sizeHint().width(), 120)
        at = self._at if self._at is not None else QPoint(g.left() + self.MARGIN, g.bottom() - self.MARGIN - self.BAR)
        cw = ch = 0
        if not self.card.isHidden():
            inner = WIDEST - 2 * theme.SPACE["l"]
            for label in (self.words, self.what):
                label.setMaximumWidth(inner)
            want = max([QFontMetrics(x.font()).horizontalAdvance(x.text()) for x in (self.words, self.what) if not x.isHidden()] + [0])
            line = sum(b.sizeHint().width() + theme.SPACE["s"] for b in self.buttons)
            cw = min(WIDEST, max(want + 6, line, 180) + 2 * theme.SPACE["l"])
            self.card.setFixedWidth(cw)
            self.card.layout().invalidate()
            self.card.layout().activate()
            ch = self.card.layout().heightForWidth(cw) if self.card.layout().hasHeightForWidth() else self.card.sizeHint().height()
        gap = theme.SPACE["s"] if ch else 0
        w, h = max(bw, cw), self.BAR + gap + ch
        x = min(max(at.x(), g.left() + 2), g.right() - bw - 2)
        y = min(max(at.y(), g.top() + 2), g.bottom() - self.BAR - 2)
        left = min(x, g.right() - w - 2)
        above = y > g.center().y()
        self.bar.setGeometry(x - left, ch + gap if above else 0, bw, self.BAR)
        if ch:
            self.card.setGeometry(0 if x - left < w / 2 else w - cw, 0 if above else self.BAR + gap, cw, ch)
        self.setGeometry(left, y - (ch + gap if above else 0), w, h)
        self.update()

    def bar_rect(self) -> QRectF:
        return QRectF(self.bar.geometry())

    # ------------------------------------------------------------------ the mouse
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.RightButton:
            self.ended.emit()
        elif e.button() == Qt.MouseButton.LeftButton and self.bar.geometry().contains(e.position().toPoint()):
            self._grab = e.globalPosition().toPoint(), self.mapToGlobal(self.bar.pos())
            self._dragged = False

    def mouseMoveEvent(self, e):
        if self._grab is None:
            return
        start, corner = self._grab
        by = e.globalPosition().toPoint() - start
        if self._dragged or by.manhattanLength() > 5:
            self._dragged = True
            self._at = corner + by
            self._fit()

    def mouseReleaseEvent(self, e):
        if self._grab is None or e.button() != Qt.MouseButton.LeftButton:
            return
        self._grab = None
        if self._dragged:
            corner = self.mapToGlobal(self.bar.pos())
            self._at = corner
            self.moved.emit(corner.x(), corner.y())
        else:
            self.clicked.emit()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        open_ = self.state not in ("paused", "off", "starting")
        p.setPen(QPen(QColor(theme.WARN if self.silent and open_ else theme.SIGNAL if open_ else theme.LINE_STRONG), 1.2))
        p.setBrush(QColor(theme.INK))
        p.drawRoundedRect(self.bar_rect().adjusted(1, 1, -1, -1), self.BAR / 2 - 1, self.BAR / 2 - 1)
        if not self.card.isHidden():
            p.setPen(QPen(QColor(theme.LINE_STRONG), 1))
            p.setBrush(QColor(theme.SURFACE))
            p.drawRoundedRect(QRectF(self.card.geometry()).adjusted(1, 1, -1, -1), theme.RADIUS["panel"] - 2, theme.RADIUS["panel"] - 2)
        p.end()

    def sizeHint(self):
        return QSize(self.width(), self.height())


# ================================================================ the session and the main window
class Live(QObject):
    """program: the main window. From it: cfg, recorder.recording, assist,
    _answers, on_ask_bot(), _stop_turn() and what a question belongs to
    (context, _press_wid, _press_title, _answer_target)."""
    changed = pyqtSignal()                      # on, off, paused (the tray, the settings)
    _state_in = pyqtSignal(str)
    _entry_in = pyqtSignal(object)
    _started = pyqtSignal(bool, bool)
    _ask_in = pyqtSignal(str, str, object, object)
    _reply_in = pyqtSignal(object, str)
    _stop_in = pyqtSignal(object)

    def __init__(self, program, session=None, speaker=None, judge=None):
        super().__init__(program if isinstance(program, QObject) else None)
        self.program, self.cfg = program, program.cfg
        self.speaker = speaker or speech_out.Speaker(self.cfg)
        self.desk = live_desk.Desk(self.cfg, program.assist, lambda: program.recorder.recording, lambda: program._answers, self._ask,
                                   lambda w, text: self._reply_in.emit(w, text), lambda w: self._stop_in.emit(w), self.speaker)
        if judge is None:
            import live_judge
            judge = live_judge.Judge(self.cfg)
        self.judge = judge
        self.session = session or live_session.LiveSession(self.cfg, self.desk, judge=judge, sense=live_sense.Sense(judge, live_around.Around()))
        self.session.on_state, self.session.on_entry = self._state_in.emit, self._entry_in.emit
        self.speaker.on_begin = self.session._settle_state
        self.speaker.on_quiet = self.session.spoke
        self.speaker.heard = lambda: self.session.ear is not None and self.session.ear.piece is not None
        self.pill = None
        self._starting = False
        self._key_at = 0.0
        self._model_at, self._able = 0.0, False # decides itself: when a model was looked for last, and what the sign says of it
        self._rest = False                      # ended by hand: "always ready" does not come back by itself
        self._asking = None                     # the window whose question was told
        self._state_in.connect(self._on_state)
        self._entry_in.connect(self._on_entry)
        self._started.connect(self._on_started)
        self._ask_in.connect(self._on_ask)
        self._reply_in.connect(lambda w, text: w.said(text))
        self._stop_in.connect(program._stop_turn)
        self._watch = QTimer(self)
        self._watch.setInterval(WATCH_MS)
        self._watch.timeout.connect(self._look)

    # ------------------------------------------------------------------ on and off
    @property
    def on(self) -> bool:
        return self.session.on

    def _pill(self) -> Pill:
        if self.pill is None:
            self.pill = Pill()
            self.pill.clicked.connect(self.pause)
            self.pill.ended.connect(self.end)
            self.pill.chosen.connect(self._on_chosen)
            self.pill.moved.connect(self._on_moved)
            at = self.cfg.get("live_place")
            if isinstance(at, (list, tuple)) and len(at) == 2:
                self.pill.place(*at)
        return self.pill

    def start(self, always=False):
        """Opens the session; the model and the microphone take a moment, so not on the window's thread."""
        if self._starting:
            return
        self._starting, self._rest = True, False
        if not self.on:
            self._pill().show_state("starting", always)

        def work():
            ok = self.session.start(always, True) if always and self.wants_itself() else self.session.start(always)
            self._started.emit(ok, always)
            if ok:
                self.program.assist._warm({"pc_enabled": True})     # the list of programs, before the first sentence needs it
                self.judge.ready()              # and the model, which takes a second to find
        threading.Thread(target=work, name="live-start", daemon=True).start()

    def _on_started(self, ok, always):
        self._starting = False
        if not ok:
            self._pill().show_state("off", text=self.session.error)
            core.log.warning("live: %s", "not started")
        else:
            self._watch.start()
            self._tone(True)
        self.changed.emit()

    def end(self):
        """By hand: the pill, the tray, the key."""
        self._rest = True
        self.session.stop()

    def toggle(self):
        """The tray's entry and the key: a session begins or ends."""
        if self.on and not self.session.always:
            if self.wants_always():
                self.session.start(True, *[True] * self.wants_itself())         # back to waiting for the name
                self._on_state(self.session.state)
            else:
                self.end()
        else:
            self.start(False)                   # also out of "always ready": now everything counts

    def key(self):
        """The key of the session went down (it repeats while it is held)."""
        now, before = time.monotonic(), self._key_at
        self._key_at = now
        if now - before > KEY_AGAIN_S:
            self.toggle()

    def pause(self):
        if self.session.paused:
            threading.Thread(target=self.session.resume, name="live-resume", daemon=True).start()
        else:
            self.speaker.stop()
            self.session.pause()

    def apply(self):
        """The settings as they are now: "always ready" begins with Brepper and ends when it is switched off."""
        self.judge.forget()
        self.speaker.forget()
        if not self.cfg.get("live_enabled"):
            if self.on:
                self.end()
            return
        if self.wants_always():
            if not self.on and not self._rest or self.on and self.session.always and self.session.itself != self.wants_itself():
                self.start(True)
        elif self.on and self.session.always:
            self.end()

    def wants_always(self) -> bool:
        return bool(self.cfg.get("live_enabled") and self.cfg.get("live_always") and self.cfg.get("live_always_agreed"))

    def wants_itself(self) -> bool:
        return bool(self.cfg.get("live_itself") and self.cfg.get("live_itself_agreed") and live_around.able())

    def quit(self):
        """Brepper closes."""
        self._watch.stop()
        self.speaker.stop()
        self.session.stop("quit")
        if self.pill is not None:
            self.pill.hide()

    # ------------------------------------------------------------------ from the session (GUI thread)
    def _on_state(self, state):
        if state == "off":
            self._on_ended()
        else:
            s = self.session
            self._pill().show_state(state, s.always, s.silent, **({"itself": self._able, "call": s.call} if s.always and s.itself else {}))
        self.changed.emit()

    def _on_ended(self):
        why = self.session.ended
        text = {"idle": tr("Ended: nothing was said for {n} minutes", n=self.cfg.get("live_idle_min") or 0), "locked": tr("Ended: the computer is locked"),
                "error": self.session.error}.get(why, "")
        self._pill().show_state("off", text=text)
        self._asking = None
        if why != "quit":
            self._tone(False)
        if why == "quit" or not self.wants_always() or self._rest:
            self._watch.stop()                  # else _look() begins to wait for the name again

    def _tone(self, up):
        if self.cfg.get("live_sounds", True):
            self.speaker.tone(up)

    def _on_entry(self, entry):
        self._pill().show_entry(entry)
        deed = entry.deed
        if deed is None or deed.offer or entry.undone or not self.cfg.get("live_speak"):
            return
        if deed.text and (deed.asks or not deed.ok or entry.heard.kind in ("command", "note")):
            self.speaker.say(deed.text)

    def _look(self):
        """Every 0.3 s: has a window begun to ask, may "always ready" go on?"""
        if self.on:
            if self.session.always and self.session.itself:
                self._look_for_model()
            w = self.desk._window_asking()
            if w is not None and w is not self._asking:
                self.session.asked()
                self.speaker.say(str((w.open_question() or {}).get("title") or ""))
            self._asking = w
        elif self._starting or self._rest or not self.wants_always():
            self._watch.stop()
        elif not self.desk.locked() and self.session.ended != "error":
            self.start(True)

    def _look_for_model(self):
        """Decides itself: without a model only the name counts, and the sign says so. Looked for again every minute."""
        able, now = self.session.sense.able, time.monotonic()
        if able != self._able:
            self._able = able
            self._on_state(self.session.state)
        if not able and now - self._model_at > MODEL_AGAIN_S:
            self._model_at = now
            threading.Thread(target=self.judge.ready, name="live-model", daemon=True).start()

    def _on_chosen(self, what):
        if what == "undo":
            self.session.take_back()
        elif what in ("yes", "no"):
            self.session.reply(what == "yes")
        elif what == "stop":
            self.session.interrupt()
        else:
            self.session.change(what)

    def _on_moved(self, x, y):
        self.cfg["live_place"] = [x, y]
        core.save_config(self.cfg)

    # ------------------------------------------------------------------ questions and tasks
    def _ask(self, backend, text, where):
        """From the session's thread: the place is looked at here, then the window's thread takes over."""
        info = None
        try:
            import wm
            info = wm.get_backend().get_info(deep=True)
            w = where.window
            if w is not None and info.window_title != w.title:
                info = wm.WMInfo(app_name=w.exe, window_title=w.title, url=where.url)      # they have gone on to another window
        except Exception:  # noqa: BLE001 — then the question goes without its window
            core.log.exception("live: the window a question belongs to")
        self._ask_in.emit(backend, text, where, info)

    def _on_ask(self, backend, text, where, info):
        """One window for each kind in a session: the next question goes on in it."""
        import wm
        p = self.program
        win = next((w for w in reversed(p._answers) if getattr(w, "live", False) and not w.gone and w.backend == backend), None)
        hwnd = getattr(where.window, "hwnd", None)
        names = ("context", "context_image", "_press_wid", "_press_title", "_answer_target")
        before = {n: getattr(p, n, None) for n in names}
        there = list(p._answers)
        p.context, p.context_image = info or wm.WMInfo(), None
        p._press_wid, p._press_title, p._answer_target = hwnd, where.title, win
        if win is not None and hwnd:
            win.front = hwnd
        try:
            p.on_ask_bot(text, "", False, backend)
        except Exception as e:  # noqa: BLE001
            core.log.exception("live: asking")
            self.speaker.say(str(e) if isinstance(e, RuntimeError) else tr("That did not work."))
        finally:
            for n, value in before.items():
                setattr(p, n, value)
        new = next((w for w in p._answers if w not in there), None)
        if new is not None:
            new.live = True
            new.released.connect(lambda w=new: self._on_released(w))
            win = new
        if win is None or not win.busy():
            self.session.finished()             # nothing goes on: it was the answer to a question, or it failed

    def _on_released(self, win):
        """The answer is there, or the task is over."""
        self.session.finished()
        if win.gone or not self.on or not self.cfg.get("live_speak"):
            return
        text = win.text().strip()
        if getattr(win, "_state", "") == "error":
            self.speaker.say(tr("That did not work."))
        elif text:
            self.speaker.say(text)
        elif win.backend == "pc":
            self.speaker.say(tr("Done."))


# ================================================================ settings
LAW = "https://www.gesetze-im-internet.de/stgb/__201.html"


def always_text() -> str:
    return tr("The microphone is then open as long as Brepper runs, and a sign on the screen shows it. What is said without the name "
              "\"Brepper\" is gone again after fifteen seconds at the latest: not saved, not logged, not sent anywhere. Only \"stop\" while it works and your answer to a question "
              "of Brepper's count without it. But everybody in the room is heard. Tell them, "
              "or leave this off: listening in on what others say in private can be a crime (in Germany § 201 of the Criminal Code).")


def ask_always(parent=None) -> bool:
    """The question before "always ready" is switched on for the first time."""
    box = QMessageBox(QMessageBox.Icon.NoIcon, tr("Always ready"), tr("Shall Brepper listen for its name all the time?"), parent=parent)
    box.setInformativeText(always_text())
    yes = box.addButton(tr("Everybody here knows: switch it on"), QMessageBox.ButtonRole.AcceptRole)
    no = box.addButton(tr("Leave it off"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(no)
    box.setEscapeButton(no)
    theme.run_modal(box)
    return box.clickedButton() is yes


def itself_text() -> str:
    return tr("The microphone is open as long as Brepper runs, and the sign shows it, as with the name. Every sentence near it is turned into words on this "
              "computer. If one sounds like an order or a question to a computer, a model on this computer or in your own network judges that one "
              "sentence. Everything else is forgotten at once. While another program uses the microphone (a call), only the name counts.\n\n"
              "It will be wrong now and then: something said to somebody else, or on television, can open a page or a program. What changes, closes, "
              "writes or sends something waits for your yes, unless you spoke to it just before. When it was wrong, say \"No, that was not for you\": it takes it back where it can "
              "and is stricter for a while.\n\n"
              "Everybody in the room is heard. Tell them, or leave this off.")


def ask_itself(parent=None) -> bool:
    """The question before Brepper decides itself for the first time."""
    box = QMessageBox(QMessageBox.Icon.NoIcon, tr("Brepper decides itself"), tr("Shall Brepper also obey without hearing its name?"), parent=parent)
    box.setInformativeText(itself_text())
    yes = box.addButton(tr("Everybody here knows: switch it on"), QMessageBox.ButtonRole.AcceptRole)
    no = box.addButton(tr("Only with the name"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(no)
    box.setEscapeButton(no)
    theme.run_modal(box)
    return box.clickedButton() is yes


class NotesDialog(QDialog):
    """The notes in the file: a list and "Delete"."""

    def __init__(self, parent=None, store=None):
        super().__init__(parent)
        self.store = store or live_notes.Store()
        self.setWindowTitle(tr("Notes"))
        self.resize(560, 420)
        v = QVBoxLayout(self)
        self.list = QListWidget()
        self.list.setWordWrap(True)
        self.list.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        v.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.copy_btn, self.delete_btn, close = QPushButton(tr("Copy")), QPushButton(tr("Delete")), QPushButton(tr("Close"))
        self.copy_btn.clicked.connect(lambda: QGuiApplication.clipboard().setText("\n".join(self._chosen_texts())))
        self.delete_btn.clicked.connect(self.delete)
        close.clicked.connect(self.accept)
        row.addWidget(self.copy_btn)
        row.addWidget(self.delete_btn)
        row.addStretch(1)
        row.addWidget(close)
        v.addLayout(row)
        self.list.itemSelectionChanged.connect(self._able)
        self.fill()

    def fill(self):
        self.list.clear()
        for n in self.store.notes():
            place = n.get("url") or " · ".join(x for x in (n.get("app"), n.get("window")) if x)
            when = time.strftime("%d.%m.%Y %H:%M", time.localtime(n["at"] / 1000))
            item = QListWidgetItem(n["text"] + "\n" + " · ".join(x for x in (when, place) if x))
            item.setData(Qt.ItemDataRole.UserRole, n)
            self.list.addItem(item)
        self._able()

    def _able(self):
        for b in (self.copy_btn, self.delete_btn):
            b.setEnabled(bool(self.list.selectedItems()))

    def _chosen_texts(self):
        return [i.data(Qt.ItemDataRole.UserRole)["text"] for i in self.list.selectedItems()]

    def delete(self):
        for i in self.list.selectedItems():
            self.store.delete(i.data(Qt.ItemDataRole.UserRole)["id"])
        self.fill()


class _Rows:
    """Adds rows to a form in the middle: above the row of a widget, or at the end."""

    def __init__(self, form, before=None):
        self.form, self.rows = form, []
        self.at = form.getWidgetPosition(before)[0] if before is not None else -1

    def addRow(self, *row):
        if self.at < 0:
            self.form.addRow(*row)
        else:
            self.form.insertRow(self.at, *row)
            self.at += 1
        self.rows.append(row[-1])


class LiveSettings(QObject):
    """A part of a settings page: rows in the form (above the widget
    `before`), values() for saving. switched(dict): counts at once, as the
    page's other switches. While it is off, only the switch is there."""
    switched = pyqtSignal(dict)
    _voice_in = pyqtSignal(str)
    _voice_done = pyqtSignal(str)
    MINUTES = (2, 5, 10, 30)

    def __init__(self, form, cfg, note, section, live=None, parent=None, before=None):
        super().__init__(parent)
        self.cfg, self.live, self.form = cfg, live, form
        f = self._rows = _Rows(form, before)
        section(f, tr("Live session"))
        f.addRow(note(tr("Switch it on once and just talk. Brepper sorts by itself: what you dictate goes into the field, \"Note: …\" is "
                         "kept with the page you are on, a command is carried out, a question is answered. What is meant for somebody "
                         "else is left alone. Others in the room are heard too: tell them before you start it.")))
        self.on_box = QCheckBox(tr("Live session: start and end it in the tray menu or with a key"))
        self.on_box.setChecked(bool(cfg.get("live_enabled")))
        self.on_box.clicked.connect(self._on_clicked)
        f.addRow("", self.on_box)
        always = len(f.rows)                    # so many rows are there also while it is off
        self.key_box = QComboBox()
        self.key_box.addItem(tr("None"), "")
        for name in core.KEY_MAP:           # keys that do nothing else; not the ones already taken
            if not (any(m in name for m in ("ctrl", "shift", "alt", "cmd", "super")) or not core.IS_LINUX and name in core.EVDEV_ONLY_KEYS
                    or name in [cfg.get(k) for k in ("key", "do_key", "paste_last_key", "copy_last_key")]):
                self.key_box.addItem(name.upper().replace("_", " "), name)
        self.key_box.setCurrentIndex(max(self.key_box.findData(cfg.get("live_key") or ""), 0))
        f.addRow(tr("Key for it:"), self.key_box)
        self.idle_box = QComboBox()
        for n in self.MINUTES:
            self.idle_box.addItem(tr("after {n} minutes without a word", n=n), n)
        self.idle_box.setCurrentIndex(max(self.idle_box.findData(int(cfg.get("live_idle_min") or 5)), 0))
        f.addRow(tr("Ends by itself:"), self.idle_box)
        self.always_box = QCheckBox(tr("Always ready: listens for its name, \"Brepper, …\""))
        self.always_box.setChecked(bool(cfg.get("live_always") and cfg.get("live_always_agreed")))
        self.always_box.clicked.connect(self._always_clicked)
        f.addRow("", self.always_box)
        self.how_box = QComboBox()
        self.how_box.addItem(tr("What is said with the name: \"Brepper, …\""), False)
        self.how_box.addItem(tr("Brepper decides itself, also without the name (being tried out)"), True)
        self.how_box.setCurrentIndex(int(bool(cfg.get("live_itself") and cfg.get("live_itself_agreed"))))
        self.how_box.activated.connect(self._how_chosen)
        f.addRow(tr("What counts:"), self.how_box)
        self.always_note = note(always_text())
        f.addRow("", self.always_note)
        self.speak_box = QCheckBox(tr("Say results aloud, in one or two sentences"))
        self.speak_box.setChecked(bool(cfg.get("live_speak")))
        self.speak_box.clicked.connect(lambda _=False: self._able())
        f.addRow("", self.speak_box)
        self.voice_box = QComboBox()
        self.fetch_btn = QPushButton()
        self.fetch_btn.clicked.connect(self._fetch)
        voice = self.voice_row = QWidget()
        row = QHBoxLayout(voice)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.voice_box, 1)
        row.addWidget(self.fetch_btn)
        f.addRow(tr("Voice:"), voice)
        self.voice_note = note("")
        self.voice_note.setTextFormat(Qt.TextFormat.RichText)
        self.voice_note.setOpenExternalLinks(True)
        f.addRow("", self.voice_note)
        self.headset_box = QCheckBox(tr("I wear a headset: I can also speak while Brepper speaks"))
        self.headset_box.setChecked(bool(cfg.get("live_headset")))
        f.addRow("", self.headset_box)
        self.notes_btn = QPushButton()
        self.notes_btn.clicked.connect(self._notes)
        wrap = self.notes_row = QWidget()
        row = QHBoxLayout(wrap)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.notes_btn)
        row.addStretch(1)
        f.addRow("", wrap)
        self._more = f.rows[always:]
        self._voice_in.connect(self._voice_text)
        self._voice_done.connect(self._fetched)
        self._voices()
        self._able()

    def values(self) -> dict:
        return {"live_enabled": self.on_box.isChecked(), "live_key": self.key_box.currentData() or "",
                "live_idle_min": int(self.idle_box.currentData()), "live_always": self.always_box.isChecked(),
                "live_always_agreed": bool(self.cfg.get("live_always_agreed")), "live_itself": bool(self.how_box.currentData()),
                "live_itself_agreed": bool(self.cfg.get("live_itself_agreed")), "live_speak": self.speak_box.isChecked(),
                "live_voice": self.voice_box.currentData() or "", "live_headset": self.headset_box.isChecked()}

    def _able(self):
        on, speaks = self.on_box.isChecked(), self.speak_box.isChecked()
        n = len(live_notes.Store().notes())
        for w in self._more:
            self.form.setRowVisible(w, on and (speaks or w not in (self.voice_row, self.voice_note, self.headset_box)) and (n > 0 or w is not self.notes_row)
                                    and (w is not self.how_box or self.always_box.isChecked() and live_around.able()))
        self.always_note.setText(itself_text() if self.always_box.isChecked() and self.how_box.currentData() and live_around.able() else always_text())
        self.voice_box.setEnabled(self.voice_box.count() > 1)
        self.fetch_btn.setVisible(not speech_out.super_installed())
        self.fetch_btn.setEnabled(True)
        self.notes_btn.setText(tr("Notes ({n}) …", n=n))

    def _on_clicked(self, on):
        self._able()
        self.cfg["live_enabled"] = bool(on)
        self.switched.emit({"live_enabled": bool(on)})

    def _always_clicked(self, on):
        if on and not self.cfg.get("live_always_agreed"):
            if not ask_always(self.always_box.window()):
                self.always_box.setChecked(False)
                return
            self.cfg["live_always_agreed"] = True
        self.cfg["live_always"] = bool(on)
        self._able()
        self.switched.emit({"live_always": bool(on), "live_always_agreed": bool(self.cfg.get("live_always_agreed"))})

    def _how_chosen(self, _index):
        itself = bool(self.how_box.currentData())
        if itself and not self.cfg.get("live_itself_agreed"):
            if not ask_itself(self.how_box.window()):
                self.how_box.setCurrentIndex(0)
                return
            self.cfg["live_itself_agreed"] = True
        if itself == bool(self.cfg.get("live_itself")):
            return
        self.cfg["live_itself"] = itself
        self._able()
        self.switched.emit({"live_itself": itself, "live_itself_agreed": bool(self.cfg.get("live_itself_agreed"))})

    # ------------------------------------------------------------------ the voice
    def _voices(self):
        self.voice_box.clear()
        every = speech_out.voices()
        self.voice_box.addItem(tr("fitting the language") if every else tr("no voice on this computer yet"), "")
        for id_, name, _lang in every:
            self.voice_box.addItem(name, id_)
        self.voice_box.setCurrentIndex(max(self.voice_box.findData(self.cfg.get("live_voice") or ""), 0))
        self.fetch_btn.setText(tr("Download another voice ({mb} MB)", mb=round(speech_out.SUPER["bytes"] / 1e6)))
        self._voice_text("")

    def _voice_text(self, text):
        if not text:
            link = "https://huggingface.co/Supertone/supertonic-3/raw/main/LICENSE"
            text = tr("Windows brings voices for its own language. Supertonic 3 speaks German and English, also on this computer. Its "
                      "<a href=\"{link}\">licence</a> forbids harmful uses and asks you to say that the speech is made by a machine.", link=link)
        self.voice_note.setText(text)

    def _fetch(self):
        self.fetch_btn.setEnabled(False)

        def work():
            try:
                speech_out.download_super(self._voice_in.emit)
                self._voice_done.emit("")
            except Exception as e:  # noqa: BLE001 — said beside the button
                core.log.warning("voice: download failed (%s)", type(e).__name__)
                self._voice_done.emit(str(e) if isinstance(e, RuntimeError) else tr("That did not work."))
        threading.Thread(target=work, name="voice-download", daemon=True).start()

    def _fetched(self, error):
        self._voices()
        if error:
            self._voice_text(error)
        if self.live is not None:
            self.live.speaker.forget()
        self._able()

    def _notes(self):
        NotesDialog(self.notes_btn.window()).exec()
        self._able()

