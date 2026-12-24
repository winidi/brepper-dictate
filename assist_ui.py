"""Recall and "Do it" in Brepper's windows (docs/recall-and-pc.md).

    Assist       what the main window holds: starts and stops the service
                 (assist_service.py) as the settings say, makes the clients the
                 answer window streams, runs instant commands, opens a page at
                 the passage
    AssistPage   Settings > Recall & Do it
    Flash        a short word at the pointer after an instant command

Both parts are optional and off at first. Nothing of them is imported or
started before one is switched on.
"""
import contextlib
import html
import json
import re
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from PyQt6.QtCore import QMimeData, QObject, QPoint, QRectF, QSize, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import (QColor, QCursor, QDesktopServices, QFont, QFontMetrics, QGuiApplication, QImage, QPainter, QPainterPath, QPen,
                         QTextCharFormat, QTextCursor)
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                             QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QMessageBox,
                             QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem, QTextBrowser, QToolButton,
                             QVBoxLayout, QWidget)

import answer
import bot
import cards
import cloud_ui
import core
import do_settings
import face
import i18n
import pc_place
import pie
import theme
from i18n import tr
from recall_ui import PageText, RecallPage  # noqa: F401 (the history window takes it from here)

BACKENDS = ("recall", "pc")
EXTENSIONS_PAGE = "chrome://extensions"        # Brave and Edge open their own page for it
KEEP_DAYS = (-1, 365, 90, 30, 7)
FLASH_MS, FLASH_BAD_MS = 1800, 5000
CODE_STAYS_MS = 120_000         # the code for the browser extension leaves the clipboard after this
SLOW_S = 1.2                    # an instant command that takes longer says so
UNDO_S = 60                     # so long "undo" means the last instant command


def on(cfg) -> bool:
    """Is one of the two parts switched on?"""
    return bool(cfg.get("recall_enabled") or cfg.get("pc_enabled"))


def error_text(e) -> str:
    """What the answer window says when a turn of Recall or "Do it" failed."""
    text = str(e).strip()
    if isinstance(e, RuntimeError) and text:
        return text                               # written for the person
    import requests
    if isinstance(e, requests.RequestException):
        return tr("The local model stopped answering. Is its server still running?")
    return tr("That did not work ({err}).", err=text[:160] or type(e).__name__)


class Assist(QObject):
    """The two parts for the main window. GUI thread, except where a method
    says otherwise."""
    changed = pyqtSignal()                        # the service's status changed; from any thread
    _said = pyqtSignal(str, bool, object, bool)
    _asked = pyqtSignal(object)
    _shown = pyqtSignal(object, object)           # the answer window, recall_show.Shown or an exception
    _covered = pyqtSignal(object, object)         # the answer window, the rectangle it is in the way of

    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.cfg = cfg                            # the main window's own dict: changes show here at once
        self.service = None
        self.error = ""
        self._lock = threading.Lock()             # one apply after the other
        self._wanted = 0
        self._flash = self._choose = None
        self._undo = None, 0.0          # takes back the last instant command, and when it was done
        self._texts = []                          # open PageText windows
        self._speaker = self._said_for = None     # reads answers aloud (speak), and the window it does it for
        self._said.connect(self._on_said)
        self._asked.connect(self._on_asked)
        self._shown.connect(self._on_shown)
        self._covered.connect(self._on_covered)

    # ------------------------------------------------------------------ the service
    def apply(self, wait=False):
        """Start, stop or tell the service what the settings say now. In a
        thread: opening a large database takes a moment. wait: until done (tests)."""
        if self.service is None and not on(self.cfg):
            return
        self._wanted += 1
        t = threading.Thread(target=self._apply, args=(dict(self.cfg), self._wanted), name="assist-apply",
                             daemon=True)
        t.start()
        if wait:
            t.join(20)

    def _apply(self, cfg, serial):
        with self._lock:
            if serial != self._wanted:
                return                            # newer settings are waiting
            try:
                if self.service is None:
                    import assist_service
                    self.service = assist_service.AssistService(cfg)
                    self.service.on_change = self._service_changed
                self.service.apply(cfg)
                self.error = ""
            except Exception as e:  # noqa: BLE001 — Brepper itself must go on
                core.log.exception("recall/pc: the service did not start")
                self.error = str(e)
        self._warm(cfg)
        with contextlib.suppress(RuntimeError):         # Brepper was closed meanwhile
            self.changed.emit()

    def _service_changed(self):
        """From the service's own thread. Not `self.changed.emit` handed over once: that points at the window's memory, also when
        the window is gone and the thread is not yet, and then the program crashes."""
        with contextlib.suppress(RuntimeError):         # Brepper was closed meanwhile
            self.changed.emit()

    @staticmethod
    def _warm(cfg):
        """The list of installed programs takes a second to read: before the first "Open …"."""
        if not cfg.get("pc_enabled"):
            return
        try:
            import pc_open
            getattr(pc_open, "warm", lambda: None)()
        except Exception:  # noqa: BLE001 — it is read at the first command then
            core.log.exception("pc: the list of programs")

    def stop(self):
        used = sys.modules.get("pc_picture")
        if used is not None:                      # a hand somebody added (Dexter) goes with Brepper
            used.close()
        s, self.service = self.service, None
        if s is not None:
            s.on_change = None
            try:
                s.stop()
            except Exception:  # noqa: BLE001 — quitting goes on
                core.log.exception("recall/pc: stopping")

    def status(self) -> dict:
        s = self.service
        out = {}
        if s is not None:
            try:
                out = dict(s.status() or {})
            except Exception as e:  # noqa: BLE001 — a page that shows the status must not fall over
                core.log.exception("recall/pc: status")
                out = {"error": str(e)}
        if self.error and not out.get("error"):
            out["error"] = self.error
        return out

    @property
    def store(self):
        return getattr(self.service, "store", None)

    @property
    def bridge(self):
        return getattr(self.service, "bridge", None)

    # ------------------------------------------------------------------ the circle
    def client(self, backend, front=None, win=None):
        """The client for one turn in the answer window. Any thread. Raises
        RuntimeError with a sentence when the part is off."""
        entry = pie.RECALL_ID if backend == "recall" else pie.PC_ID
        if not self.cfg.get(pie.ASSIST_SWITCH[entry]):
            raise RuntimeError(tr("{part} is switched off. Switch it on under Settings > Recall & Do it.",
                                  part=pie.assist_entry(self.cfg, entry)["name"]))
        if self.service is None:
            self.apply(wait=True)
        if backend == "recall":
            if self.store is None:
                raise RuntimeError(self.status().get("error") or tr("Recall is still starting. Ask again in a moment."))
            import recall_agent
            return recall_agent.RecallClient(self.cfg, self.service, front=front)
        import pc_agent
        client = pc_agent.PcClient(self.cfg, self.service, front=front or 0)
        if win is not None:
            client.on_cover = lambda rect: self._covered.emit(win, rect)
            client.on_say = lambda words: self.speak_question(win, words)       # a step of a lesson: they look at the screen, not at the answer
        return client

    def get_ready(self, front=None):
        """"Do it" was picked, or its key is down, and the person still speaks: the model and the window in front
        are woken now, not after the last word. It comes back at once and shows nothing."""
        if not self.cfg.get("pc_enabled") or self.service is None:
            return
        try:
            if "pc_agent" in sys.modules:
                sys.modules["pc_agent"].warm(self.cfg, self.service, front or 0)
            else:                                       # the first time: loading it alone takes up to a second
                threading.Thread(target=self._load_and_warm, args=(front or 0,), name="pc-load", daemon=True).start()
        except Exception:  # noqa: BLE001 — the task itself does it then
            core.log.exception("pc: getting ready")

    def _load_and_warm(self, front):
        import pc_agent
        pc_agent.warm(self.cfg, self.service, front)

    # ------------------------------------------------------------------ reading the answer aloud
    def speak(self, win, client, question, error=""):
        """The answer is there: its first part is said, all of it when that was asked for ("lies mir das vor"). Any thread."""
        if not self.cfg.get("assist_speak") or win.gone or getattr(win, "live", False):     # a live session speaks for itself
            return
        import pc_agent
        whole = not error and pc_agent.ALL_ALOUD.search(question) is not None
        text = error or (win.text() if whole else getattr(client, "aloud", "") or win.lead())
        if text.strip() == tr("Stopped."):
            return
        if not whole and not error and self.cfg.get("assist_say") != "all" and not getattr(client, "worth_hearing", True):
            return                                      # they see it on the screen: "open the calculator" needs no "It is open"
        self._aloud(win, text, whole)

    def speak_question(self, win, title):
        """"Send this message?": the card with the question is on the screen, and nobody may be looking there. Any thread."""
        if self.cfg.get("assist_speak") and not win.gone and not getattr(win, "live", False):
            self._aloud(win, title)

    def speak_card(self, win, found):
        """An agent (Hermes) has something ready and waits for a yes: the email that is written, a thing to confirm. Any thread."""
        for card in found:
            if card.get("_done") or not any(isinstance(a, dict) and a.get("say") for a in card.get("actions") or []):
                continue
            if card.get("type") == "email_ready":
                to = card.get("to")
                to = ", ".join(str(t) for t in to) if isinstance(to, list) else str(to or "")
                return self.speak_question(win, tr("The email to {to} is ready. Shall it be sent?", to=to.split("@")[0].replace(".", " ")) if to else tr("The email is ready. Shall it be sent?"))
            if card.get("type") == "confirm":
                return self.speak_question(win, " ".join(str(card.get(k) or "") for k in ("title", "text"))[:240])

    def quiet(self, win=None) -> bool:
        """Stops reading aloud, at once (win: only what is said for that window). True when something was being said. Any thread."""
        if self._speaker is None or not self._speaker.busy or win is not None and win is not self._said_for:
            return False
        self._speaker.stop()
        return True

    def sound(self, win, what):
        """Pressed in the answer window: "read" all of it aloud, "quiet", or the sound of the computer "on"."""
        if what == "quiet":
            self.quiet(win)
        elif what == "read":
            self._aloud(win, win.text(), whole=True, asked=True)
        elif what == "on":
            import pc_windows
            now = pc_windows.volume("unmute")
            if now is not None and now < 10:
                pc_windows.volume(30, absolute=True)
            win.show_voice(True)

    def loudness(self) -> float:
        return self._speaker.level() if self._speaker is not None else 0.0

    def can_read(self) -> bool:
        import speech_out
        return speech_out.ready()

    def _aloud(self, win, text, whole=False, asked=False):
        """Says it for that window, which shows it. asked: they pressed the button, whatever the setting says."""
        before, self._said_for = self._said_for, win
        if before is not None and before is not win and not before.gone:
            before.show_voice(False)
        self._voice().say(text, whole=whole, always=asked)

    def _voice(self):
        if self._speaker is None:
            import speech_out
            self._speaker = speech_out.Speaker(self.cfg, wanted="assist_speak", voice="assist_voice", on_begin=self._voice_began, on_end=self._voice_over)
        return self._speaker

    def _voice_began(self):
        """A sentence begins (the thread of the voice). Can it be heard at all?"""
        win = self._said_for
        if win is None or win.gone:
            return
        import pc_windows
        now = pc_windows.volume()
        win.show_voice(True, muted=now is not None and now <= 0)

    def _voice_over(self):
        win = self._said_for
        if win is not None and not win.gone:
            win.show_voice(False)

    def other_voice(self):
        """Another voice was chosen or fetched."""
        if self._speaker is not None:
            self._speaker.forget()

    def keep_steps(self, client, said):
        """The steps of a task that is over, when the settings keep them. Worker thread."""
        if self.cfg.get("do_trace") and getattr(client, "steps", None):
            import pc_picture
            pc_picture.keep(client, said)

    def instant(self, text, front=None):
        """A command that needs no model ("louder", "open the calculator") is
        done at once: its pc_commands.Result, or None when the model has to
        look at it. Worker thread."""
        if not self.cfg.get("pc_enabled"):
            return None
        if self.service is None:
            self.apply(wait=True)
        import pc_agent
        import pc_commands
        undo, at = self._undo
        if undo is not None and time.monotonic() - at < UNDO_S and getattr(pc_commands.match(text), "name", "") == "undo":
            self._undo = None, 0.0              # "undo" right after a command takes that one back
            return undo()
        slow = threading.Timer(SLOW_S, self.say, (tr("One moment …"),))      # a program can take seconds to come up
        slow.daemon = True
        slow.start()
        try:
            return pc_agent.instant(self.cfg, self.service, text, front or 0)
        finally:
            slow.cancel()

    def say(self, text, ok=True, picture=None, tells=False):
        """A short word at the pointer, with a picture (QImage) when there is one; safe from any thread.
        tells: it is what they asked to hear."""
        self._said.emit(text, ok, picture, tells)

    def done(self, result):
        """What became of an instant command (pc_commands.Result): a word at
        the pointer, or buttons when it asks something first ("Close it
        anyway?") or several things fit. Safe from any thread."""
        if result is None or not result.text and not getattr(result, "ask", "") and not getattr(result, "choices", ()):       # a word for a lesson: it answers itself
            return
        self._undo = (getattr(result, "undo", None) if result.ok else None), time.monotonic()
        if (getattr(result, "ask", "") and result.go) or getattr(result, "choices", ()):
            self._asked.emit(result)
        else:
            self.say(result.text, result.ok, _picture_in(result), getattr(result, "tells", False))

    def _on_asked(self, result):
        if self._flash is not None:
            self._flash.hide()
        if self._choose is None:
            self._choose = Choose()
            self._choose.picked.connect(self._on_picked)
        if result.ask and result.go:
            self._choose.ask(result.ask, [(tr("Yes"), "", result.go)], tr("No"))
        else:
            self._choose.ask(result.text, [(c.name, c.detail, c.go) for c in result.choices[:6]], tr("None of these"))

    def _on_picked(self, go):
        def work():
            try:
                self.done(go())
            except Exception as e:  # noqa: BLE001 — said at the pointer
                core.log.exception("pc: what was picked")
                self.say(error_text(e), False)
        threading.Thread(target=work, name="pc-picked", daemon=True).start()

    def _on_said(self, text, ok, picture=None, tells=False):
        if self._flash is None:
            self._flash = Flash()
            self._flash.face.level = self.loudness
        self._flash.say(text, ok, picture)
        if self.cfg.get("assist_speak") and (tells or not ok or self.cfg.get("assist_say") == "all" and worth_saying(text, ok)):
            self._aloud(self._flash, text)

    def _on_covered(self, win, rect):
        """The answer window sits where "Do it" has to click: into a corner without it."""
        if win is None or getattr(win, "gone", False):
            return
        try:
            left, top, w, h = (int(v) for v in rect)
        except (TypeError, ValueError):
            return
        right, bottom = left + w, top + h
        g = (win.screen() or QGuiApplication.primaryScreen()).availableGeometry()
        left, top, right, bottom = logical_rect((left, top, right, bottom))
        w, h = win.width(), win.height()
        for x, y in ((g.right() - w, g.bottom() - h), (g.left(), g.bottom() - h), (g.right() - w, g.top()),
                     (g.left(), g.top())):
            if x + w <= left or x >= right or y + h <= top or y >= bottom:
                win.put_at(QPoint(int(x), int(y)))
                return

    # ------------------------------------------------------------------ the places Recall found
    def show_place(self, win, hit):
        """Open the page of a hit at its passage. The answer window goes to the corner first."""
        if win is not None:
            win.to_corner()
            win.show_note(tr("Opening the page …"))

        def work():
            try:
                import recall_show
                shown = recall_show.show(hit, self.bridge)
            except Exception as e:  # noqa: BLE001 — said in the window
                core.log.exception("recall: showing the place")
                shown = e
            self._shown.emit(win, shown)
        threading.Thread(target=work, name="recall-show", daemon=True).start()

    def _on_shown(self, win, shown):
        text, ok = shown_text(shown, self.bridge is not None and self.bridge.connected())
        if win is not None and not getattr(win, "gone", False):
            win.show_note(text)
        elif not ok:
            self.say(text, False)

    def read_here(self, hit):
        """The page's text as it was read, with the passage marked."""
        store = self.store
        if store is None:
            self.say(tr("Recall is switched off."), False)
            return
        w = PageText(self, store, hit)
        self._texts.append(w)
        w.destroyed.connect(lambda _=None, w=w: self._texts.remove(w) if w in self._texts else None)
        w.show()
        w.raise_()
        w.activateWindow()


def shown_text(shown, connected=True) -> tuple:
    """What became of "Show the place", in a sentence (recall_show's own), and
    whether it worked. connected: a browser with the extension is there."""
    if isinstance(shown, Exception):
        return tr("The page could not be opened ({err}).", err=str(shown)[:160] or type(shown).__name__), False
    how, text = getattr(shown, "how", ""), getattr(shown, "text", "")
    if how == "gone":
        return tr("The page is open, but this text is no longer on it. \"Read here\" shows it as you read it."), True
    if how == "opened" and not connected:
        return (text or tr("The page is open in the browser.")) + " " + tr(
            "With the Brepper extension connected, the passage would be marked too."), True
    return text or tr("The page could not be opened."), how in ("exact", "close", "blocked", "opened")


def _picture_in(result):
    """The picture a command took (pc_shot.py), as a QImage; None without one."""
    data = getattr(getattr(result, "picture", None), "png", b"")
    return QImage.fromData(data) if data else None


# ---------------------------------------------------------------------- a word at the pointer
def worth_saying(text, ok=True) -> bool:
    """Is that short message one to be read aloud: an answer, something that went wrong? "Louder" and "Spotify opened" one hears and sees."""
    return not ok or len(text.split()) > 3 or re.search(r"\d", text) is not None and not re.search(r"(?i)volume|lautstärke", text)


def key_label(key) -> str:
    """A key by the name that stands on it, in their language: "shift" -> "Umschalt"."""
    key = re.sub(r"_[lr]$", "", str(key or ""))
    known = {"ctrl": tr("Ctrl"), "shift": tr("Shift"), "alt": "Alt", "cmd": "Win" if core.IS_WINDOWS else "Cmd", "alt_gr": "AltGr", "space": tr("Space"), "caps_lock": tr("Caps Lock")}
    return known.get(key, key.replace("_", " ").title())


class Flash(QWidget):
    """What an instant command did, for a moment beside the pointer, with
    Brepper's face. Takes neither focus nor clicks."""
    PAD, HEIGHT, WIDEST, HEAD = 10, 44, 560, 36
    PICTURE, PICTURE_MS = (300, 180), 2600     # a screenshot that was just taken is shown below the words, so long more
    _voice_in = pyqtSignal(bool, bool)
    gone = False

    def __init__(self):
        flags = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                 | Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.WindowTransparentForInput)
        super().__init__(None, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.text, self.ok, self.picture = "", True, None
        self.face = face.Face(self.HEAD, self)
        self.face.move(self.PAD - 2, (self.HEIGHT - self.HEAD) // 2)
        self._voice_in.connect(self._on_voice)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def _font(self):
        font = QFont(theme.heading_family() or QFont().family())
        font.setPixelSize(theme.TYPE["body"] + 1)
        font.setWeight(QFont.Weight.DemiBold)
        return font

    def say(self, text, ok=True, picture=None):
        """picture: a QImage that belongs to it."""
        metrics = QFontMetrics(self._font())
        self.text = metrics.elidedText(" ".join(str(text).split()), Qt.TextElideMode.ElideRight, self.WIDEST)
        self.ok = ok
        width, height = metrics.horizontalAdvance(self.text) + 3 * self.PAD + self.HEAD + 6, self.HEIGHT
        self.picture = None
        if picture is not None and not picture.isNull():
            ratio = self.devicePixelRatioF()
            most = QSize(round(self.PICTURE[0] * ratio), round(self.PICTURE[1] * ratio))
            small = picture if picture.width() <= most.width() and picture.height() <= most.height() else \
                picture.scaled(most, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            small.setDevicePixelRatio(ratio)
            self.picture = small
            size = small.deviceIndependentSize()
            width, height = max(width, round(size.width()) + 2 * self.PAD + 4), height + round(size.height()) + self.PAD + 2
        self.resize(width, height)
        self.face.show_muted(False)
        self.face.show_state("happy" if ok else "sorry")
        beside_pointer(self)
        self.show()
        self.raise_()
        self.update()
        # Longer for a longer text: a time or a battery level is read, "Louder" is not.
        self._timer.start((FLASH_MS if ok else FLASH_BAD_MS) + 35 * max(len(self.text) - 24, 0) + (self.PICTURE_MS if self.picture is not None else 0))

    def show_voice(self, speaking, muted=False):
        """It is being read aloud, or no longer. Any thread."""
        self._voice_in.emit(bool(speaking), bool(muted))

    def _on_voice(self, speaking, muted):
        if not self.isVisible():
            return
        self.face.show_muted(muted)
        self.face.show_state("speaking" if speaking else "happy" if self.ok else "sorry")
        self._timer.start(20000 if speaking else 1200)      # stays while it speaks

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(QColor(theme.LINE_STRONG), 1))
        p.setBrush(QColor(theme.SURFACE))
        round_ = min(box.height(), self.HEIGHT - 2) / 2
        p.drawRoundedRect(box, round_, round_)
        p.setPen(QColor(theme.TEXT))
        p.setFont(self._font())
        p.drawText(QRectF(self.PAD + self.HEAD + 6, 0, self.width(), self.HEIGHT),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text)
        if self.picture is not None:
            size = self.picture.deviceIndependentSize()
            at = QRectF((self.width() - size.width()) / 2, self.HEIGHT, size.width(), size.height())
            path = QPainterPath()
            path.addRoundedRect(at, 6, 6)
            p.save()
            p.setClipPath(path)
            p.drawImage(at, self.picture)
            p.restore()
            p.setPen(QPen(QColor(theme.LINE_STRONG), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(at, 6, 6)
        p.end()


def logical_rect(rect, screens=None) -> tuple:
    """A rectangle in the pixels of the screens (left, top, right, bottom) in
    Qt's units. Qt scales each screen from its own upper left corner, which
    itself stays in pixels."""
    left, top, right, bottom = rect
    x, y = (left + right) / 2, (top + bottom) / 2
    for s in screens or QGuiApplication.screens():
        g, ratio = s.geometry(), s.devicePixelRatio() or 1.0
        if g.x() <= x < g.x() + g.width() * ratio and g.y() <= y < g.y() + g.height() * ratio:
            return tuple(o + (v - o) / ratio for v, o in ((left, g.x()), (top, g.y()), (right, g.x()), (bottom, g.y())))
    return tuple(rect)


def beside_pointer(w):
    """Move a small window next to the pointer, whole on its screen."""
    pos = QCursor.pos()
    screen = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
    g = screen.availableGeometry()
    x = min(max(pos.x() + 18, g.left() + 4), g.right() - w.width() - 4)
    y = pos.y() + 22
    if y + w.height() > g.bottom():
        y = pos.y() - 22 - w.height()
    w.move(x, max(y, g.top() + 4))


class Choose(QWidget):
    """An instant command asks: one line and a button per answer, beside the
    pointer. The window the person is in keeps the keyboard. Goes by itself
    when nobody answers: nothing is done then."""
    picked = pyqtSignal(object)
    WAIT_MS, WIDEST = 25000, 420

    def __init__(self):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(theme.SPACE["l"], theme.SPACE["l"], theme.SPACE["l"], theme.SPACE["l"])
        self.box.setSpacing(theme.SPACE["s"])
        self.buttons = []
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def ask(self, question, answers, no):
        """answers: (words, a second line or "", what to do)."""
        while self.box.count():
            old = self.box.takeAt(0).widget()
            if old is not None:
                old.hide()
                old.deleteLater()
        label = QLabel(question)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        label.setFixedWidth(min(self.WIDEST, max(260, label.fontMetrics().horizontalAdvance(question) + 8)))
        self.box.addWidget(label)
        self.buttons = []
        for words, detail, go in answers:
            b = QPushButton()
            line = " · ".join(x for x in (str(words), str(detail or "")) if x)
            b.setText(b.fontMetrics().elidedText(line, Qt.TextElideMode.ElideMiddle, label.width() - 40).replace("&", "&&"))
            b.setToolTip(theme.plain_tip(line))
            b.clicked.connect(lambda _=False, go=go: self._pick(go))
            self.buttons.append(b)
        b = QPushButton(no)
        b.clicked.connect(self.hide)
        self.buttons.append(b)
        for b in self.buttons:
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.box.addWidget(b)
        self.box.activate()
        self.resize(self.sizeHint())
        beside_pointer(self)
        self.show()
        self.raise_()
        self._timer.start(self.WAIT_MS)

    def _pick(self, go):
        self._timer.stop()
        self.hide()
        self.picked.emit(go)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(theme.LINE_STRONG), 1))
        p.setBrush(QColor(theme.SURFACE))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 14, 14)
        p.end()


# ---------------------------------------------------------------------- Settings > Recall & Do it
def extension_folder(assist) -> str:
    """The folder of the browser extension the person loads once (assist_service keeps it up to date)."""
    s = getattr(assist, "service", None)
    for get in (getattr(s, "extension_dir", None), _extension_dir):
        try:
            folder = get() if callable(get) else get
        except Exception:  # noqa: BLE001 — then the next way
            core.log.exception("recall: the extension's folder")
            continue
        if folder:
            return str(folder)
    return ""


def _extension_dir():
    import assist_service
    return assist_service.extension_dir()


def kinds() -> dict:
    """The kinds of pages the extension knows (blocklist.json): {key: (label, read unless said otherwise)}."""
    here = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    try:
        data = json.loads((here / "browser-extension" / "blocklist.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for key, c in (data.get("categories") or {}).items():
        label = c.get("label") or {}
        out[key] = (label.get(i18n.language()) or label.get("en") or key, bool(c.get("read")))
    return out


def size_text(n) -> str:
    try:
        n = float(n or 0)
    except (TypeError, ValueError):
        return ""
    return f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{n / 1e6:.0f} MB" if n >= 1e6 else f"{max(1, round(n / 1e3))} KB"


def number(n) -> str:
    text = f"{int(n or 0):,}"
    return text.replace(",", ".") if i18n.language() == "de" else text


class KindsDialog(QDialog):
    """What Recall reads: typed text and pages with a password field, the
    kinds of pages, and the person's own sites it never reads."""

    def __init__(self, chosen, blocked, parent=None, typed=True, secret_pages=True, signs=True):
        super().__init__(parent)
        self.setWindowTitle(tr("What Recall reads"))
        self.setMinimumWidth(560)
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 16)
        v.setSpacing(theme.SPACE["s"])
        self.typed_box = QCheckBox(tr("Also what you type into pages (never passwords or card numbers)"))
        self.typed_box.setChecked(bool(typed))
        v.addWidget(self.typed_box)
        self.secret_box = QCheckBox(tr("Also pages with a password or card field (never the field itself)"))
        self.secret_box.setChecked(bool(secret_pages))
        v.addWidget(self.secret_box)
        self.signs_box = QCheckBox(tr("A small sign at the edge of pages I made a note on"))
        self.signs_box.setChecked(bool(signs))
        v.addWidget(self.signs_box)
        v.addSpacing(theme.SPACE["m"])
        note = QLabel(tr("Ordinary pages are always read. These kinds only with a check mark:"))
        note.setWordWrap(True)
        v.addWidget(note)
        self.boxes = {}
        every = chosen.get("*")
        for key, (label, default) in kinds().items():
            box = QCheckBox(label.replace("&", "&&"))
            box.setChecked(bool(chosen.get(key, default if every is None else every)))
            self.boxes[key] = (box, default)
            v.addWidget(box)
        v.addSpacing(theme.SPACE["m"])
        v.addWidget(QLabel(tr("Never read these sites (one per line, e.g. example.com):")))
        self.sites = QPlainTextEdit("\n".join(blocked))
        self.sites.setFixedHeight(110)
        v.addWidget(self.sites)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("OK"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Cancel"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)

    def categories(self) -> dict:
        """Only what differs from the extension's own defaults, so a later change of those arrives."""
        return {k: box.isChecked() for k, (box, default) in self.boxes.items() if box.isChecked() != default}

    def blocklist(self) -> list:
        return clean_sites(self.sites.toPlainText())


def clean_sites(text) -> list:
    """The person's lines as host names: "https://www.example.com/x" -> "example.com"."""
    out = []
    for line in text.replace(",", "\n").splitlines():
        line = line.strip().lower()
        if not line:
            continue
        host = (urlsplit(line if "//" in line else "//" + line).hostname or "").strip(".").removeprefix("www.")
        if host and host not in out:
            out.append(host)
    return out


class Lines(QLabel):
    """As tall as its lines at the width it gets, also when the words change
    later: beside a button a row would keep the height of the first ones."""

    def _fit(self):
        self.setMinimumHeight(max(self.heightForWidth(max(self.width(), 1)), 0) if self.hasHeightForWidth() else 0)

    def setText(self, text):
        super().setText(text)
        self._fit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.oldSize().width() != event.size().width():
            self._fit()


class WholeLabel(QLabel):
    """A text of several lines that is always as tall as its words need: a
    layout inside a form's row asks for the height of one that is far wider."""

    def __init__(self, text=""):
        super().__init__(text)
        self.setWordWrap(True)

    def _fit(self):
        self.setMinimumHeight(self.heightForWidth(self.width()) if self.text() else 0)

    def setText(self, text):
        super().setText(text)
        self._fit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()


HELLO = {"en": "Hello, I am Brepper. This is how I sound when I read an answer to you.",
         "de": "Hallo, ich bin Brepper. So klinge ich, wenn ich dir eine Antwort vorlese.",
         "es": "Hola, soy Brepper. Así sueno cuando te leo una respuesta.",
         "fr": "Bonjour, je suis Brepper. Voici ma voix quand je te lis une réponse.",
         "it": "Ciao, sono Brepper. Questa è la mia voce quando ti leggo una risposta.",
         "pt": "Olá, eu sou o Brepper. É assim que eu falo quando leio uma resposta para você.",
         "nl": "Hallo, ik ben Brepper. Zo klink ik als ik je een antwoord voorlees.",
         "pl": "Cześć, jestem Brepper. Tak brzmię, kiedy czytam ci odpowiedź.",
         "tr": "Merhaba, ben Brepper. Sana bir yanıtı okurken sesim böyle.",
         "ru": "Привет, я Brepper. Так я звучу, когда читаю тебе ответ.",
         "ja": "こんにちは、ブレッパーです。答えを読み上げるときは、この声です。",
         "zh": "你好，我是你的助手。我就用这个声音给你读答案。",
         "hi": "नमस्ते, मैं ब्रेपर हूँ। जवाब पढ़ते समय मेरी आवाज़ ऐसी होती है।",
         "ar": "مرحبا، أنا مساعدك. هكذا يبدو صوتي عندما أقرأ لك الإجابة."}          # (each voice says it in its own language)


class VoiceRow(QWidget):
    """Which voice reads aloud, a try of it, and the better one to be fetched."""
    _told, _over = pyqtSignal(str), pyqtSignal(str)

    def __init__(self, cfg):
        super().__init__()
        self.cfg, self._speaker = cfg, None
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(theme.SPACE["s"])
        row = QHBoxLayout()
        row.setSpacing(theme.SPACE["s"])
        self.box = QComboBox()
        self.try_btn = QPushButton(tr("Listen"))
        self.try_btn.setIcon(theme.icon("sound"))
        self.try_btn.clicked.connect(self._try)
        row.addWidget(self.box, 1)
        row.addWidget(self.try_btn)
        v.addLayout(row)
        self.fetch_btn = QPushButton()
        self.fetch_btn.clicked.connect(self._fetch)
        v.addWidget(self.fetch_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.note = WholeLabel()
        self.note.setStyleSheet(theme.note_css())
        self.note.setOpenExternalLinks(True)
        v.addWidget(self.note)
        self._told.connect(self.note.setText)
        self._over.connect(self._fetched)
        self.fill()
        self.box.activated.connect(lambda _i: self._credit())

    def fill(self):
        import speech_out
        every = speech_out.voices()
        self.box.clear()
        self.box.addItem(tr("the best one for the language") if every else tr("no voice on this computer yet"), "")
        for id_, name, _lang in every:
            self.box.addItem(name, id_)
        self.box.setCurrentIndex(max(self.box.findData(self.cfg.get("assist_voice") or ""), 0))
        self.box.setEnabled(bool(every))
        self.try_btn.setEnabled(bool(every))
        self._next = next(iter(speech_out.to_fetch()), None)
        if self._next:
            self.fetch_btn.setText(tr("Fetch a more natural voice: {language} ({mb} MB)", language=tr(speech_out.NAMES[self._next[0]]), mb=self._next[1]))
        self.fetch_btn.setVisible(self._next is not None)
        self._credit()

    def _credit(self):
        import speech_out
        credit = speech_out.credit(self.chosen())
        self.note.setText(credit)
        self.note.setVisible(bool(credit))

    def chosen(self) -> str:
        return self.box.currentData() or ""

    def _try(self):
        import speech_out
        if self._speaker is not None and self._speaker.busy:
            self._speaker.stop()
            return
        self._speaker = speech_out.Speaker({"assist_voice": self.chosen()}, voice="assist_voice")
        lang = next((lang for id_, _name, lang in speech_out.voices() if id_ == self.chosen()), "")
        self._speaker.say(HELLO.get(lang) or tr(HELLO["en"]), always=True)       # an English voice speaks English

    def _fetch(self):
        self.fetch_btn.setEnabled(False)
        self.note.show()
        lang = self._next[0]

        def work():
            import speech_out
            try:
                speech_out.download(lang, self._told.emit)
                self._over.emit("")
            except Exception as e:  # noqa: BLE001 — said beside the button
                core.log.warning("voice: download failed (%s)", type(e).__name__)
                self._over.emit(str(e) if isinstance(e, RuntimeError) else tr("That did not work."))
        threading.Thread(target=work, name="voice-download", daemon=True).start()

    def _fetched(self, error):
        self.fetch_btn.setEnabled(True)
        self.fill()
        if error:
            self.note.setText(error)
            self.note.show()


class Fold(QWidget):
    """A line that opens and closes what stands below it: for what most
    people never have to touch."""

    def __init__(self, title, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(theme.SPACE["m"])
        self.head = QToolButton()
        self.head.setText(title)
        self.head.setCheckable(True)
        self.head.setAutoRaise(True)
        self.head.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.head.setCursor(Qt.CursorShape.PointingHandCursor)
        self.head.setStyleSheet(f"QToolButton {{ border: 0; background: transparent; padding: 4px 0; font-weight: 600; color: {theme.TEXT}; }}")
        v.addWidget(self.head)
        self.body = QWidget()
        self.form = QFormLayout(self.body)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        v.addWidget(self.body)
        self.head.toggled.connect(self._show)
        self._show(False)

    def _show(self, on_):
        self.head.setArrowType(Qt.ArrowType.DownArrow if on_ else Qt.ArrowType.RightArrow)
        self.body.setVisible(on_)


class AssistPage(QWidget):
    """Settings > Recall & Do it: for each of the two a sentence, a switch
    and how it stands; the browser extension both use, its steps only while
    it is not connected; where the thinking happens (cloud_ui.py); the rest folded up under "Details". The two
    switches and the pause count at once (switched: they go to the main
    window), so the extension can be set up here; the rest is saved with the
    dialog."""
    switched = pyqtSignal(dict)
    wants_place = pyqtSignal(str)            # an entry's id: put it on the circle

    def __init__(self, cfg, assist=None, parent=None, note=None, section=None):
        super().__init__(parent)
        self.cfg, self.assist = cfg, assist
        self._note, self._section = note, section
        self._reads = {key: cfg.get(key, core.DEFAULT_CONFIG[key]) for key in (
            "recall_typed", "recall_secret_pages", "recall_note_signs", "recall_categories", "recall_blocklist")}
        self._again = False                  # the steps for the extension, asked for although it is connected
        self._model_ok = None                # did the model answer? None: not known yet
        v = QVBoxLayout(self)
        self.form = f = QFormLayout()
        f.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        v.addLayout(f)
        v.addStretch()
        self._build_recall(f)
        self._build_pc(f)
        self._build_extension(f)
        self._build_model(f)
        self.fold = Fold(tr("Details"))
        f.addRow(self.fold)
        self._build_details(self.fold.form)
        self._offers = {pie.RECALL_ID: self.recall_offer, pie.PC_ID: self.pc_offer}
        self.timer = QTimer(self)
        self.timer.setInterval(1500)
        self.timer.timeout.connect(self.refresh)
        if assist is not None:
            assist.changed.connect(self.refresh)
        self.refresh()

    # -- building
    def _row(self, *widgets, stretch=0):
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        for i, w in enumerate(widgets):
            row.addWidget(w, 1 if i == stretch else 0)
        wrap = QWidget()
        wrap.setLayout(row)
        return wrap

    def _line(self, form, label, *widgets):
        """A row with its widgets side by side at the left. The row, to hide it."""
        row = self._row(*widgets, QWidget(), stretch=len(widgets))
        form.addRow(label, row)
        return row

    def _offer(self, entry_id, text):
        """The line that offers an entry a place on the circle."""
        put = QPushButton(tr("Put on the circle …"))
        put.clicked.connect(lambda: self.wants_place.emit(entry_id))
        return self._row(cloud_ui.Beside(text=text), put)

    @staticmethod
    def _state_label():
        lbl = Lines()
        lbl.setTextFormat(Qt.TextFormat.PlainText)
        lbl.setWordWrap(True)
        return lbl

    def _build_recall(self, f):
        self._section(f, tr("Recall") + " (Beta)").setProperty("first", True)
        f.addRow(self._note(tr("Finds again what you read on the web: you ask, and Brepper opens the page at the "
                               "passage. What you read stays on this computer.") + " " + do_settings.own_risk()))
        self.recall_box = QCheckBox(tr("Recall reads along in the browser"))
        self.recall_box.setChecked(bool(self.cfg.get("recall_enabled")))
        self.recall_box.clicked.connect(lambda on_: self._switch(recall_enabled=bool(on_)))
        f.addRow("", self.recall_box)
        self.status = self._state_label()
        self.pause_btn = QPushButton()
        self.pause_btn.clicked.connect(lambda: self._switch(recall_paused=not self.cfg.get("recall_paused")))
        self.kept_btn = QPushButton(tr("Forget …"))
        self.kept_btn.clicked.connect(self._kept)
        self.status_row = self._row(self.status, self.pause_btn)
        f.addRow(tr("Status:"), self.status_row)
        self.recall_offer = self._offer(pie.RECALL_ID, tr("Recall is not on your circle yet."))
        f.addRow("", self.recall_offer)
        self.browse_btn = QPushButton(tr("What was read …"))
        self.browse_btn.clicked.connect(self._browse)
        self.kinds_btn = QPushButton(tr("What it reads …"))
        self.kinds_btn.clicked.connect(self._choose_kinds)
        self.look_row = self._line(f, "", self.browse_btn, self.kinds_btn, self.kept_btn)
        self.keep_box = QComboBox()
        for days in KEEP_DAYS:
            self.keep_box.addItem(tr("for good") if days < 0 else tr("1 year") if days == 365
                                  else tr("{n} days", n=days), days)
        i = self.keep_box.findData(int(self.cfg.get("recall_days", -1)))
        self.keep_box.setCurrentIndex(max(i, 0))
        f.addRow(tr("Keep it:"), self.keep_box)
        self._recall_rows = (self.status_row, self.look_row, self.keep_box)

    def _build_pc(self, f):
        self._section(f, tr("Do it") + " (Beta)")
        f.addRow(self._note(tr("Say what this computer should do, and Brepper opens, clicks and types it for you: \"Open "
                               "the calculator\", \"louder\", \"write a shopping list in the editor\". Or ask \"Show me "
                               "where …\" and \"Show me how …\": then it marks the place on the screen, and you click.") + " " + do_settings.own_risk()))
        self.pc_box = QCheckBox(tr("Brepper may open, click and type"))
        self.pc_box.setChecked(bool(self.cfg.get("pc_enabled")))
        self.pc_box.clicked.connect(self._switch_pc)
        f.addRow("", self.pc_box)
        self.pc_state = self._state_label()
        f.addRow(tr("Status:"), self.pc_state)
        self.pc_offer = self._offer(pie.PC_ID, tr("Do it is not on your circle yet."))
        f.addRow("", self.pc_offer)
        self.key_box = QComboBox()
        for key, label in do_settings.KEYS:
            self.key_box.addItem(tr(label), key)
        self.key_box.setCurrentIndex(max(self.key_box.findData(self.cfg.get("do_key") or ""), 0))
        f.addRow(tr("Key for it:"), self.key_box)
        self.key_note = cloud_ui.Beside(text=tr("Hold it, say the task, let go. Pressed again, it stops."))
        f.addRow("", self.key_note)
        self.ask_box = QComboBox()
        self.ask_box.addItem(tr("before sending, deleting and the like"), "risky")
        self.ask_box.addItem(tr("before every step that changes something"), "always")
        self.ask_box.setCurrentIndex(max(self.ask_box.findData(self.cfg.get("pc_ask", "risky")), 0))
        f.addRow(tr("Asks you:"), self.ask_box)
        self.touch_box = QComboBox()
        self.touch_box.addItem(tr("goes on, in its own window"), "go_on")
        self.touch_box.addItem(tr("stops at once"), "stop")
        self.touch_box.setCurrentIndex(max(self.touch_box.findData(self.cfg.get("pc_on_touch", "go_on")), 0))
        f.addRow(tr("If you touch the mouse, it"), self.touch_box)
        self.speak_box = QCheckBox(tr("Read the answers aloud, the short part"))
        self.speak_box.setToolTip(tr("Press the key you speak with, and it is quiet."))
        self.speak_box.setChecked(bool(self.cfg.get("assist_speak")))
        self.speak_box.toggled.connect(lambda on: self.voice_row.setEnabled(on))
        f.addRow("", self.speak_box)
        self.say_box = QComboBox()
        self.say_box.addItem(tr("answers, questions and what went wrong"), "needed")
        self.say_box.addItem(tr("also what it has done"), "all")
        self.say_box.setCurrentIndex(max(self.say_box.findData(self.cfg.get("assist_say", "needed")), 0))
        self.say_box.setEnabled(self.speak_box.isChecked())
        self.speak_box.toggled.connect(self.say_box.setEnabled)
        f.addRow(tr("Says aloud:"), self.say_box)
        self.voice_row = VoiceRow(self.cfg)
        self.voice_row.setEnabled(self.speak_box.isChecked())
        f.addRow(tr("Voice:"), self.voice_row)
        self._wishes_were = self.cfg.get("pc_wishes") or ""
        self.wishes_edit = QPlainTextEdit(self._wishes_were)
        self.wishes_edit.setPlaceholderText(tr("I write mail in Thunderbird. Meetings take 30 minutes. My company is called …"))
        self.wishes_edit.setTabChangesFocus(True)
        self.wishes_edit.setFixedHeight(self.wishes_edit.fontMetrics().lineSpacing() * 3 + 22)
        f.addRow(tr("For all tasks:"), self.wishes_edit)
        self.never_edit = QLineEdit(self.cfg.get("pc_never") or "")
        self.never_edit.setPlaceholderText(tr("Signal, diary.example"))
        f.addRow(tr("Keep out of:"), self.never_edit)
        self.never_note = cloud_ui.Beside(text=tr("Password managers and online banking are always left alone."))
        f.addRow("", self.never_note)
        self.pictures_box = QCheckBox(tr("The model may look at a picture of the window"))
        self.pictures_box.setChecked(bool(self.cfg.get("pc_pictures", True)))
        f.addRow("", self.pictures_box)
        self.learn_box = QCheckBox(tr("Remember ways that worked"))
        self.learn_box.setToolTip(tr("What was clicked, on this computer only. Never what was typed."))
        self.learn_box.setChecked(bool(self.cfg.get("pc_learn", True)))
        self.ways_btn = QPushButton(tr("Show them …"))
        self.ways_btn.clicked.connect(lambda: do_settings.WaysDialog(self.ways_btn.window()).exec())
        self.ways_row = self._row(self.learn_box, self.ways_btn)
        f.addRow("", self.ways_row)
        self.facts_box = QCheckBox(tr("Ask your bot for your name, address or phone"))
        self.facts_box.setChecked(bool(self.cfg.get("do_ask_bot")))
        f.addRow("", self.facts_box)
        self.names_box = QCheckBox(tr("Tell the speech recognition on the internet what the buttons on the screen are called"))
        self.names_box.setToolTip(tr("It then hears unusual names better. Never from banking, messages or private windows."))
        self.names_box.setChecked(bool(self.cfg.get("stt_screen_names")))
        self.names_box.setVisible(core.heard_elsewhere(self.cfg))
        f.addRow("", self.names_box)
        self.pointer_box = QCheckBox(tr("Show with a green pointer what it presses"))
        self.pointer_box.setToolTip(tr("Only drawn: your mouse stays where it is. Not while a task works in the background."))
        self.pointer_box.setChecked(bool(self.cfg.get("do_pointer")))
        f.addRow("", self.pointer_box)
        self.stop_note = self._note(tr("It never buys, pays or types a password. Press Esc, in whatever program you are, and it stops."))
        f.addRow(self.stop_note)
        self._pc_rows = (self.pc_state, self.key_box, self.key_note, self.ask_box, self.wishes_edit, self.never_edit, self.never_note,
                         self.pictures_box, self.ways_row, self.stop_note)

    def _build_extension(self, f):
        """The extension, loaded by hand once: browsers let no program do it."""
        self.extension_title = self._section(f, tr("Browser extension"))
        self.extension_state = QLabel()
        self.extension_state.setTextFormat(Qt.TextFormat.RichText)
        self.extension_state.setWordWrap(True)
        self.extension_state.linkActivated.connect(self._show_steps)
        f.addRow(self.extension_state)
        self.steps = WholeLabel()
        self.steps.setTextFormat(Qt.TextFormat.RichText)
        self.steps.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.copy_page_btn = QPushButton(tr("Copy {page}", page=EXTENSIONS_PAGE))
        self.copy_page_btn.clicked.connect(lambda: self._copy(EXTENSIONS_PAGE, self.copy_page_btn))
        self.copy_dir_btn = QPushButton(tr("Copy the folder's path"))
        self.copy_dir_btn.clicked.connect(lambda: self._copy(extension_folder(self.assist), self.copy_dir_btn))
        self.open_dir_btn = QPushButton(tr("Show the folder"))
        self.open_dir_btn.clicked.connect(self._open_folder)
        self.code_note = self._note(tr("An extension that does not know this Brepper is there. Copy the code, click Brepper's "
                                       "icon in the browser and paste it there."), muted=False)
        self.code_btn = QPushButton(tr("Copy the code"))
        self.code_btn.clicked.connect(self._copy_code)
        self.code_row = self._row(self.code_note, self.code_btn)
        f.addRow(self.code_row)
        # Two rows, not a box in one: a form does not let such a box grow with the lines of its text.
        self.extension_row = self._row(self.copy_page_btn, self.copy_dir_btn, self.open_dir_btn, QWidget(), stretch=3)
        f.addRow(self.steps)
        f.addRow(self.extension_row)

    def _build_model(self, f):
        self.think = cloud_ui.Thinking(self, f)
        self.think.answered.connect(self._on_model)

    def _build_details(self, f):
        self.trace_box = QCheckBox(tr("Keep the steps of each task, to find faults"))
        self.trace_box.setChecked(bool(self.cfg.get("do_trace")))
        f.addRow("", self.trace_box)
        self.dexter = None
        if core.IS_LINUX:
            self.dexter = do_settings.DexterFields(self.cfg, f, self._note)

    # -- what is saved
    def values(self) -> dict:
        return {
            "recall_enabled": self.recall_box.isChecked(),
            "recall_paused": bool(self.cfg.get("recall_paused")),
            **self._reads,
            "recall_days": int(self.keep_box.currentData()),
            "pc_enabled": self.pc_box.isChecked(),
            "pc_ask": self.ask_box.currentData(),
            "pc_on_touch": self.touch_box.currentData(),
            "assist_speak": self.speak_box.isChecked(),
            "assist_say": self.say_box.currentData(),
            "assist_voice": self.voice_row.chosen(),
            "pc_never": self.never_edit.text().strip(),
            # (untouched here, what was said meanwhile stays: "remember that …")
            "pc_wishes": self.wishes_edit.toPlainText().strip() if self.wishes_edit.toPlainText() != self._wishes_were else self.cfg.get("pc_wishes") or "",
            "pc_pictures": self.pictures_box.isChecked(),
            "pc_learn": self.learn_box.isChecked(),
            "do_key": self.key_box.currentData() or "",
            "do_ask_bot": self.facts_box.isChecked(),
            "do_pointer": self.pointer_box.isChecked(),
            "stt_screen_names": self.names_box.isChecked(),
            "do_trace": self.trace_box.isChecked(),
            **self.model_values(),
            **(self.dexter.values() if self.dexter is not None else {}),
        }

    def model_values(self) -> dict:
        return self.think.values()

    # -- acting
    def _switch(self, **values):
        self.cfg.update(values)
        self.switched.emit(dict(values))
        self.refresh()
        QTimer.singleShot(0, self.refresh)

    def _switch_pc(self, on_):
        """Switched on for the first time, one question says what it does."""
        if on_ and not self.cfg.get("do_agreed"):
            if not do_settings.ask_consent(self):
                self.pc_box.setChecked(False)
                return
            self._switch(pc_enabled=True, do_agreed=True)
        else:
            self._switch(pc_enabled=bool(on_))
        if on_ and self._model_ok is None:
            self.check_model()

    def _show_steps(self, _link=""):
        self._again = not self._again
        self.refresh()

    def _copy(self, text, button):
        QApplication.clipboard().setText(text)
        self._said_copied(button)

    @staticmethod
    def _said_copied(button):
        label = button.property("label") or button.text()
        button.setProperty("label", label)
        button.setText(tr("Copied"))
        QTimer.singleShot(1500, lambda: button.setText(label))

    def _copy_code(self):
        """The code goes to the clipboard past its history and the cloud
        clipboard of Windows, and out of it again after two minutes."""
        import assist_service
        try:
            code = assist_service.pair_code(self.assist.status()["port"] if self.assist is not None else self.cfg["assist_port"])
        except (OSError, KeyError):
            core.log.exception("recall: no code to copy")
            return
        board, data = QApplication.clipboard(), QMimeData()
        data.setText(code)
        for name in ("ExcludeClipboardContentFromMonitorProcessing", "CanIncludeInClipboardHistory", "CanUploadToCloudClipboard"):
            data.setData(f'application/x-qt-windows-mime;value="{name}"', b"\0\0\0\0")
        data.setData("x-kde-passwordManagerHint", b"secret")        # the same for the clipboard history of KDE
        board.setMimeData(data)
        self._said_copied(self.code_btn)
        QTimer.singleShot(CODE_STAYS_MS, lambda: board.clear() if board.text() == code else None)

    def _open_folder(self):
        folder = extension_folder(self.assist)
        if folder:
            QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def _choose_kinds(self):
        r = self._reads
        dlg = KindsDialog(r["recall_categories"], r["recall_blocklist"], self, r["recall_typed"], r["recall_secret_pages"], r["recall_note_signs"])
        if theme.run_modal(dlg) == QDialog.DialogCode.Accepted:
            self._reads = {"recall_typed": dlg.typed_box.isChecked(), "recall_secret_pages": dlg.secret_box.isChecked(), "recall_note_signs": dlg.signs_box.isChecked(),
                           "recall_categories": dlg.categories(), "recall_blocklist": dlg.blocklist()}

    def _kept(self):
        service = getattr(self.assist, "service", None)
        if service is not None and service.store is not None:
            import recall_memory_ui
            theme.run_modal(recall_memory_ui.MemoryWindow(service, self))
            self.refresh()

    def _browse(self):
        w = self.window().parent()
        if w is not None and hasattr(w, "open_history"):
            w.open_history("recall")

    # -- what is shown
    def showEvent(self, event):
        super().showEvent(event)
        self.timer.start()
        self.refresh()
        if not self.think.status.text():
            self.check_model()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def placed(self, entry_id) -> bool:
        """Set by the dialog: does the entry sit on the circle as edited there?"""
        return pie.has_entry(self.cfg, entry_id)

    def refresh(self):
        recall, pc = bool(self.cfg.get("recall_enabled")), bool(self.cfg.get("pc_enabled"))
        self.recall_box.setChecked(recall)
        self.pc_box.setChecked(pc)
        s = self.assist.status() if self.assist is not None and (recall or pc) else {}
        connected = bool(s.get("connected"))
        for w in self._recall_rows:
            self.form.setRowVisible(w, recall)
        for w in self._pc_rows:
            self.form.setRowVisible(w, pc)
        self.form.setRowVisible(self.touch_box, pc and pc_place.WINDOWS)            # (elsewhere a touch always ends it)
        self.form.setRowVisible(self.facts_box, pc and bool(self.cfg.get("do_ask_bot") or bot.configured(self.cfg)))
        self.pause_btn.setText(tr("Go on reading") if self.cfg.get("recall_paused") else tr("Pause"))
        self.kept_btn.setEnabled(self.assist is not None and self.assist.store is not None)
        self._say(self.status, *status_line(self.cfg, s))
        self._say(self.pc_state, *self._pc_line())
        self._refresh_extension(s, recall or pc, connected)
        self.think.show(recall or pc)
        self.fold.setVisible(recall or pc)
        for entry_id, row in self._offers.items():
            self.form.setRowVisible(row, bool(self.cfg.get(pie.ASSIST_SWITCH[entry_id])) and not self.placed(entry_id))

    @staticmethod
    def _say(label, text, colour):
        if label.text() != text:             # set anew every second, a label would flicker
            label.setText(text)
        label.setStyleSheet(f"color: {colour};")

    def _pc_line(self) -> tuple:
        """How "Do it" stands, in a sentence, and its colour."""
        if self._model_ok:
            return tr("Ready."), theme.OK
        if self._model_ok is None:
            return tr("Ready for short commands. Looking for the model …"), theme.TEXT_MUTED
        return tr("Ready for short commands like \"louder\". For longer tasks it needs a model: see \"Where does "
                  "the thinking happen?\" below."), theme.WARN

    def _refresh_extension(self, s, wanted, connected):
        """One line once the browser is connected; the steps before, and when asked for again."""
        steps = wanted and (not connected or self._again)
        stranger = wanted and not connected and bool(s.get("stranger"))       # there, only not known yet: no loading again
        steps = steps and (not stranger or self._again)
        for w, on_ in ((self.extension_title, wanted), (self.extension_state, wanted and not stranger), (self.code_row, stranger),
                       (self.steps, steps), (self.extension_row, steps)):
            self.form.setRowVisible(w, on_)
        if not wanted:
            return
        if connected:
            again = tr("Hide the steps") if self._again else tr("Load it again")
            said = (f"<span style='color: {theme.OK};'>{html.escape(tr('Connected: {browser}.', browser=s.get('browser') or tr('the browser')))}"
                    f"</span>&nbsp; <a href='again' style='color: {theme.TEXT_MUTED};'>{html.escape(again)}</a>")
        else:
            said = html.escape(tr("Recall reads through it, and Do it works in pages with it. Load it once:"))
        if self.extension_state.text() != said:
            self.extension_state.setText(said)
        text = steps_html(extension_folder(self.assist)) if steps else ""
        if steps and self.steps.text() != text:
            self.steps.setText(text)

    def check_model(self):
        self.think.check()

    def _on_model(self, ok):
        """The model answered the small question on this page, or did not."""
        self._model_ok = ok
        self._say(self.pc_state, *self._pc_line())


def status_line(cfg, s) -> tuple:
    """The status of Recall in a sentence, and its colour."""
    if s.get("error"):
        return s["error"], theme.ERROR
    pages, blocks = s.get("pages") or 0, s.get("blocks") or 0
    held = tr("{pages} pages, {blocks} passages, {size}", pages=number(pages), blocks=number(blocks),
              size=size_text(s.get("bytes") or 0)) if blocks else tr("nothing read yet")
    if s.get("last_batch_at"):
        held += ", " + tr("last {when}", when=cards.when(s["last_batch_at"]))
    if s.get("set_aside"):
        held += ". " + tr("The old file was damaged and is kept as {path}.", path=s["set_aside"])
    if cfg.get("recall_paused"):
        return tr("Paused.") + " " + held, theme.WARN
    if s.get("paused_until"):
        return tr("Recall is paused") + ". " + tr("Until {time}. It goes on by itself.", time=time.strftime("%H:%M", time.localtime(s["paused_until"] / 1000))) + " " + held, theme.WARN
    if not s.get("connected") and s.get("stranger"):
        return tr("The extension in the browser does not know this Brepper yet. See \"Browser extension\" below."), theme.WARN
    if not s.get("connected"):
        if blocks:      # it was connected before: what has happened is said, not how to begin
            return tr("No browser with the extension is connected now. Is the browser open, and is Brepper switched on "
                      "under {page}?", page=EXTENSIONS_PAGE) + " " + held, theme.WARN
        return tr("The browser extension is not connected yet."), theme.WARN
    who = s.get("browser") or tr("the browser")
    return tr("Reading along in {browser}.", browser=who) + " " + held, theme.OK


def steps_html(folder) -> str:
    """How to load the extension, once per browser."""
    steps = (tr("Type {page} into the address bar of your browser (Chrome, Brave, Edge …) and switch on \"Developer "
                "mode\" there. Leave it on: without it the browser switches the extension off.", page=EXTENSIONS_PAGE),
             tr("Press \"Load unpacked\" and choose the folder below. An older \"Brepper Do it\" in the list is replaced by it."))
    lines = "".join(f"<li style='margin-bottom: 6px;'>{html.escape(x)}</li>" for x in steps)
    path = html.escape(folder)
    for mark in "\\/":
        path = path.replace(mark, mark + "&#8203;")          # a long path may wrap there
    return f"<ol style='margin-left: -22px; margin-top: 0;'>{lines}</ol><code>{path}</code>"
