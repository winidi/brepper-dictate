"""Spots on the page in front (Brepper Trail): while a browser page that
holds Spots in one of your Trails is in front, a small sign shows at the
browser's top right ("2 Spots · KI und Alltag"); a click opens a window with
the Spots and their replies, where a reply can be typed or said.

How it knows, without telling anyone which pages are visited:
    - every five minutes it fetches the fingerprints of all pages with Spots
      in your Trails (GET /me/page-keys; unchanged: 304, nothing sent);
    - every second it looks which window is in front (wm.front_window: about
      2 ms); only when that is a browser whose title changed does it read
      the tab's address (wm.front_url: the browser's session file,
      browser_session.py) and turn it into fingerprints (trail_client.page_keys);
    - only when one of them is in the list does it ask Trail for that page's
      Spots (GET /me/page-spots/<fingerprint>).
So the server learns of a visit only to a page that already is in your
Trails. Off with Settings > Trail, and when not signed in; only where the
desktop lets Brepper see the window in front (X11, Windows).
"""
import html
import os
import threading
import time
from datetime import datetime, timezone

from PyQt6.QtCore import QObject, QPoint, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QGuiApplication, QPainter, QTextCursor
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy,
                             QToolButton, QVBoxLayout, QWidget)

import a11y_url
import core
import theme
import trail_client
import wm
from i18n import tr
from spot_window import Runner, host_of, open_url, page_title

INTERVAL_MS = 1000           # how often the window in front is looked at
INDEX_EVERY_S = 300          # the list of fingerprints, fetched again
INDEX_RETRY_S = 60           # after a failed fetch
SETTLE_S = 8                 # after a page change its address is read again for this long:
                             # the browser writes the navigation to its session file ~2.5 s late
SPOTS_FRESH_S = 60           # a page's Spots, kept this long before asking again
DIM_AFTER_MS = 6000          # the sign gets quieter after a while
WIN_W, WIN_H = 460, 640


def to_logical(x, y):
    """Screen pixels (xdotool, GetWindowRect) to Qt's coordinates on that screen."""
    for s in QGuiApplication.screens():
        g = s.geometry()
        dpr = s.devicePixelRatio() or 1.0
        if g.x() <= x < g.x() + g.width() * dpr and g.y() <= y < g.y() + g.height() * dpr:
            return QPoint(int(g.x() + (x - g.x()) / dpr), int(g.y() + (y - g.y()) / dpr))
    return QPoint(int(x), int(y))


def ago(stamp, now=None) -> str:
    """ "vor 5 Min." for an ISO time from the server."""
    try:
        t = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return ""
    now = now or datetime.now(timezone.utc)
    s = max(0, int((now - t).total_seconds()))
    if s < 60:
        return tr("just now")
    if s < 3600:
        return tr("{n} min ago", n=s // 60)
    if s < 86400:
        return tr("{n} h ago", n=s // 3600)
    if s < 2 * 86400:
        return tr("yesterday")
    if s < 30 * 86400:
        return tr("{n} days ago", n=s // 86400)
    return t.astimezone().strftime("%d.%m.%Y")


def sign_text(data) -> str:
    spots = data.get("spots") or []
    n = len(spots)
    count = tr("1 Spot") if n == 1 else tr("{n} Spots", n=n)
    trails = []
    for s in spots:
        name = ((s.get("trail") or {}).get("name") or "").strip()
        if name and name not in trails:
            trails.append(name)
    if not trails:
        return count
    where = trails[0] if len(trails) == 1 else tr("{name} and {n} more", name=trails[0], n=len(trails) - 1)
    return f"{count} · {where}"


# --- watching ----------------------------------------------------------------------------------

class PageWatch(QObject):
    """found(data): a page with Spots came to the front, data = {key, url,
    title, front (wm.FrontWindow), page, spots}; moved(front): the same page,
    its window moved; gone(): no such page in front any more."""

    found = pyqtSignal(object)
    moved = pyqtSignal(object)
    gone = pyqtSignal()
    _looked = pyqtSignal(object)
    _indexed = pyqtSignal(object)

    def __init__(self, cfg, backend=None, client_factory=None, clock=time.monotonic, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.backend = backend or wm.get_backend()
        self._client_factory = client_factory or (lambda: trail_client.TrailClient.from_config(self.cfg))
        self.clock = clock
        self.sync = False                   # tests: look and fetch on the caller's thread
        self.own_pid = os.getpid()
        self.keys = set()
        self._etag = ""
        self._index_due = 0.0
        self._index_busy = False
        self._busy = False
        self._sig = None                    # (window, title) looked at last
        self._sig_since = 0.0
        self.shown_key = None               # the page whose Spots are shown
        self.dismissed = set()              # pages the sign was closed for (until Brepper restarts)
        self._cache = {}                    # key -> (when, data)
        self._timer = QTimer(self)
        self._timer.setInterval(INTERVAL_MS)
        self._timer.timeout.connect(self.tick)
        self._looked.connect(self._on_looked)
        self._indexed.connect(self._on_indexed)

    # -- on / off ------------------------------------------------------------------------------
    def wanted(self) -> bool:
        return (bool(self.backend.can_watch) and trail_client.signed_in(self.cfg)
                and bool(self.cfg.get("trail_page_spots", True)))

    def update(self):
        """After a sign-in or out or a change in the settings."""
        if self.wanted():
            if not self._timer.isActive():
                core.log.info("page watch: on")
                self._timer.start()
            self.refresh_index()
        else:
            if self._timer.isActive():
                core.log.info("page watch: off")
            self._timer.stop()
            self.keys, self._etag, self._cache = set(), "", {}
            self._sig = None
            self._hide()

    def refresh_index(self):
        """Fetch the fingerprints now (after posting a Spot or signing in)."""
        self._index_due = 0.0
        self._cache = {}
        if self.wanted():
            self._fetch_index()

    def forget(self, key):
        """A reply or a Spot was posted on this page: ask again next time."""
        self._cache.pop(key, None)

    def dismiss(self):
        if self.shown_key:
            self.dismissed.add(self.shown_key)
        self._hide()

    # -- the list of fingerprints -------------------------------------------------------------
    def _fetch_index(self):
        if self._index_busy:
            return
        self._index_busy = True
        etag = self._etag
        client = self._client_factory()

        def work():
            try:
                keys, new_etag = client.page_index(etag)
                result = {"keys": keys, "etag": new_etag}
            except trail_client.TrailError as e:
                result = {"error": e}
            except Exception as e:          # noqa: BLE001
                core.log.warning("page watch: index failed: %s", type(e).__name__)
                result = {"error": e}
            if self.sync:
                self._on_indexed(result)
            else:
                try:
                    self._indexed.emit(result)
                except RuntimeError:            # Brepper is quitting: the watch is gone
                    pass
        self._run(work)

    def _on_indexed(self, result):
        self._index_busy = False
        if "error" in result:
            self._index_due = self.clock() + INDEX_RETRY_S
            err = result["error"]
            core.log.info("page watch: fingerprints not fetched (%s)", getattr(err, "code", "") or type(err).__name__)
            return
        self._index_due = self.clock() + INDEX_EVERY_S
        if result["keys"] is not None:
            self.keys = set(result["keys"])
            self._etag = result["etag"]
            self._sig = None               # look at the page in front again with the new list
            core.log.info("page watch: %d pages with Spots", len(self.keys))

    # -- every second ---------------------------------------------------------------------------
    def tick(self):
        if not self.wanted():
            return
        if self.clock() >= self._index_due:
            self._fetch_index()
        if self._busy:
            return
        self._busy = True
        sig, since, keys, now = self._sig, self._sig_since, self.keys, self.clock()
        cache = dict(self._cache)

        def work():
            try:
                result = self._look(sig, since, keys, now, cache)
            except Exception as e:          # noqa: BLE001 — never stops the watch
                core.log.warning("page watch: look failed: %s", type(e).__name__)
                result = {"kind": "none"}
            if self.sync:
                self._on_looked(result)
            else:
                try:
                    self._looked.emit(result)
                except RuntimeError:            # Brepper is quitting: the watch is gone
                    pass
        self._run(work)

    def _look(self, sig, since, keys, now, cache):
        """Worker thread: what is in front, and its Spots when it has some."""
        front = self.backend.front_window()
        if front is None:
            return {"kind": "none"}
        if front.pid == self.own_pid:
            return {"kind": "own"}          # Brepper's own window (the Spots window): leave all as it is
        if not a11y_url.is_browser(front.app_name):
            return {"kind": "other"}
        new_sig = (front.wid, front.title)
        if new_sig == sig and now - since > SETTLE_S:
            return {"kind": "same", "front": front, "sig": new_sig}
        url = self.backend.front_url(front) if keys else ""
        hit = next((k for k in trail_client.page_keys(url) if k in keys), None) if url else None
        result = {"kind": "page", "front": front, "sig": new_sig, "url": url, "key": hit}
        if hit:
            got = cache.get(hit)
            if got is not None and now - got[0] < SPOTS_FRESH_S:
                result["data"] = got[1]
            else:
                try:
                    result["data"] = self._client_factory().page_spots(hit)
                    result["fetched"] = True
                except trail_client.TrailError as e:
                    core.log.info("page watch: Spots not fetched (%s)", e.code or e.status)
                    result["key"] = None
        return result

    def _on_looked(self, r):
        self._busy = False
        kind = r["kind"]
        if kind in ("none", "own"):
            return
        if kind == "other":
            self._sig = None
            self._hide()
            return
        if r["sig"] != self._sig:
            self._sig, self._sig_since = r["sig"], self.clock()
        if kind == "same":
            if self.shown_key:
                self.moved.emit(r["front"])
            return
        key = r.get("key")
        data = r.get("data")
        if key and data is not None and r.get("fetched"):
            self._cache[key] = (self.clock(), data)
        if not key or not (data or {}).get("spots") or key in self.dismissed:
            if not r["url"] and self.clock() - self._sig_since <= SETTLE_S and self.shown_key:
                return                      # the address is not in the session file yet: wait
            self._hide()
            return
        if key == self.shown_key:
            self.moved.emit(r["front"])
            return
        self.shown_key = key
        core.log.info("page watch: %d Spots on the page in front", len(data["spots"]))
        self.found.emit({"key": key, "url": r["url"], "title": page_title(r["front"].title),
                         "front": r["front"], "page": data.get("page"), "spots": data["spots"]})

    def _hide(self):
        if self.shown_key is not None:
            self.shown_key = None
            self.gone.emit()

    def _run(self, work):
        if self.sync:
            work()
        else:
            threading.Thread(target=work, daemon=True, name="page-watch").start()


# --- the sign at the browser ---------------------------------------------------------------------

class PageSign(QWidget):
    """ "2 Spots · KI und Alltag" at the browser window's top right; never takes the focus."""

    opened = pyqtSignal()
    closed = pyqtSignal()

    def __init__(self):
        flags = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                 | Qt.WindowType.WindowDoesNotAcceptFocus)
        super().__init__(None, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.setWindowTitle(tr("Spots on this page"))
        h = QHBoxLayout(self)
        h.setContentsMargins(14, 7, 8, 7)
        h.setSpacing(6)
        self.dot = QLabel("●")
        self.dot.setStyleSheet(f"color: {theme.INK}; font-size: 10px;")
        self.label = QLabel()
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setStyleSheet(f"color: {theme.INK}; font-weight: 700; font-size: {theme.TYPE['body']}px;")
        self.close_btn = QToolButton()
        self.close_btn.setText("×")
        self.close_btn.setToolTip(tr("Hide for this page"))
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.setStyleSheet(f"QToolButton {{ color: {theme.INK}; background: transparent; border: 0; "
                                     f"font-size: 15px; padding: 0 4px; }}")
        self.close_btn.clicked.connect(self.closed.emit)
        h.addWidget(self.dot)
        h.addWidget(self.label)
        h.addWidget(self.close_btn)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._dim = QTimer(self)
        self._dim.setSingleShot(True)
        self._dim.timeout.connect(lambda: self.setWindowOpacity(0.72))
        self._front = None

    def show_for(self, data):
        self.label.setText(sign_text(data))
        first = (data.get("spots") or [{}])[0]
        who = (first.get("author") or {}).get("display_name") or ""
        text = (first.get("text") or "").strip().replace("\n", " ")
        self.setToolTip(theme.plain_tip(f"{who}: {text[:140]}" if who else text[:140]))
        self.adjustSize()
        self.setWindowOpacity(1.0)
        self.place(data["front"])
        self.show()
        self.raise_()
        self._dim.start(DIM_AFTER_MS)

    def place(self, front):
        """Under the browser's toolbar, at its right edge."""
        self._front = front
        if front is None or front.w <= 0:
            screen = QGuiApplication.primaryScreen().availableGeometry()
            self.move(screen.right() - self.width() - 24, screen.top() + 96)
            return
        top_left = to_logical(front.x, front.y)
        bottom_right = to_logical(front.x + front.w - 1, front.y + front.h - 1)
        self.move(bottom_right.x() - self.width() - 20, top_left.y() + 92)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.opened.emit()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.SIGNAL))
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        p.end()


# --- the window with the Spots and their replies ------------------------------------------------

class ReplyBox(QPlainTextEdit):
    submit = pyqtSignal()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.submit.emit()
            return
        super().keyPressEvent(e)


def bring_up(win):
    """Into view without taking the keyboard. raise_() alone does not do it: GNOME ignores it from
    a window shown without activation once the browser was clicked after it (mutter: "Ignoring
    xconfigure stacking request"); "always on top" on and off again lifts it there. On Windows the
    same with SetWindowPos, the usual way to lift a window without activating it."""
    win.raise_()
    platform = QGuiApplication.platformName()
    if platform == "xcb" and win.windowHandle() is not None:
        handle = win.windowHandle()
        flags = handle.flags()
        handle.setFlags(flags | Qt.WindowType.WindowStaysOnTopHint)
        handle.setFlags(flags)
    elif platform == "windows":
        import ctypes
        from ctypes import wintypes
        set_pos = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                     ctypes.c_int, ctypes.c_int, wintypes.UINT)(("SetWindowPos", ctypes.windll.user32))
        keep = 0x0001 | 0x0002 | 0x0010                 # SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE
        for after in (-1, -2):                          # HWND_TOPMOST, HWND_NOTOPMOST
            set_pos(int(win.winId()), after, 0, 0, 0, 0, keep)


class PageSpotsWindow(QWidget):
    """The Spots of one page, newest first, each with its replies; one reply
    box at a time. The hotkey pressed while it has the keyboard puts the
    words into that box (gui.py: wants_dictation / dictation_*).

    A tool window: it comes and goes with its page (gui.py), and GNOME
    announces an ordinary window that appears without the keyboard with a
    banner ("… is ready") each time; a tool window it does not."""

    new_spot = pyqtSignal(str, str)     # url, title: open the Spot window for this page
    replied = pyqtSignal(str)           # the page's fingerprint
    closed = pyqtSignal(str)            # closed by hand: the page's fingerprint

    def __init__(self, cfg, client_factory=None):
        super().__init__(None, Qt.WindowType.Tool)
        self.cfg = cfg
        self._client_factory = client_factory or (lambda: trail_client.TrailClient.from_config(self.cfg))
        self.runner = Runner(self)
        self.data = {}
        self.box = None                 # the open ReplyBox
        self.box_spot = None            # the Spot it answers
        self.box_note = None
        self.box_send = None
        self._ins = None
        self.busy = False
        self.resize(WIN_W, WIN_H)
        self._build()

    def _build(self):
        ty = theme.TYPE
        family = theme.heading_family()
        heading = f"font-family: '{family}';" if family else ""
        self.setStyleSheet(f"""
PageSpotsWindow, QWidget#psBody {{ background: {theme.INK}; }}
QLabel {{ color: {theme.TEXT}; }}
QLabel#psTitle {{ {heading} font-size: {ty['title']}px; font-weight: 700; }}
QLabel#psHost, QLabel#psMeta, QLabel#psHint {{ color: {theme.TEXT_FAINT}; font-size: {ty['caption']}px; }}
QLabel#psText {{ font-size: {ty['lead']}px; }}
QLabel#psReply {{ font-size: {ty['body']}px; color: {theme.TEXT_MUTED}; }}
QLabel#psError {{ color: {theme.ERROR}; font-size: {ty['caption'] + 1}px; }}
QFrame#psCard {{ background: {theme.SURFACE}; border: 1px solid {theme.LINE}; border-radius: 14px; }}
QFrame#psReplies {{ border-left: 2px solid {theme.LINE_STRONG}; }}
QPlainTextEdit {{ background: {theme.SURFACE_HIGH}; color: {theme.TEXT}; border: 1px solid {theme.LINE_STRONG};
                  border-radius: 10px; padding: 6px; font-size: {ty['body'] + 1}px; }}
QToolButton#psLink {{ color: {theme.SIGNAL}; background: transparent; border: 0; padding: 2px 0;
                      font-size: {ty['caption'] + 1}px; }}
QToolButton#psLink:hover {{ color: {theme.SIGNAL_BRIGHT}; }}
QScrollArea {{ border: 0; background: transparent; }}
""")
        v = QVBoxLayout(self)
        v.setContentsMargins(20, 18, 20, 16)
        v.setSpacing(10)
        self.title = QLabel()
        self.title.setObjectName("psTitle")
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setWordWrap(True)
        self.host = QLabel()
        self.host.setObjectName("psHost")
        self.host.setTextFormat(Qt.TextFormat.PlainText)
        v.addWidget(self.title)
        head = QHBoxLayout()
        head.addWidget(self.host)
        head.addStretch()
        self.new_btn = QPushButton(tr("New Spot on this page"))
        self.new_btn.clicked.connect(lambda: self.new_spot.emit(self.data.get("url") or "", self.data.get("title") or ""))
        head.addWidget(self.new_btn)
        v.addLayout(head)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        v.addWidget(self.scroll, 1)

    # -- showing ----------------------------------------------------------------------------------
    def show_page(self, data, near=None, focus=True):
        """data as PageWatch.found gives it; near: the browser window
        (wm.FrontWindow); focus: False when it opens by itself (the
        browser keeps the keyboard)."""
        if not (self.replying() and data.get("key") == self.data.get("key")):   # a reply begun here stays
            self.data = dict(data)
            self._render()
        if not self.isVisible() and near is not None and near.w > 0:
            right = to_logical(near.x + near.w - 1, near.y)
            top = to_logical(near.x, near.y)
            self.move(max(0, right.x() - WIN_W - 24), top.y() + 130)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, not focus)
        self.show()
        if focus:
            self.raise_()
            self.activateWindow()
        else:
            bring_up(self)

    def replying(self) -> bool:
        """A reply under way: words in the box, or the hotkey putting them there."""
        return self.box is not None and (self.busy or bool(self.box.toPlainText().strip()))

    def closeEvent(self, e):
        if e.spontaneous():             # its × or Alt+F4; Quit and the end of the session close it unasked
            self.closed.emit(self.data.get("key") or "")

    def _render(self):
        page = self.data.get("page") or {}
        title = (page.get("title") or self.data.get("title") or "").strip()
        url = self.data.get("url") or page.get("url") or ""
        self.title.setText(title or host_of(url))
        self.host.setText(page.get("host") or host_of(url))
        self.setWindowTitle(tr("Spots: {title}", title=(title or host_of(url))[:60]))
        body = QWidget()
        body.setObjectName("psBody")
        col = QVBoxLayout(body)
        col.setContentsMargins(0, 4, 6, 4)
        col.setSpacing(12)
        self.box = self.box_spot = self.box_note = self.box_send = None
        self._links = self._client_factory()
        for spot in self.data.get("spots") or []:
            col.addWidget(self._card(spot))
        col.addStretch()
        self.scroll.setWidget(body)

    def _meta(self, who, when, trail=""):
        name = html.escape((who or {}).get("display_name") or "")
        handle = html.escape((who or {}).get("handle") or "")
        bits = [f"<b style='color:{theme.TEXT}'>{name}</b>" + (f" @{handle}" if handle else "")]
        if trail:
            bits.append(html.escape(trail))
        if when:
            bits.append(html.escape(when))
        label = QLabel(" · ".join(bits))
        label.setObjectName("psMeta")
        label.setTextFormat(Qt.TextFormat.RichText)
        return label

    def _card(self, spot):
        card = QFrame()
        card.setObjectName("psCard")
        v = QVBoxLayout(card)
        v.setContentsMargins(14, 12, 14, 10)
        v.setSpacing(6)
        v.addWidget(self._meta(spot.get("author"), ago(spot.get("created_at")),
                               (spot.get("trail") or {}).get("name") or ""))
        text = QLabel(spot.get("text") or "")
        text.setObjectName("psText")
        text.setTextFormat(Qt.TextFormat.PlainText)
        text.setWordWrap(True)
        text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        v.addWidget(text)
        replies = spot.get("replies") or []
        if replies:
            box = QFrame()
            box.setObjectName("psReplies")
            rv = QVBoxLayout(box)
            rv.setContentsMargins(12, 2, 0, 2)
            rv.setSpacing(6)
            for r in replies:
                rv.addWidget(self._meta(r.get("author"), ago(r.get("created_at"))))
                t = QLabel(r.get("text") or "")
                t.setObjectName("psReply")
                t.setTextFormat(Qt.TextFormat.PlainText)
                t.setWordWrap(True)
                t.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                rv.addWidget(t)
            v.addWidget(box)
        actions = QHBoxLayout()
        reply_btn = QToolButton()
        reply_btn.setObjectName("psLink")
        reply_btn.setText(tr("Reply"))
        reply_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        web_btn = QToolButton()
        web_btn.setObjectName("psLink")
        web_btn.setText(tr("Open in the browser"))
        web_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        link = self._links.spot_url(spot)
        web_btn.clicked.connect(lambda _=False, u=link: u and open_url(u))
        web_btn.setVisible(bool(link))
        actions.addWidget(reply_btn)
        actions.addSpacing(14)
        actions.addWidget(web_btn)
        actions.addStretch()
        v.addLayout(actions)
        slot = QVBoxLayout()
        v.addLayout(slot)
        reply_btn.clicked.connect(lambda _=False, s=spot, sl=slot: self._open_box(s, sl))
        return card

    def _open_box(self, spot, slot):
        if self.box is not None and self.box_spot is spot:
            self.box.setFocus()
            return
        self._close_box()
        wrap = QWidget()
        wv = QVBoxLayout(wrap)
        wv.setContentsMargins(0, 4, 0, 0)
        wv.setSpacing(6)
        box = ReplyBox()
        box.setPlaceholderText(tr("Write a reply, or hold the hotkey and say it."))
        box.setFixedHeight(84)
        box.submit.connect(self.send)
        row = QHBoxLayout()
        hint = QLabel(tr("Ctrl+Enter sends"))
        hint.setObjectName("psHint")
        note = QLabel()
        note.setObjectName("psError")
        note.setTextFormat(Qt.TextFormat.PlainText)
        note.setWordWrap(True)
        note.hide()
        send = QPushButton(tr("Send"))
        send.clicked.connect(self.send)
        send.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        row.addWidget(hint)
        row.addStretch()
        row.addWidget(send)
        wv.addWidget(box)
        wv.addWidget(note)
        wv.addLayout(row)
        slot.addWidget(wrap)
        self.box, self.box_spot, self.box_note, self.box_send = box, spot, note, send
        self._box_wrap = wrap
        box.setFocus()

    def _close_box(self):
        if self.box is not None:
            self._box_wrap.deleteLater()
        self.box = self.box_spot = self.box_note = self.box_send = None

    # -- replying ---------------------------------------------------------------------------------
    def send(self):
        if self.box is None or self.busy:
            return
        text = self.box.toPlainText().strip()
        if not text:
            return
        spot_id = self.box_spot.get("id")
        client = self._client_factory()
        self.box_send.setEnabled(False)
        self.box_send.setText(tr("Sending …"))
        self.box_note.hide()

        def ok(_reply):
            self.replied.emit(self.data.get("key") or "")
            self.refresh()

        def fail(err):
            if self.box_send is not None:
                self.box_send.setEnabled(True)
                self.box_send.setText(tr("Send"))
                self.box_note.setText(str(err))
                self.box_note.show()
        self.runner.call(lambda: client.reply(spot_id, text), ok, fail)

    def refresh(self):
        key = self.data.get("key") or ""
        client = self._client_factory()

        def ok(got):
            self.data.update(page=got.get("page") or self.data.get("page"), spots=got.get("spots") or [])
            self._render()
        self.runner.call(lambda: client.page_spots(key), ok, lambda err: core.log.info("page spots: %s", err))

    # -- the hotkey while this window has the keyboard (as spot_window.SpotWindow) -------------------
    def wants_dictation(self) -> bool:
        return self.isVisible() and self.isActiveWindow() and self.box is not None and not self.busy

    def dictation_start(self):
        cur = self.box.textCursor()
        self._ins = {"pos": cur.selectionStart(), "len": cur.selectionEnd() - cur.selectionStart(),
                     "orig": cur.selectedText().replace(" ", "\n")}
        self.busy = True

    def _put(self, words):
        if self.box is None or self._ins is None:
            return
        ins = self._ins
        text = self.box.toPlainText()
        before = text[:ins["pos"]]
        words = core.fit_to_context(words.strip(), before) if words.strip() else words
        if before and not before[-1].isspace() and words:
            words = " " + words
        cur = QTextCursor(self.box.document())
        cur.setPosition(ins["pos"])
        cur.setPosition(ins["pos"] + ins["len"], QTextCursor.MoveMode.KeepAnchor)
        cur.insertText(words)
        ins["len"] = len(words)
        self.box.setTextCursor(cur)

    def dictation_live(self, heard):
        if self.busy and heard.strip():
            self._put(heard)

    def dictation_end(self, text):
        if self._ins is not None:
            self._put(text if text and text.strip() else self._ins["orig"])
        self._ins = None
        self.busy = False
        if self.isVisible() and self.box is not None:
            self.activateWindow()
            self.box.setFocus()

    def take_failed(self, message):
        """Why the take dictated into the reply brought no words, under it."""
        if self.box_note is not None:
            self.box_note.setText(message)
            self.box_note.show()

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(theme.INK))
        p.end()
