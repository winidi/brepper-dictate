"""The Spot window (Brepper Trail): the page that was in front and what was
said about it, posted into a Trail (docs/trail-api.md).

It opens from the place "Spot" of the circle (gui.py): picked by a click
while the hotkey is held, it shows the words as they are heard; let go on
it, it opens with the whole text. It never takes the focus while the hotkey
is held, so the page's address can still be read from the browser. Then:
the Trail, the page as a card, the text to edit, the topic, "% gesprochen",
"Schrifttext" and "Posten". Esc throws it away; closing it (or quitting
Brepper) keeps it in a file that brings it back at the next Spot.

All network calls go through trail_client.TrailClient on a thread
(Runner); their answers come back on the GUI thread. "Schrifttext" asks
the person's own written-text model first (own_text), on the same thread.
"""
import html
import json
import os
import re
import threading
import time
from urllib.parse import urlsplit

from PyQt6.QtCore import (QEasingCurve, QObject, QPoint, QPointF, QPropertyAnimation, QRectF, Qt, QTimer, QUrl,
                          QVariantAnimation, pyqtSignal)
from PyQt6.QtGui import (QColor, QDesktopServices, QFontMetrics, QGuiApplication, QPainter, QPainterPath,
                         QPen, QPixmap, QTextCharFormat, QTextCursor)
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QSizePolicy, QTextEdit,
                             QToolButton, QVBoxLayout, QWidget)

import core
import theme
import trail_client
from i18n import tr

WIDTH, HEIGHT = 600, 420
MAX_SCREEN_SHARE = 0.70      # the window grows with the text up to this share of the screen height
APPEAR_MS = 160
FADE_MS = 450                # new words fade in, as on the text card (pie.CARD_FADE_MS)
NOTICE_MS = 6000
THUMB_W, THUMB_H = 120, 68
DRAFT_PATH = core.STATE_DIR / "spot-draft.json"
_BROWSER_SUFFIX = re.compile(r"\s+[-–—]\s+(Google Chrome|Chromium|Brave|Mozilla Firefox|Firefox|Microsoft​? "
                             r"Edge|Microsoft Edge|Vivaldi|Opera|Safari)$")


def page_title(window_title: str) -> str:
    """A browser window's title without the browser's name."""
    return _BROWSER_SUFFIX.sub("", (window_title or "").strip())


def host_of(url: str) -> str:
    try:
        host = urlsplit(url if "://" in url else "https://" + url).hostname or ""
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


def open_url(url: str):
    QDesktopServices.openUrl(QUrl(url))


def own_text(cfg, text):
    """ "Schrifttext" with the person's own written-text model (Settings >
    Written text), as the circle's "Written text" writes a dictation: its
    rules and the person's own instructions for it; no window's rules, no
    signature. None when written text is off. Raises when the model is not
    ready or fails (polish.polish): then Trail's model is asked, unless
    "Only my own models" is on (trail_own_models)."""
    if not cfg.get("polish_enabled"):
        return None
    import pie
    import polish
    entry = pie.clean_entry(cfg)
    # A whole text, as marked text is (gui._use_marked): a long one takes the model longer than a dictation.
    timeout = max(float(cfg.get("polish_timeout", polish.DEFAULT_TIMEOUT)), min(60.0, 8.0 + len(text) / 100))
    return polish.polish(cfg, text, mode=entry["instructions"], style=entry.get("style"), signature="",
                         timeout=timeout)


# --- work off the GUI thread ---------------------------------------------------------

class Runner(QObject):
    """call(fn, ok, fail): fn() on a thread; ok(result) or fail(error) on the
    GUI thread. sync (tests): right away, on the caller's thread."""

    sync = False
    _done = pyqtSignal(object, object, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._done.connect(self._deliver)

    def call(self, fn, ok=None, fail=None):
        if self.sync:
            try:
                result = fn()
            except Exception as e:      # noqa: BLE001 — every failure goes to fail
                self._deliver(fail, None, e)
                return
            self._deliver(ok, result, None)
            return

        def work():
            try:
                result = fn()
            except Exception as e:      # noqa: BLE001
                self._done.emit(fail, None, e)
                return
            self._done.emit(ok, result, None)
        threading.Thread(target=work, daemon=True, name="trail").start()

    @staticmethod
    def _deliver(cb, result, error):
        if error is not None and not isinstance(error, trail_client.TrailError):
            core.log.warning("trail call failed: %s", type(error).__name__)
            error = trail_client.TrailError(tr("Something went wrong: {err}", err=str(error)[:120]))
        if cb is None:
            if error is not None:
                core.log.info("trail call failed: %s", error.code or "error")
            return
        cb(error if error is not None else result)


# --- signing this computer in (Settings > Trail, and the Spot window) ---------------

class Pairing(QObject):
    """POST /devices/pair, the approve page in the browser, then polling
    until it is approved: done({"device_token", "me"}) or failed(message)."""

    opened = pyqtSignal(str)        # the approve page (opened in the browser)
    done = pyqtSignal(object)
    failed = pyqtSignal(str)
    _approve = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._stop = threading.Event()
        self.running = False
        self._approve.connect(self._open)

    def start(self, url, interval=trail_client.PAIR_INTERVAL, limit=trail_client.PAIR_LIMIT, sleep=None):
        if self.running:
            return
        self.running = True
        self._stop.clear()
        stop = self._stop

        def work():
            callback = None
            try:
                callback = trail_client.PairCallback()
                client = trail_client.TrailClient(url)
                pair = client.pair_start(callback_port=callback.port)
                callback.pair_id = pair["pair_id"]

                def nap(seconds):
                    """Wait between polls; wake at once when the browser brings the code."""
                    if callback.code is not None:
                        stop.wait(seconds)
                        return
                    end = time.monotonic() + seconds
                    while time.monotonic() < end and not stop.is_set() and callback.code is None:
                        callback.arrived.wait(0.2)
                self._approve.emit(pair["approve_url"])
                got = client.pair_wait(pair["pair_id"], pair["secret"], stopped=stop.is_set, interval=interval,
                                       limit=limit, sleep=sleep or nap,
                                       code=callback.get_code)
            except trail_client.TrailError as e:
                self._finish(None, str(e))
                return
            except Exception as e:      # noqa: BLE001
                core.log.warning("trail pairing failed: %s", type(e).__name__)
                self._finish(None, tr("Signing in did not work: {err}", err=str(e)[:120]))
                return
            finally:
                if callback is not None:
                    callback.close()
            if got is None:
                self._finish(None, "" if stop.is_set() else tr("The sign-in expired. Start it again."))
            else:
                self._finish(got, "")
        threading.Thread(target=work, daemon=True, name="trail-pair").start()

    def _finish(self, got, message):
        self.running = False
        if got is not None:
            self.done.emit(got)
        elif message:
            self.failed.emit(message)

    def _open(self, url):
        self.opened.emit(url)
        open_url(url)

    def stop(self):
        self._stop.set()


# --- the Trails for the circle (trail_client.keep_trails) --------------------------------

TRAILS_EVERY_S = 300         # a press with Spot on the circle fetches them again once they are this old
TRAILS_RETRY_S = 60          # after a failed fetch (page_watch fetches its page keys the same way)


class TrailList(QObject):
    """Fetches the Trails the account may post in, in the background, and
    keeps them for Spot's arc on the circle: refresh() at the start and
    after signing in, due() at a press with Spot on the circle. The Spot
    window keeps them too whenever it asks for the account."""

    def __init__(self, cfg, client_factory=None, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self._client_factory = client_factory or (lambda: trail_client.TrailClient.from_config(self.cfg))
        self.runner = Runner(self)
        self._busy = False
        self._retry_at = 0.0

    def due(self):
        if trail_client.trails_age() >= TRAILS_EVERY_S and time.monotonic() >= self._retry_at:
            self.refresh()

    def refresh(self):
        if self._busy or not trail_client.signed_in(self.cfg):
            return
        self._busy = True
        token = self.cfg.get("trail_token")

        def ok(answer):
            self._busy = False
            trail_client.keep_trails(self.cfg, token, trail_client.writable_trails(answer))

        def fail(_e):
            self._busy = False
            self._retry_at = time.monotonic() + TRAILS_RETRY_S
        self.runner.call(self._client_factory().me, ok, fail)


# --- pieces of the window -----------------------------------------------------------------

class RecDot(QWidget):
    """The red dot of a running take, breathing like the pill's."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(12, 12)
        self._alpha = 1.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(1200)
        self._anim.setStartValue(1.0)
        self._anim.setKeyValueAt(0.5, 0.35)
        self._anim.setEndValue(1.0)
        self._anim.setLoopCount(-1)
        self._anim.valueChanged.connect(self._on_value)

    def _on_value(self, v):
        self._alpha = float(v)
        self.update()

    def showEvent(self, e):
        self._anim.start()
        super().showEvent(e)

    def hideEvent(self, e):
        self._anim.stop()
        super().hideEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = QColor(theme.ERROR)
        c.setAlphaF(self._alpha)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        p.drawEllipse(QPointF(6, 6), 5, 5)
        p.end()


class PageCard(QFrame):
    """The page: favicon, title, domain, its picture when it has one. A
    click lets the address be corrected."""

    clicked = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("spotPage")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tr("Click to correct the address"))
        h = QHBoxLayout(self)
        h.setContentsMargins(14, 12, 12, 12)
        h.setSpacing(12)
        self.icon = QLabel()
        self.icon.setFixedSize(18, 18)
        h.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(2)
        self.title = QLabel()
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setObjectName("spotPageTitle")
        self.title.setWordWrap(True)
        self.title.setMaximumHeight(44)
        self.host = QLabel()
        self.host.setTextFormat(Qt.TextFormat.PlainText)
        self.host.setObjectName("spotPageHost")
        col.addWidget(self.title)
        col.addWidget(self.host)
        col.addStretch()
        h.addLayout(col, 1)
        self.thumb = QLabel()
        self.thumb.setFixedSize(THUMB_W, THUMB_H)
        self.thumb.hide()
        h.addWidget(self.thumb, 0, Qt.AlignmentFlag.AlignTop)
        self.set_icon(None)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(e)

    def set_page(self, title, host):
        fm = QFontMetrics(self.title.font())
        shown = title or host or tr("No address yet")
        self.title.setText(fm.elidedText(shown, Qt.TextElideMode.ElideRight, 2 * 380))
        self.host.setText(host if title else "")
        self.host.setVisible(bool(title and host))

    def set_icon(self, data):
        pix = QPixmap()
        if data and pix.loadFromData(data):
            self.icon.setPixmap(pix.scaled(18, 18, Qt.AspectRatioMode.KeepAspectRatio,
                                           Qt.TransformationMode.SmoothTransformation))
            return
        # No favicon: a small globe-like disc in the line colour.
        pix = QPixmap(18, 18)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(theme.TEXT_FAINT), 1.4))
        p.drawEllipse(QRectF(2, 2, 14, 14))
        p.drawLine(QPointF(2, 9), QPointF(16, 9))
        p.drawEllipse(QRectF(6, 2, 6, 14))
        p.end()
        self.icon.setPixmap(pix)

    def set_thumb(self, data):
        pix = QPixmap()
        if not data or not pix.loadFromData(data):
            self.thumb.clear()
            self.thumb.hide()
            return
        pix = pix.scaled(THUMB_W, THUMB_H, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                         Qt.TransformationMode.SmoothTransformation)
        out = QPixmap(THUMB_W, THUMB_H)
        out.fill(Qt.GlobalColor.transparent)
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, THUMB_W, THUMB_H), 8, 8)
        p.setClipPath(path)
        p.drawPixmap((THUMB_W - pix.width()) // 2, (THUMB_H - pix.height()) // 2, pix)
        p.end()
        self.thumb.setPixmap(out)
        self.thumb.show()


class SpotText(QTextEdit):
    """The text: the words as they are heard while the hotkey is held (new
    ones fade in), afterwards an ordinary field. Ctrl+Enter posts."""

    submit = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptRichText(False)
        self.setObjectName("spotText")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setTabChangesFocus(True)
        self._fresh = None           # (start, end) of the words fading in
        self._fade = QVariantAnimation(self)
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.setDuration(FADE_MS)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade.valueChanged.connect(self._fade_step)

    def keyPressEvent(self, e):
        if (e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                and e.modifiers() & Qt.KeyboardModifier.ControlModifier):
            self.submit.emit()
            return
        super().keyPressEvent(e)

    def _colour(self, alpha):
        fmt = QTextCharFormat()
        c = QColor(theme.TEXT)
        c.setAlphaF(max(0.0, min(1.0, alpha)))
        fmt.setForeground(c)
        return fmt

    def show_heard(self, text):
        """The text while the hotkey is held: more words are added at the
        end and fade in; what was there stays where it is."""
        old = self.toPlainText()
        if text == old:
            return
        cur = QTextCursor(self.document())
        if old and text.startswith(old):
            cur.movePosition(QTextCursor.MoveOperation.End)
            start = cur.position()
            cur.insertText(text[len(old):], self._colour(0.0))
            self._fresh = (start, cur.position())
            self._fade.stop()
            self._fade.start()
        else:
            self._fade.stop()
            self._fresh = None
            self.setPlainText(text)
        self.moveCursor(QTextCursor.MoveOperation.End)
        self.ensureCursorVisible()

    def _fade_step(self, value):
        if self._fresh is None:
            return
        start, end = self._fresh
        end = min(end, len(self.toPlainText()))
        if start >= end:
            return
        cur = QTextCursor(self.document())
        cur.setPosition(start)
        cur.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        cur.mergeCharFormat(self._colour(float(value)))
        if float(value) >= 1.0:
            self._fresh = None


class PostedNotice(QWidget):
    """ "Gepostet" for a moment, with a link to the Spot."""

    def __init__(self):
        flags = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                 | Qt.WindowType.WindowDoesNotAcceptFocus)
        super().__init__(None, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.url = ""
        h = QHBoxLayout(self)
        h.setContentsMargins(18, 10, 14, 10)
        h.setSpacing(12)
        self.label = QLabel(tr("Posted"))
        self.label.setStyleSheet(f"color: {theme.INK}; font-weight: 700; font-size: {theme.TYPE['body']}px;")
        self.link = QLabel()
        self.link.setTextFormat(Qt.TextFormat.RichText)
        self.link.linkActivated.connect(self._open)
        h.addWidget(self.label)
        h.addWidget(self.link)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def show_at(self, centre: QPoint, url: str, label: str = ""):
        self.url = url
        self.label.setText(label or tr("Posted"))
        self.link.setText(f'<a href="{html.escape(url, quote=True)}" style="color: {theme.INK}; '
                          f'text-decoration: underline;">{html.escape(tr("Open the Spot"))}</a>' if url else "")
        self.adjustSize()
        self.move(centre.x() - self.width() // 2, centre.y() - self.height() // 2)
        self.show()
        self.raise_()
        self._timer.start(NOTICE_MS)

    def _open(self, url):
        open_url(url)
        self.hide()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.SIGNAL))
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        p.end()


# --- the window ------------------------------------------------------------------------------

class SpotWindow(QWidget):
    """See the module's doc. cfg: Brepper's settings (the same dict, so a
    sign-in shows at once); save_cfg(): writes them (the Trail used last)."""

    sign_in_requested = pyqtSignal()
    posted = pyqtSignal(str)          # the Spot's address

    def __init__(self, cfg, save_cfg=None, client_factory=None):
        flags = Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        super().__init__(None, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.setWindowTitle(tr("Spot"))
        self.cfg = cfg
        self._save_cfg = save_cfg or (lambda: None)
        self._client_factory = client_factory or (lambda: trail_client.TrailClient.from_config(self.cfg))
        self.runner = Runner(self)
        self.notice = None
        # The Spot being written.
        self.page = {"url": "", "title": "", "host": "", "favicon": None, "image": None}
        self.raw = ""                # the words as dictated (the draft "% gesprochen" compares against)
        self.seconds = 0.0
        self.draft_id = ""           # the server's draft of raw
        self.slug = ""
        self.topic_id = None
        self.topic_chosen = False    # picked by hand: a suggestion no longer changes it
        self.trails = []             # where this account may post (GET /me)
        self.me = None
        self.live = False            # the hotkey is held for this Spot: the words come as heard
        self.busy = False            # the hotkey is held for words at the cursor (dictation_start)
        self.started = 0.0           # when the take began (the time in the head)
        self._prefix = ""            # text kept from before this take (an open or saved Spot)
        self._settled = ""           # the text as the take left it: Esc asks only when it was changed
        self._before_polish = None   # the text before "Schrifttext", for the click that undoes it
        self._ins = None             # (position, length) of the words coming in at the cursor
        self._serial = 0             # each new Spot; an answer for an older one is dropped
        self._posting = False
        self._ended_at = 0.0         # when the last take into this window ended (its Esc is not ours)
        self._previewed = ""         # the address a preview was asked for
        self.thread = None           # the first Spot on this page in this Trail: the words go under it
        self.private = None          # why the page looks private or is a feed ({kind, title, message, hint}): asked before posting
        self._offer = False          # let go on "More …": the menu of Trails opens (offer_trails)

        self._appear = QPropertyAnimation(self, b"windowOpacity", self)
        self._appear.setDuration(APPEAR_MS)
        self._appear.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._appear.finished.connect(self._appear_done)
        self._fading_out = False
        self._clock = QTimer(self)
        self._clock.setInterval(250)
        self._clock.timeout.connect(self._tick)

        self._build()
        self.resize(WIDTH, HEIGHT)

    # -- layout -----------------------------------------------------------------------------
    def _build(self):
        ty = theme.TYPE
        family = theme.heading_family()
        heading = f"font-family: '{family}';" if family else ""
        self.setStyleSheet(f"""
QFrame#spotPage {{ background: {theme.SURFACE_HIGH}; border: 1px solid {theme.LINE}; border-radius: 12px; }}
QFrame#spotPage:hover {{ border-color: {theme.LINE_STRONG}; }}
QLabel#spotPageTitle {{ {heading} color: {theme.TEXT}; font-size: {ty['body'] + 1}px; font-weight: 600; }}
QLabel#spotPageHost {{ color: {theme.TEXT_FAINT}; font-size: {ty['caption']}px; }}
QTextEdit#spotText {{ background: transparent; border: 0; padding: 0; color: {theme.TEXT};
                      font-size: {ty['lead']}px; }}
QToolButton#spotTrail {{ {heading} color: {theme.TEXT}; font-size: {ty['body'] + 1}px; font-weight: 700;
                         background: transparent; border: 0; padding: 2px 4px; }}
QToolButton#spotTrail:hover {{ color: {theme.SIGNAL_BRIGHT}; }}
QToolButton#spotTrail::menu-indicator, QToolButton#spotTopic::menu-indicator {{ image: none; width: 0; }}
QToolButton#spotTopic {{ color: {theme.TEXT_MUTED}; font-size: {ty['caption'] + 1}px; background: {theme.SURFACE_HIGH};
                         border: 1px solid {theme.LINE_STRONG}; border-radius: 12px; padding: 3px 12px; }}
QToolButton#spotTopic[set="true"] {{ color: {theme.SIGNAL}; border-color: {theme.SIGNAL_SOFT};
                                     background: {theme.SIGNAL_SOFT}; }}
QToolButton#spotClose {{ color: {theme.TEXT_FAINT}; background: transparent; border: 0; font-size: 16px;
                         padding: 0 4px; }}
QToolButton#spotClose:hover {{ color: {theme.TEXT}; }}
QLabel#spotClock {{ color: {theme.TEXT_FAINT}; font-size: {ty['caption']}px; }}
QLabel#spotShare {{ color: {theme.TEXT_MUTED}; font-size: {ty['caption'] + 1}px; }}
QLabel#spotNote {{ color: {theme.TEXT_MUTED}; font-size: {ty['caption'] + 1}px; }}
QLabel#spotNote[error="true"] {{ color: {theme.ERROR}; }}
QFrame#spotBanner {{ background: {theme.WARN_SOFT}; border-radius: 10px; }}
QLabel#spotBannerText {{ color: {theme.TEXT}; font-size: {ty['body']}px; }}
QLineEdit#spotAddress {{ background: {theme.INK}; }}
""")
        v = QVBoxLayout(self)
        v.setContentsMargins(22, 16, 18, 18)
        v.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(8)
        self.trail_btn = QToolButton()
        self.trail_btn.setObjectName("spotTrail")
        self.trail_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.trail_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.trail_menu = QMenu(self.trail_btn)
        self.trail_btn.setMenu(self.trail_menu)
        head.addWidget(self.trail_btn)
        head.addStretch()
        self.rec_dot = RecDot()
        self.clock = QLabel()
        self.clock.setObjectName("spotClock")
        head.addWidget(self.rec_dot)
        head.addWidget(self.clock)
        self.close_btn = QToolButton()
        self.close_btn.setObjectName("spotClose")
        self.close_btn.setText("×")
        self.close_btn.setToolTip(tr("Close (the text is kept for the next Spot)"))
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.clicked.connect(self.close)
        head.addWidget(self.close_btn)
        v.addLayout(head)

        self.banner = QFrame()
        self.banner.setObjectName("spotBanner")
        bh = QHBoxLayout(self.banner)
        bh.setContentsMargins(14, 10, 10, 10)
        self.banner_text = QLabel(tr("Sign in to post. You will find your Spots again and can share them. Free, no password; your text stays here."))
        self.banner_text.setTextFormat(Qt.TextFormat.PlainText)
        self.banner_text.setObjectName("spotBannerText")
        self.banner_text.setWordWrap(True)
        self.sign_in_btn = QPushButton(tr("Sign in"))
        self.sign_in_btn.clicked.connect(self._sign_in)
        bh.addWidget(self.banner_text, 1)
        bh.addWidget(self.sign_in_btn)
        v.addWidget(self.banner)

        self.card = PageCard()
        self.card.clicked.connect(self._edit_address)
        v.addWidget(self.card)
        self.thread_note = QLabel()
        self.thread_note.setObjectName("spotNote")
        self.thread_note.setTextFormat(Qt.TextFormat.PlainText)
        self.thread_note.setWordWrap(True)
        self.thread_note.hide()
        v.addWidget(self.thread_note)
        self.private_box = QFrame()
        self.private_box.setObjectName("spotBanner")
        pb = QVBoxLayout(self.private_box)
        pb.setContentsMargins(14, 10, 14, 10)
        self.private_text = QLabel()
        self.private_text.setObjectName("spotBannerText")
        self.private_text.setTextFormat(Qt.TextFormat.PlainText)
        self.private_text.setWordWrap(True)
        pb.addWidget(self.private_text)
        self.private_box.hide()
        v.addWidget(self.private_box)
        self.address = QLineEdit()
        self.address.setObjectName("spotAddress")
        self.address.setPlaceholderText(tr("Paste the page's address here"))
        self.address.editingFinished.connect(self._address_done)
        self.address.hide()
        v.addWidget(self.address)

        self.text = SpotText()
        self.text.setPlaceholderText(tr("What do you think of this page? Hold the hotkey and say it."))
        self.text.textChanged.connect(self._text_changed)
        self.text.submit.connect(self.post)
        v.addWidget(self.text, 1)

        row = QHBoxLayout()
        self.topic_btn = QToolButton()
        self.topic_btn.setObjectName("spotTopic")
        self.topic_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.topic_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.topic_menu = QMenu(self.topic_btn)
        self.topic_btn.setMenu(self.topic_menu)
        row.addWidget(self.topic_btn)
        row.addStretch()
        v.addLayout(row)

        self.note = QLabel()
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        self.note.setObjectName("spotNote")
        self.note.setWordWrap(True)
        self.note.hide()
        v.addWidget(self.note)

        foot = QHBoxLayout()
        foot.setSpacing(10)
        self.share = QLabel()
        self.share.setTextFormat(Qt.TextFormat.PlainText)
        self.share.setObjectName("spotShare")
        self.share.setToolTip(tr("How much of the text was spoken. Trail counts it again when posting."))
        foot.addWidget(self.share)
        foot.addStretch()
        self.polish_btn = QPushButton(tr("Schrifttext"))
        self.polish_btn.setToolTip(tr("Smooths filler words and sentences, keeps your wording. Click again "
                                      "for the text before."))
        self.polish_btn.clicked.connect(self.polish)
        self.post_btn = QPushButton(tr("Post"))
        self.post_btn.setDefault(True)
        self.post_btn.setAutoDefault(False)
        self.post_btn.setToolTip(tr("Post into the Trail (Ctrl+Enter)"))
        self.post_btn.clicked.connect(self.post)
        for b in (self.polish_btn, self.post_btn):
            b.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        foot.addWidget(self.polish_btn)
        foot.addWidget(self.post_btn)
        v.addLayout(foot)
        self._refresh_account_view()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        ground = QColor(theme.SURFACE)
        ground.setAlpha(250)
        p.setPen(QPen(QColor(theme.LINE_STRONG), 1))
        p.setBrush(ground)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 18, 18)
        p.end()

    # -- what the app calls -------------------------------------------------------------------
    def signed_in(self) -> bool:
        return trail_client.signed_in(self.cfg)

    def wants_dictation(self) -> bool:
        """The window has the keyboard and no take of its own runs: the
        hotkey dictates at its cursor (no circle needed)."""
        return self.isVisible() and not self.live and not self._fading_out and self.isActiveWindow()

    def begin(self, url="", title="", at=None, live=True):
        """A new Spot for a take: the page of the window the hotkey was
        pressed in, the words to come. Text of a Spot still open, or kept
        from before, stays at the top. Shown without taking the focus."""
        self._serial += 1
        self._offer = False
        kept = self.toPlainTextKept()
        saved = None if kept else load_draft()
        if saved:
            kept = saved.get("text", "")
            self.raw = saved.get("raw", "")
            self.slug = saved.get("slug") or self.slug
            self.topic_id = saved.get("topic_id")
            self.topic_chosen = bool(self.topic_id)
            if not url and not title:
                url, title = saved.get("url", ""), saved.get("title", "")
        elif not kept:
            self.raw = ""
            self.topic_id = None
            self.topic_chosen = False
        self.draft_id = ""
        self._prefix = (kept.rstrip() + "\n\n") if kept.strip() else ""
        self._before_polish = None
        self.polish_btn.setText(tr("Schrifttext"))      # an answer for the Spot before is dropped (_serial)
        self.live = live
        self.started = time.monotonic()
        self._set_note(tr("Your text from before is kept above.") if kept.strip() else "")
        self.set_page(url, title)
        self.text.setReadOnly(live)
        self.text.setPlainText(self._prefix.rstrip() if self._prefix else "")
        if live:
            self.text.setPlaceholderText(tr("Listening …"))
        self._show_live(live)
        self._refresh_account_view()
        self._load_account()
        self._fit()
        self._appear_at(at)

    def toPlainTextKept(self) -> str:
        """The text of a Spot open now (not posted, not thrown away)."""
        return self.text.toPlainText() if self.isVisible() and not self._fading_out else ""

    def set_live(self, heard):
        """All heard so far in this take (the words the text card shows)."""
        if not self.live:
            return
        self.text.show_heard(self._prefix + heard)
        self._fit()

    def finish(self, raw, seconds=0.0, url="", title="", draft_id="", draft_text=""):
        """The take is over: its words (raw), and the page's address when
        it was read only now. raw None: transcribing failed; the words heard
        so far stay. The window takes the keyboard."""
        if raw is not None:
            words = (draft_text or raw).strip()
            self.raw = (self.raw + " " + words).strip() if self._prefix and self.raw else words
            self.seconds = seconds
            self.draft_id = draft_id if draft_id and not (self._prefix and self.raw != words) else ""
            self.text.setPlainText(self._prefix + raw.strip())
        self.live = False
        self._show_live(False)
        self.text.setReadOnly(False)
        self.text.setPlaceholderText(tr("What do you think of this page? Hold the hotkey and say it."))
        if url and not self.page["url"]:
            self.set_page(url, title or self.page["title"])
        self._settled = self.text.toPlainText()
        self._update_share()
        self._fit()
        if not self.isVisible():
            self._appear_at(None)
        self.raise_()
        self.activateWindow()
        self.text.setFocus()
        self.text.moveCursor(QTextCursor.MoveOperation.End)
        self.address.setVisible(not self.page["url"])      # no address read: a field to paste one
        if self.signed_in():
            self._make_draft()
            self._suggest_topic()
        self._open_offer()

    def take_failed(self, message):
        """The take brought no words (its speech recognition failed or
        refused it, e.g. at its limit for the day): why, here where it was
        spoken."""
        self._set_note(message, error=True)

    def stop_listening(self):
        """The hotkey is let go: the words are being written down."""
        self._show_live(False)
        self.text.setPlaceholderText(tr("Writing down …"))

    def cancel_take(self):
        """The take was thrown away (Esc, too short): what was there before
        it stays; a window opened only for it goes."""
        if not self.live:
            return
        self.live = False
        self._offer = False
        self._show_live(False)
        self.text.setReadOnly(False)
        if not self._prefix.strip():
            self._serial += 1
            self.hide()
            return
        self.text.setPlainText(self._prefix.rstrip())
        self._settled = self.text.toPlainText()
        self._update_share()

    # Dictating into the open window, at its cursor. Nothing changes until
    # words come: the hotkey is also the Ctrl of Ctrl+C, Ctrl+Z, Ctrl+Enter.
    def dictation_start(self):
        cur = self.text.textCursor()
        self._ins = {"pos": cur.selectionStart(), "len": cur.selectionEnd() - cur.selectionStart(),
                     "orig": cur.selectedText().replace("\u2029", "\n"), "joined": False}
        self.busy = True

    def _fit_words(self, words):
        """The words as they go in: a capital at a sentence's start, a space
        where they would stick to the text before or after."""
        text = self.text.toPlainText()
        pos = self._ins["pos"]
        before, after = text[:pos], text[pos + self._ins["len"]:]
        words = core.fit_to_context(words.strip(), before)
        if before and not before[-1].isspace() and words:
            words = " " + words
        if after and not after[0].isspace() and after[0] not in ".,;:!?)" and words:
            words += " "
        return words

    def _put_at_cursor(self, shown):
        """shown in place of what the dictation holds so far (at first the
        marked text): all of it one step for Ctrl+Z."""
        ins = self._ins
        cur = QTextCursor(self.text.document())
        if ins["joined"]:
            cur.joinPreviousEditBlock()
        else:
            cur.beginEditBlock()
        cur.setPosition(ins["pos"])
        cur.setPosition(ins["pos"] + ins["len"], QTextCursor.MoveMode.KeepAnchor)
        cur.insertText(shown)
        cur.endEditBlock()
        ins.update(len=len(shown), joined=True)
        self.text.setTextCursor(cur)

    def dictation_live(self, heard):
        if self.busy and self._ins is not None and heard.strip():
            self._put_at_cursor(self._fit_words(heard))

    def dictation_end(self, text):
        """The words at the cursor; "" when the take was thrown away: what
        was there (the marked text) is back."""
        ins = self._ins
        if ins is not None:
            if text and text.strip():
                self._put_at_cursor(self._fit_words(text))
            elif ins["joined"]:
                self._put_at_cursor(ins["orig"])
        self._ins = None
        self.busy = False
        self._ended_at = time.monotonic()
        if ins is not None and text and text.strip():
            # Spoken too: a new draft with all the words said for this Spot.
            self.raw = (self.raw + " " + text.strip()).strip()
            self.draft_id = ""
            self._update_share()
            if self.signed_in():
                self._make_draft()
        if self.isVisible():
            self.activateWindow()
            self.text.setFocus()

    def account_changed(self):
        """Signed in or out (Settings, or the button here)."""
        self.sign_in_failed("")
        if not self.signed_in():
            self.trails, self.me = [], None
        self._refresh_account_view()
        self._load_account()

    # -- the page --------------------------------------------------------------------------------
    def set_page(self, url, title=""):
        url = (url or "").strip()
        same = url and url == self.page.get("url")
        self.page = dict(self.page if same else {"favicon": None, "image": None},
                         url=url, title=page_title(title) or (self.page.get("title", "") if same else ""),
                         host=host_of(url) if url else "")
        self.card.set_page(self.page["title"], self.page["host"])
        if not same:
            self.card.set_icon(None)
            self.card.set_thumb(None)
            self.private = None
            self._show_private()
        self.address.setText(url)
        self.address.setVisible(not url)
        if url and not same and self.signed_in():
            self._preview(url)
        self._check_thread()

    def _preview(self, url):
        self._previewed = url
        serial = self._serial
        client = self._client_factory()

        def work():
            page = client.page_preview(url)
            icon = client.media(page.get("favicon") or "") if page.get("favicon") else b""
            image = client.media((page.get("image") or {}).get("url") or "") if page.get("image") else b""
            return page, icon, image

        def ok(got):
            if serial != self._serial or self.page.get("url") != url:
                return
            page, icon, image = got
            if page.get("url"):
                self.page["url"] = self._previewed = page["url"]        # normalised by the server
                self.address.setText(page["url"])
            self.page["title"] = page.get("title") or self.page["title"]
            self.page["host"] = page.get("host") or self.page["host"]
            self.card.set_page(self.page["title"], self.page["host"])
            self.card.set_icon(icon or None)
            self.card.set_thumb(image or None)
            self.private = page.get("private") or None
            self._show_private()
            self._fit()

        def fail(e):
            if serial == self._serial and e.code == "token_url":
                self._set_note(str(e), error=True)
        self.runner.call(work, ok, fail)

    def _edit_address(self):
        if self.live:
            return
        self.address.show()
        self.address.setFocus()
        self.address.selectAll()
        self._fit()

    def _address_done(self):
        url = self.address.text().strip()
        if url and "://" not in url:
            url = "https://" + url
        if url != self.page.get("url"):
            self.set_page(url, "")
        if url:
            self.address.hide()
            self._fit()

    # -- account, trails, topics -----------------------------------------------------------------
    def _refresh_account_view(self):
        signed = self.signed_in()
        self.banner.setVisible(not signed)
        self.trail_btn.setVisible(signed and bool(self.trails))
        self._refresh_topics()
        self._update_buttons()

    def _sign_in(self):
        self.sign_in_btn.setEnabled(False)
        self.banner_text.setText(tr("Confirm in the browser that this computer may post. Waiting …"))
        self.sign_in_requested.emit()

    def sign_in_failed(self, message):
        self.sign_in_btn.setEnabled(True)
        self.banner_text.setText(message or tr("Sign in to post. You will find your Spots again and can share them. Free, no password; your text stays here."))

    def _load_account(self):
        if not self.signed_in():
            return
        serial, token = self._serial, self.cfg.get("trail_token")
        client = self._client_factory()

        def ok(answer):
            self.me = answer.get("me") or {}
            self.trails = trail_client.writable_trails(answer)
            trail_client.keep_trails(self.cfg, token, self.trails)
            if self.slug not in [t["slug"] for t in self.trails]:
                self.slug = self.usual_trail()
            self.sign_in_btn.setEnabled(True)
            self._fill_trails()
            self._refresh_account_view()
            self._check_thread()
            self._show_private()
            if self.page["url"] and self._previewed != self.page["url"]:
                self._preview(self.page["url"])
            if serial == self._serial and not self.live and self.text.toPlainText().strip():
                self._suggest_topic()
            if not self.live:
                self._open_offer()

        def fail(e):
            if e.status == 401:
                self._set_note(str(e), error=True)
        self.runner.call(client.me, ok, fail)

    def _trail(self):
        return next((t for t in self.trails if t.get("slug") == self.slug), None)

    def _fill_trails(self):
        self.trail_menu.clear()
        for t in self.trails:
            act = self.trail_menu.addAction(trail_client.trail_name(t))
            act.setCheckable(True)
            act.setChecked(t["slug"] == self.slug)
            act.triggered.connect(lambda _=False, slug=t["slug"]: self.choose_trail(slug))
        t = self._trail()
        self.trail_btn.setText(f"{trail_client.trail_name(t)}  ▾" if t else tr("Choose a Trail ▾"))

    def usual_trail(self) -> str:
        """The Trail the window takes of its own: the one used last, else the first."""
        slugs = [t["slug"] for t in self.trails]
        last = self.cfg.get("trail_last") or ""
        return last if last in slugs else (slugs[0] if slugs else "")

    def show_trail(self, slug):
        """The window on slug's Trail, nothing remembered: the pointer is on
        its piece of Spot's arc on the circle while the hotkey is held."""
        if slug == self.slug:
            return
        self.slug = slug
        self.topic_id, self.topic_chosen = None, False
        self._fill_trails()
        self._check_thread()
        self._show_private()
        self._refresh_topics()
        if not self.live:
            self._suggest_topic()           # (during the take the words are still coming: finish suggests)

    def choose_trail(self, slug):
        """A Trail picked, in the window's menu or on Spot's arc: shown, and the one used last."""
        self.show_trail(slug)
        if self.cfg.get("trail_last") != slug:
            self.cfg["trail_last"] = slug
            self._save_cfg()

    def offer_trails(self):
        """Let go on "More …" of Spot's arc: the menu of Trails opens once
        the window has the keyboard and knows them."""
        self._offer = True
        if not self.live:
            self._open_offer()

    def _open_offer(self):
        if self._offer and self.trails and self.trail_btn.isVisible():
            self._offer = False
            self.trail_menu.popup(self.trail_btn.mapToGlobal(QPoint(0, self.trail_btn.height())))

    def _check_thread(self):
        """Is there a Spot on this page in this Trail already? Then the words
        go under it as a reply (one thread per page and Trail, as the server
        does it), and the window says so before posting."""
        self._set_thread(None)
        url, slug = self.page.get("url") or "", self.slug
        keys = trail_client.page_keys(url) if url else []
        if not (keys and slug and self.signed_in()):
            return
        serial = self._serial
        client = self._client_factory()

        def ok(got):
            now = trail_client.page_keys(self.page.get("url") or "")
            if serial != self._serial or slug != self.slug or not set(now) & set(keys):
                return                          # another Spot, Trail or page by now
            here = [s for s in (got or {}).get("spots") or [] if (s.get("trail") or {}).get("slug") == slug]
            self._set_thread(here[-1] if here else None)       # newest first: the last one began it
        self.runner.call(lambda: client.page_spots(keys[0]), ok, lambda e: None)

    def _set_thread(self, spot):
        self.thread = spot
        if spot:
            who = (spot.get("author") or {}).get("display_name") or (spot.get("author") or {}).get("handle") or ""
            self.thread_note.setText(tr("There is a Spot by {name} on this page in this Trail already. Your words "
                                        "go under it as a reply.", name=who))
        self.thread_note.setVisible(bool(spot))
        if not self._posting:
            self.post_btn.setText(self._post_label())
        self._refresh_topics()
        self._fit()

    def _post_label(self):
        if self._private_shown():
            return tr("Post anyway")
        return tr("Reply") if self.thread else tr("Post")

    def _private_shown(self) -> bool:
        """The page looks private and the Trail is read by others ("Meine Spots" is not), or it
        is a feed, where a post is lost for oneself too, or the server asked."""
        t, p = self._trail(), self.private
        if not p:
            return False
        return p.get("kind") == "feed" or p.get("asked") or not (t and t.get("kind") == "personal")

    def _show_private(self):
        shown = self._private_shown()
        if shown:
            hint = (self.private.get("hint") or "").strip()
            title = (self.private.get("title") or "").strip()
            lines = [(title + ":" if title else tr("Probably private:")) + " "
                     + (self.private.get("message") or "").strip()]
            if hint:
                lines.append(hint)
            lines.append(tr("You can post it anyway.") if self.private.get("kind") == "feed"
                         else tr("You can post it anyway, or take a link everyone can open."))
            self.private_text.setText("\n".join(lines))
        self.private_box.setVisible(shown)
        if not self._posting:
            self.post_btn.setText(self._post_label())

    def _topics(self):
        t = self._trail()
        return sorted((t or {}).get("topics") or [], key=lambda x: x.get("position", 0))

    def _refresh_topics(self):
        topics = self._topics()
        self.topic_btn.setVisible(self.signed_in() and bool(topics) and not self.live and self.thread is None)
        self.topic_menu.clear()
        none = self.topic_menu.addAction(tr("No topic"))
        none.triggered.connect(lambda: self.choose_topic(None))
        self.topic_menu.addSeparator()
        for topic in topics:
            act = self.topic_menu.addAction(topic["name"])
            act.triggered.connect(lambda _=False, tid=topic["id"]: self.choose_topic(tid))
        current = next((x for x in topics if x["id"] == self.topic_id), None)
        if current is None and self.trails:
            self.topic_id = None             # not a topic of this Trail (the Trails are known by now)
        self.topic_btn.setText(tr("Topic: {name}", name=current["name"]) + "  ▾" if current
                               else tr("No topic") + "  ▾")
        self.topic_btn.setProperty("set", current is not None)
        self.topic_btn.style().unpolish(self.topic_btn)
        self.topic_btn.style().polish(self.topic_btn)

    def choose_topic(self, topic_id):
        self.topic_id = topic_id
        self.topic_chosen = True
        self._refresh_topics()

    def _suggest_topic(self):
        """The server's model picks a topic; never with "Only my own models" (then it is picked by hand)."""
        text = self.text.toPlainText().strip()
        if self.topic_chosen or not text or not self.slug or not self._topics() or not self.signed_in():
            return
        if self.cfg.get("trail_own_models"):
            return
        serial, slug = self._serial, self.slug
        client = self._client_factory()

        def ok(topic_id):
            if serial == self._serial and slug == self.slug and not self.topic_chosen:
                self.topic_id = topic_id
                self._refresh_topics()
        self.runner.call(lambda: client.suggest_topic(slug, text, self.page["url"], self.page["title"]), ok,
                         lambda e: None)

    # -- the text --------------------------------------------------------------------------------
    def _text_changed(self):
        if self.live:
            return
        self._update_share()
        self._update_buttons()
        self._fit()

    def _update_share(self):
        text = self.text.toPlainText()
        if not self.raw or not text.strip():
            self.share.setText("")
            return
        self.share.setText(tr("{n} % spoken", n=trail_client.spoken_share(self.raw, text)))

    def _update_buttons(self):
        has_text = bool(self.text.toPlainText().strip())
        signed = self.signed_in()
        self.post_btn.setEnabled(signed and has_text and not self.live and not self._posting)
        self.polish_btn.setEnabled(signed and (has_text or self._before_polish is not None) and not self.live
                                   and not self._posting)

    def _set_note(self, text, error=False):
        self.note.setText(text)
        self.note.setProperty("error", bool(error))
        self.note.style().unpolish(self.note)
        self.note.style().polish(self.note)
        self.note.setVisible(bool(text))

    def _make_draft(self):
        """POST /drafts with the words as dictated, before any editing."""
        if self.draft_id or not self.raw:
            return
        serial, raw = self._serial, self.raw
        client = self._client_factory()

        def ok(draft_id):
            if serial == self._serial and raw == self.raw and not self.draft_id:
                self.draft_id = draft_id
        self.runner.call(lambda: client.create_draft(raw, self.seconds or None), ok, lambda e: None)

    def polish(self):
        """ "Schrifttext": the person's own written-text model smooths the
        text, else (off, not ready, failed) the server, unless "Only my own
        models" is on; a second click brings the text before back."""
        if self._before_polish is not None:
            self._replace_text(self._before_polish)
            self._before_polish = None
            self.polish_btn.setText(tr("Schrifttext"))
            self._update_buttons()
            return
        text = self.text.toPlainText().strip()
        if not text:
            return
        cfg = self.cfg
        own_only = bool(cfg.get("trail_own_models"))
        if own_only and not cfg.get("polish_enabled"):
            self._set_note(tr("Schrifttext needs a model of your own (Settings > Written text): you switched off the "
                              "server's models (Settings > General > Trail)."), error=True)
            return
        self.polish_btn.setEnabled(False)
        self.polish_btn.setText(tr("Writing …"))
        serial = self._serial
        client = self._client_factory()

        def work():
            t1 = time.monotonic()
            try:
                smooth = own_text(cfg, text)
            except Exception as e:      # noqa: BLE001 — not ready, an error, too slow
                core.log.info("Schrifttext: own model not used after %.1fs (%s)%s", time.monotonic() - t1,
                              str(e)[:120], "" if own_only else ", asking Trail")
                smooth = None
            if smooth is None and own_only:
                raise trail_client.TrailError(tr("Your written-text model is not ready right now, and you switched "
                                                 "off the server's models (Settings > General > Trail)."), "own_model")
            if smooth is None:
                return client.polish(text)
            core.log.info("Schrifttext with the own model: %d -> %d chars in %.1fs", len(text), len(smooth),
                          time.monotonic() - t1)
            return smooth

        def ok(smooth):
            if serial != self._serial:
                return
            self._before_polish = self.text.toPlainText()
            self._replace_text(smooth)
            self.polish_btn.setText(tr("Text before"))
            self._set_note("")
            self._update_buttons()

        def fail(e):
            if serial != self._serial:
                return                      # another Spot by now: not its note
            self.polish_btn.setText(tr("Schrifttext"))
            self._update_buttons()
            if e.status == 503 or e.code == "unavailable":
                self._set_note(tr("Schrifttext is not available right now."), error=True)
            else:
                self._set_note(str(e), error=True)
        self.runner.call(work, ok, fail)

    def _replace_text(self, text):
        """The whole text replaced as one step Ctrl+Z can undo."""
        cur = QTextCursor(self.text.document())
        cur.beginEditBlock()
        cur.select(QTextCursor.SelectionType.Document)
        cur.insertText(text)
        cur.endEditBlock()
        self.text.setTextCursor(cur)

    # -- posting ---------------------------------------------------------------------------------
    def post(self):
        if self._posting or self.live or self.busy:
            return
        if not self.signed_in():
            self.banner.show()
            return
        url = self.page["url"] or self.address.text().strip()
        text = self.text.toPlainText().strip()
        if not url:
            self._set_note(tr("Add the page's address first."), error=True)
            self._edit_address()
            return
        if not text:
            self._set_note(tr("Say or write something about the page first."), error=True)
            return
        if not self.slug:
            self._set_note(tr("Choose a Trail first."), error=True)
            return
        self._posting = True
        self.post_btn.setText(tr("Posting …"))
        self._update_buttons()
        self._set_note("")
        slug, topic, raw, draft, seconds = self.slug, self.topic_id, self.raw, self.draft_id, self.seconds
        confirm = self._private_shown()          # the warning was shown: "Post anyway" was clicked
        client = self._client_factory()

        def work():
            draft_id = draft
            if not draft_id and raw:
                draft_id = client.create_draft(raw, seconds or None)
            try:
                spot = client.post_spot(slug, url, text, draft_id or None, topic, confirm_private=confirm)
            except trail_client.TrailError as e:
                # A draft older than an hour is gone on the server: once more with a new one.
                if not (draft_id and raw and e.status in (404, 422) and e.code in ("not_found", "invalid")):
                    raise
                spot = client.post_spot(slug, url, text, client.create_draft(raw, seconds or None), topic,
                                        confirm_private=confirm)
            return client.spot_url(spot), bool(spot.get("threaded"))

        def ok(got):
            spot_url, threaded = got
            self._posting = False
            self.post_btn.setText(self._post_label())
            self.cfg["trail_last"] = slug
            self._save_cfg()
            forget_draft()
            self._reset()
            self.posted.emit(spot_url)
            self._show_notice(spot_url, threaded)
            self._fade_out()

        def fail(e):
            self._posting = False
            if e.code == "private_page":       # the server saw what the preview had not: ask now, in any Trail
                self.private = {"message": str(e), "asked": True}
                self._show_private()
                self._update_buttons()
                self._fit()
                return
            self.post_btn.setText(self._post_label())
            self._update_buttons()
            self._set_note(str(e), error=True)
            if e.status == 401:
                self.banner.show()
        self.runner.call(work, ok, fail)

    def _show_notice(self, url, threaded=False):
        if self.notice is None:
            self.notice = PostedNotice()
        self.notice.show_at(self.geometry().center(), url, tr("Added as a reply") if threaded else tr("Posted"))

    def _reset(self):
        """Posted or thrown away: nothing of it stays."""
        self._serial += 1
        self.raw = ""
        self.draft_id = ""
        self.topic_id, self.topic_chosen = None, False
        self._prefix = self._settled = ""
        self._before_polish = None
        self._ins = None
        self.busy = self.live = False
        self.polish_btn.setText(tr("Schrifttext"))
        self.text.blockSignals(True)
        self.text.clear()
        self.text.blockSignals(False)
        self._set_note("")
        self.thread = None
        self.thread_note.hide()
        self.private = None
        self.private_box.hide()

    def discard(self):
        forget_draft()
        self._reset()
        self._fade_out()

    # -- keys, closing ---------------------------------------------------------------------------
    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            if self.live or self.busy or time.monotonic() - self._ended_at < 0.6:
                return                    # Esc ends the take; the window stays
            if self.address.hasFocus() and self.page["url"]:
                self.address.setText(self.page["url"])
                self.address.hide()
                self.text.setFocus()
                return
            edited = self.text.toPlainText().strip() not in ("", self._settled.strip())
            if edited and not self.confirm_discard():
                return
            self.discard()
            return
        if (e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                and e.modifiers() & Qt.KeyboardModifier.ControlModifier):
            self.post()
            return
        super().keyPressEvent(e)

    def confirm_discard(self) -> bool:
        from PyQt6.QtWidgets import QMessageBox
        return theme.ask(self, tr("Spot"), tr("Throw this Spot away? Your changes to the text are lost.")) \
            == QMessageBox.StandardButton.Yes

    def closeEvent(self, e):
        """Closed by hand: the Spot is kept for the next one."""
        self.save_draft()
        self._serial += 1
        super().closeEvent(e)

    def save_draft(self):
        text = self.text.toPlainText()
        if not text.strip() or not self.isVisible() or self._fading_out:
            return
        save_draft({"url": self.page["url"], "title": self.page["title"], "text": text, "raw": self.raw,
                    "slug": self.slug, "topic_id": self.topic_id if self.topic_chosen else None})

    # -- showing ----------------------------------------------------------------------------------
    def _show_live(self, on):
        self.rec_dot.setVisible(on)
        self.clock.setVisible(on)
        self._refresh_topics()
        if on:
            self._tick()
            self._clock.start()
        else:
            self._clock.stop()
        self._update_buttons()

    def _tick(self):
        secs = max(0, int(time.monotonic() - self.started))
        self.clock.setText(f"{secs // 60}:{secs % 60:02d}")

    def _screen(self, at=None):
        return (QGuiApplication.screenAt(at) if at is not None else None) or self.screen() or \
            QGuiApplication.primaryScreen()

    def _fit(self):
        """As high as the text needs, from HEIGHT up to MAX_SCREEN_SHARE of
        the screen; past that the text scrolls."""
        g = self._screen(self.geometry().center()).availableGeometry()
        doc_h = self.text.document().size().height()
        room = max(60, self.text.height())
        want = self.height() + max(0, int(doc_h) + 16 - room)
        top = int(g.height() * MAX_SCREEN_SHARE)
        h = max(HEIGHT, min(want, top))
        if h != self.height():
            self.resize(WIDTH, h)
            if self.isVisible() and self.geometry().bottom() > g.bottom():
                self.move(self.x(), max(g.top(), g.bottom() - h))

    def _appear_at(self, at):
        g = self._screen(at).availableGeometry()
        if not self.isVisible():
            c = at if at is not None else g.center()
            x = min(max(c.x() - self.width() // 2, g.left() + 8), g.right() - self.width() - 8)
            y = min(max(c.y() - self.height() // 2, g.top() + 8), g.bottom() - self.height() - 8)
            self.move(x, y)
            self._fading_out = False
            self.setWindowOpacity(0.0)
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
            self.show()
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, False)
            self._appear.stop()
            self._appear.setStartValue(0.0)
            self._appear.setEndValue(1.0)
            self._appear.start()
        elif self._fading_out:
            self._fading_out = False
            self._appear.stop()
            self.setWindowOpacity(1.0)
        self.raise_()

    def _fade_out(self):
        if not self.isVisible():
            return
        self._fading_out = True
        self._appear.stop()
        self._appear.setStartValue(self.windowOpacity())
        self._appear.setEndValue(0.0)
        self._appear.start()

    def _appear_done(self):
        if self._fading_out:
            self._fading_out = False
            self.hide()
            self.setWindowOpacity(1.0)


# --- the Spot kept on disk -------------------------------------------------------------------------

def save_draft(data):
    try:
        DRAFT_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = DRAFT_PATH.with_name(DRAFT_PATH.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)     # your words: private
        with open(fd, "w", encoding="utf-8") as f:
            json.dump(dict(data, saved_at=time.time()), f, ensure_ascii=False)
        os.replace(tmp, DRAFT_PATH)
    except OSError:
        core.log.exception("could not keep the Spot")


def load_draft():
    try:
        data = json.loads(DRAFT_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and (data.get("text") or "").strip() else None


def forget_draft():
    try:
        DRAFT_PATH.unlink()
    except FileNotFoundError:
        pass
    except OSError:
        core.log.exception("could not remove the kept Spot")
