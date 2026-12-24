"""What Recall holds, to look through (the tab "Recall" of the history window).

    RecallPage   on the left the pages read, by day, or the passages found for
                 the words in the field; on the right the one chosen, as it was
                 read; opening it at the passage; deleting. With "Notes"
                 the person's own notes instead, and beside every page those
                 they made there
    PageText     the text of one page in a window of its own, the passage marked

Every read of the store happens off the GUI thread. No colours and distances
of their own: theme.py.
"""
import re
import threading
from datetime import datetime, timedelta

from PyQt6.QtCore import QAbstractListModel, QDate, QLocale, QModelIndex, QPointF, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (QColor, QFont, QFontMetrics, QGuiApplication, QPainter, QPainterPath, QPalette, QTextCharFormat,
                         QTextCursor, QTextLayout, QTextOption)
from PyQt6.QtWidgets import (QAbstractItemView, QButtonGroup, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListView, QMenu, QMessageBox,
                             QPushButton, QSplitter, QStackedWidget, QStyle, QStyledItemDelegate, QTextBrowser,
                             QVBoxLayout, QWidget)

import answer
import cards
import core
import i18n
import theme
from i18n import tr
from recall_address import page_key

PAGE = 200                      # visits read at a time; more when the end of the list comes into view
TEXT_MAX = 60000                # characters of a page shown
NOTES_MAX = 1000                # notes listed at a time
NOTES_BESIDE = 4                # notes shown above the text of their page
SITE = re.compile(r"^(?:https?://)?(?:www\.)?([a-z0-9äöüß-]+(?:\.[a-z0-9äöüß-]+)*\.[a-z]{2,})/?$", re.I)
BADGES = ("#7FB7E8", "#E8A87F", "#A7D98B", "#D9A7E0", "#E8CF7F", "#8BD3CB", "#E89AA6", "#A9B2F0")


def font(px, weight=QFont.Weight.Normal, heading=False) -> QFont:
    f = QFont((theme.heading_family() if heading else "") or QFont().family())
    f.setPixelSize(px)
    f.setWeight(weight)
    return f


def bare(host) -> str:
    return re.sub(r"^www\.", "", host or "")


def badge(host) -> tuple:
    """A site's letter and colour: the same every time, so that the eye finds
    it again. "de.wikipedia.org" is a W: the name before the ending counts."""
    parts = bare(host).split(".")
    name = parts[-3] if len(parts) > 2 and len(parts[-2]) <= 3 else parts[-2] if len(parts) > 1 else parts[0]
    return (name[:1] or "?").upper(), BADGES[sum(ord(c) * (n + 1) for n, c in enumerate(name)) % len(BADGES)]


def paint_badge(p, box, host):
    letter, colour = badge(host)
    ground = QColor(colour)
    ground.setAlpha(44)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(ground)
    p.drawRoundedRect(QRectF(box), 9, 9)
    p.setPen(QColor(colour))
    p.setFont(font(round(box.height() * 0.46), QFont.Weight.Bold, heading=True))
    p.drawText(box, Qt.AlignmentFlag.AlignCenter, letter)


def day_name(ms, today=None) -> str:
    d = datetime.fromtimestamp(ms / 1000).date()
    today = today or datetime.now().date()
    ago = (today - d).days
    if ago in (0, 1):
        return tr("Today") if ago == 0 else tr("Yesterday")
    de = i18n.language() == "de"
    form = ("dddd, d. MMMM" if de else "dddd, d MMMM") + ("" if d.year == today.year else " yyyy")
    return QLocale("de_DE" if de else "en_GB").toString(QDate(d.year, d.month, d.day), form)


def how_long(ms) -> str:
    minutes = round((ms or 0) / 60000)
    return "" if minutes < 1 else tr("{n} min", n=minutes) if minutes < 90 else tr("{n} h", n=f"{minutes / 60:.0f}")


def stems(words) -> list:
    """What to light up for a search: the beginnings of its words, so that other endings are met too."""
    return [w[:max(4, len(w) - 2)] for w in re.findall(r"\w{3,}", (words or "").lower())]


def marks(text, words) -> list:
    """(start, length) of the words in text that begin like one of the search."""
    begins = stems(words)
    return [(m.start(), len(m.group())) for m in re.finditer(r"\w+", text) if any(m.group().lower().startswith(b) for b in begins)]


def about(text, words, before=36, most=260) -> str:
    """The part of a passage around the first word that was searched."""
    found = marks(text, words)
    at = found[0][0] if found else 0
    start = 0 if at < before * 2 else text.rfind(" ", 0, at - before) + 1
    return ("… " if start else "") + text[start:start + most]


def search_row(h) -> dict:
    """A hit of the store's search as a row of the page."""
    quote = " ".join(str(h.get("quote") or h.get("text") or "").split())
    hit = dict(h, quote=quote, url=h.get("page_url") or h.get("url") or "")
    return {"time": h.get("time") or h.get("seen_at") or 0, "last": 0, "host": h.get("host") or "", "title": h.get("title") or "",
            "line": quote, "url": hit["url"], "page": h.get("page"), "at": h.get("page_url") or "", "hit": hit}


def visit_row(x) -> dict:
    """A visit as a row of the page: no passage of its own, the page opens at its top."""
    url = x.get("url") or ""
    hit = {"title": x.get("title") or "", "host": x.get("host") or "", "time": x.get("first_at"), "quote": "",
           "url": url, "link": "", "lines": [], "block": None, "page": x.get("page"), "at": url}
    return {"time": x.get("first_at") or 0, "last": x.get("last_at") or 0, "host": x.get("host") or "", "title": x.get("title") or url,
            "line": "", "url": url, "page": x.get("page"), "at": url, "hit": hit}


def note_row(n) -> dict:
    """A note of the person's own as a row: their words, and the page or the program they came up in."""
    import recall_show
    title, host = n.get("title") or n.get("window") or "", n.get("host") or ""
    return {"time": n.get("at") or 0, "last": 0, "host": host, "title": title, "line": " ".join(n["text"].split()), "url": n.get("url") or "", "page": None,
            "at": n.get("url") or "", "note": n, "hit": dict(recall_show.of_note(n), title=title or tr("Without a page"), host=host, time=n.get("at"))}


def with_notes(rows, counts) -> list:
    """The rows, each with how many notes its page has. counts: the store's note_counts()."""
    if counts:
        known = {}
        for url, n in counts.items():
            known[page_key(url)] = known.get(page_key(url), 0) + n
        for r in rows:
            r["notes"] = known.get(page_key(r["at"] or r["url"]), 0)
    return rows


def notes_said(n) -> str:
    return tr("one note") if n == 1 else tr("{n} notes", n=n)


class Rows(QAbstractListModel):
    """The rows with a line for each day between them."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.items = []

    def fill(self, rows, days=True):
        self.beginResetModel()
        self.items, last = [], None
        for r in rows:
            name = day_name(r["time"]) if days and r["time"] else None
            if name and name != last:
                self.items.append({"day": name})
                last = name
            self.items.append(r)
        self.endResetModel()

    def rowCount(self, _parent=QModelIndex()):
        return len(self.items)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        r = self.items[index.row()]
        if role == Qt.ItemDataRole.UserRole:
            return r
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.AccessibleTextRole):
            return r.get("day") or ", ".join(x for x in (r["title"], r["host"], cards.when(r["time"]), r["line"]) if x)
        if role == Qt.ItemDataRole.ToolTipRole and "day" not in r:
            return theme.plain_tip(r["title"])
        return None

    def flags(self, index):
        r = self.items[index.row()] if index.isValid() else {"day": ""}
        return Qt.ItemFlag.NoItemFlags if "day" in r else Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable


class RowPainter(QStyledItemDelegate):
    BADGE, PAD = 36, 12
    words = ""

    def sizeHint(self, option, index):
        r = index.data(Qt.ItemDataRole.UserRole)
        return QSize(100, 38 if "day" in r else 64 if not r["line"] else 86 if r.get("note") else 104)

    def paint(self, p, option, index):
        r = index.data(Qt.ItemDataRole.UserRole)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = option.rect
        if "day" in r:
            p.setPen(QColor(theme.TEXT_FAINT))
            p.setFont(font(theme.TYPE["caption"], QFont.Weight.DemiBold, heading=True))
            p.drawText(box.adjusted(self.PAD, 0, 0, -8), Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignLeft, r["day"])
            p.restore()
            return
        state = option.state
        chosen, over = bool(state & QStyle.StateFlag.State_Selected), bool(state & QStyle.StateFlag.State_MouseOver)
        if chosen or over:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.SURFACE_HIGH if chosen else theme.SURFACE))
            p.drawRoundedRect(QRectF(box).adjusted(2, 2, -2, -2), 10, 10)
        top = box.top() + 14
        if r.get("note"):
            self._note(p, r, box, top, chosen)
            p.restore()
            return
        paint_badge(p, QRect(box.left() + self.PAD, top, self.BADGE, self.BADGE), r["host"])
        x, width = box.left() + 2 * self.PAD + self.BADGE, box.width() - 3 * self.PAD - self.BADGE
        head = font(theme.TYPE["body"] + 1, QFont.Weight.DemiBold)
        p.setFont(head)
        p.setPen(QColor(theme.TEXT))
        m = QFontMetrics(head)
        p.drawText(QPointF(x, top + m.ascent() - 1), m.elidedText(r["title"] or r["host"], Qt.TextElideMode.ElideRight, width))
        small = font(theme.TYPE["caption"])
        p.setFont(small)
        p.setPen(QColor(theme.TEXT_MUTED if chosen else theme.TEXT_FAINT))
        clock = f"{datetime.fromtimestamp(r['time'] / 1000):%H:%M}" if r["time"] and not r["line"] else cards.when(r["time"])
        where = " · ".join(t for t in (bare(r["host"]), clock, how_long(r["last"] - r["time"]) if r["last"] else "") if t)
        sm = QFontMetrics(small)
        mine = " · " + notes_said(r["notes"]) if r.get("notes") else ""
        where = sm.elidedText(where, Qt.TextElideMode.ElideRight, width - sm.horizontalAdvance(mine))
        p.drawText(QPointF(x, top + 20 + sm.ascent()), where)
        if mine:
            p.setPen(QColor(theme.SIGNAL_BRIGHT))
            p.drawText(QPointF(x + sm.horizontalAdvance(where), top + 20 + sm.ascent()), mine)
        if r["line"]:
            self._passage(p, r["line"], x, top + 42, width)
        p.restore()

    def _note(self, p, r, box, top, chosen):
        """The person's own words first, and with a sign of their own; below, where they came up."""
        badge = QRectF(box.left() + self.PAD, top, self.BADGE, self.BADGE)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.SIGNAL_SOFT))
        p.drawRoundedRect(badge, 9, 9)
        p.setBrush(QColor(theme.SIGNAL_BRIGHT))
        for i, part in enumerate((1.0, 1.0, 0.55)):          # three lines of writing
            p.drawRoundedRect(QRectF(badge.left() + 10, badge.top() + 11 + i * 6, 16 * part, 2), 1, 1)
        x, width = box.left() + 2 * self.PAD + self.BADGE, box.width() - 3 * self.PAD - self.BADGE
        lines = self._passage(p, r["line"], x, top - 2, width, theme.TEXT)
        small = font(theme.TYPE["caption"])
        p.setFont(small)
        p.setPen(QColor(theme.TEXT_MUTED if chosen else theme.TEXT_FAINT))
        sm = QFontMetrics(small)
        clock = f"{datetime.fromtimestamp(r['time'] / 1000):%H:%M}" if r["time"] and not self.words else cards.when(r["time"])
        p.drawText(QPointF(x, top + 4 + 18 * lines + sm.ascent()), sm.elidedText(" · ".join(t for t in (clock, r["title"] or bare(r["host"])) if t), Qt.TextElideMode.ElideRight, width))

    def _passage(self, p, text, x, y, width, colour=""):
        """Two lines of the passage, the searched words lit up. Returns how many it took."""
        text = about(text, self.words)
        lay = QTextLayout(text, font(theme.TYPE["body"]))
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapMode.WordWrap)
        lay.setTextOption(option)
        base, lit = QTextCharFormat(), QTextCharFormat()
        base.setForeground(QColor(colour or theme.TEXT_MUTED))
        lit.setForeground(QColor(theme.SIGNAL_BRIGHT))
        ranges = []
        for start, length, fmt in [(0, len(text), base)] + [(s, n, lit) for s, n in marks(text, self.words)]:
            one = QTextLayout.FormatRange()
            one.start, one.length, one.format = start, length, fmt
            ranges.append(one)
        lay.setFormats(ranges)
        lay.beginLayout()
        lines = 0
        for n in range(2):
            line = lay.createLine()
            if not line.isValid():
                break
            lines = n + 1
            line.setLineWidth(width)
            line.setPosition(QPointF(0, n * 18))
        lay.endLayout()
        p.save()
        p.setClipRect(QRectF(x, y - 2, width, 40))
        lay.draw(p, QPointF(x, y))
        p.restore()
        return lines


class Empty(QWidget):
    """Nothing to show: what that means and what to do, instead of a blank list."""

    def __init__(self):
        super().__init__()
        v = QVBoxLayout(self)
        v.setSpacing(theme.SPACE["s"])
        self.title, self.text = QLabel(), QLabel()
        self.title.setStyleSheet(theme.heading_css(theme.TYPE["title"]))
        self.text.setStyleSheet(theme.note_css())
        v.addStretch(2)
        for w in (self.title, self.text):
            w.setTextFormat(Qt.TextFormat.PlainText)
            w.setWordWrap(True)
            w.setAlignment(Qt.AlignmentFlag.AlignCenter)
            v.addWidget(w)
        v.addStretch(3)
        v.setContentsMargins(theme.SPACE["xxl"], 0, theme.SPACE["xxl"], 0)

    def say(self, title, text):
        self.title.setText(title)
        self.text.setText(text)


class Reader(QWidget):
    """One page as it was read: the title, where and when, the text with the passage lit up and in view."""

    def __init__(self, note=""):
        super().__init__()
        self.note, self.quote, self.host = note, "", ""
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(theme.SPACE["xs"])
        self.title, self.meta = QLabel(), QLabel()
        self.title.setStyleSheet(theme.heading_css(theme.TYPE["title"]))
        self.meta.setStyleSheet(theme.caption_css(theme.TEXT_MUTED))
        for w in (self.title, self.meta):
            w.setTextFormat(Qt.TextFormat.PlainText)
            w.setWordWrap(True)
            v.addWidget(w)
        self.title.setMaximumHeight(3 * 28)
        self.mine = QLabel()                      # the person's own notes on this page, plainly not a part of its text
        self.mine.setObjectName("mine")
        self.mine.setTextFormat(Qt.TextFormat.PlainText)
        self.mine.setWordWrap(True)
        self.mine.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.mine.setStyleSheet(f"QLabel#mine {{ background: {theme.SIGNAL_SOFT}; color: {theme.TEXT}; border: 0; border-left: 3px solid {theme.SIGNAL};"
                                f" padding: {theme.SPACE['s']}px {theme.SPACE['m']}px; }}")
        self.mine.hide()
        v.addSpacing(theme.SPACE["s"])
        v.addWidget(self.mine)
        self.view = answer.QuietBrowser()
        self.view.setOpenLinks(False)
        self.view.document().setDocumentMargin(theme.SPACE["l"])
        v.addWidget(self.view, 1)

    def head(self, hit):
        self.quote, self.host = " ".join(str(hit.get("quote") or "").split()), hit.get("host") or ""
        self.title.setText(hit.get("title") or self.host or tr("(no title)"))
        self.title.setToolTip(theme.plain_tip(hit.get("url") or ""))
        self.meta.setText(" · ".join(x for x in (bare(self.host), cards.when(hit.get("time")), self.note) if x))

    def show_notes(self, notes):
        """What the person noted here, above what the page says; [] for nothing."""
        lines = [f"{n['text'].strip()}\n{tr('Your note')} · {cards.when(n.get('at'))}" for n in notes[:NOTES_BESIDE]]
        if len(notes) > NOTES_BESIDE:
            lines.append(tr("and {n} more", n=len(notes) - NOTES_BESIDE))
        self.mine.setText("\n\n".join(lines))
        self.mine.setVisible(bool(lines))

    def show_text(self, text):
        self.view.setPlainText(text)
        cursor = QTextCursor(self.view.document())
        cursor.select(QTextCursor.SelectionType.Document)
        block = cursor.blockFormat()
        block.setLineHeight(135, 1)              # 1: in per cent of the font's own height
        block.setBottomMargin(theme.SPACE["xs"])
        cursor.mergeBlockFormat(block)
        self._mark()

    def _mark(self):
        """The passage green and in view; without a literal match its first words."""
        doc, found = self.view.document(), QTextCursor()
        for part in (self.quote, *self.quote.split("…"), self.quote[:80], self.quote[:40]):
            part = part.strip()
            if len(part) >= 8:
                found = doc.find(part)
                if not found.isNull():
                    break
        if found.isNull():
            self.view.setExtraSelections([])
            self._skip_menus()
            return
        fmt = QTextCharFormat()
        fmt.setBackground(QColor(theme.SIGNAL_SOFT))
        fmt.setForeground(QColor(theme.SIGNAL_BRIGHT))
        extra = QTextBrowser.ExtraSelection()
        extra.cursor, extra.format = found, fmt
        self.view.setExtraSelections([extra])
        at = QTextCursor(found)
        at.setPosition(found.selectionStart())
        self.view.setTextCursor(at)
        QTimer.singleShot(0, self._centre)

    def _skip_menus(self):
        """A page read from its top begins with menus: the first real paragraph is in view, they are above it."""
        block, before = self.view.document().begin(), QTextCursor()
        for _ in range(400):
            if not block.isValid() or len(block.text()) > 90:
                break
            before, block = QTextCursor(block), block.next()
        if not block.isValid() or before.isNull():
            return
        self.view.setTextCursor(before)          # the line above it is most often its heading
        QTimer.singleShot(0, lambda: self._centre(theme.SPACE["l"]))

    def _centre(self, top=None):
        try:
            bar = self.view.verticalScrollBar()
            at = self.view.cursorRect()
            bar.setValue(bar.value() + (at.top() - top if top is not None
                                        else at.center().y() - self.view.viewport().height() // 3))
        except RuntimeError:
            pass                                  # closed meanwhile


def emit(owner, signal, *args):
    """From a worker's thread. The window may be gone by now, and then even the signal is."""
    try:
        getattr(owner, signal).emit(*args)
    except RuntimeError:
        pass


class PageText(QWidget):
    """The text of a page as Recall kept it, the passage marked and in view:
    also when the page is gone or changed."""
    _got = pyqtSignal(object)

    def __init__(self, assist, store, hit):
        super().__init__(None, Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.assist, self.hit = assist, dict(hit)
        self.setWindowTitle(hit.get("title") or hit.get("host") or "Recall")
        screen = QGuiApplication.primaryScreen().availableGeometry()
        self.resize(min(760, screen.width() - 80), min(820, screen.height() - 80))
        v = QVBoxLayout(self)
        v.setContentsMargins(theme.SPACE["xl"], theme.SPACE["l"], theme.SPACE["xl"], theme.SPACE["l"])
        v.setSpacing(theme.SPACE["m"])
        self.reader = Reader(tr("as you read it then"))
        self.reader.head(self.hit)
        self.view = self.reader.view
        self.view.setPlainText(tr("Loading…"))
        v.addWidget(self.reader, 1)
        row = QHBoxLayout()
        self.open_btn = QPushButton(tr("Show the place"))
        self.open_btn.setDefault(True)
        self.open_btn.clicked.connect(lambda: self.assist.show_place(None, self.hit))
        self.open_btn.setVisible(str(hit.get("url") or "").startswith("http"))
        close = QPushButton(tr("Close"))
        close.clicked.connect(self.close)
        row.addWidget(self.open_btn)
        row.addStretch()
        row.addWidget(close)
        v.addLayout(row)
        self._got.connect(self._on_got)

        def work():
            try:
                text = store.page_text(hit.get("page"), at=hit.get("at") or "", max_chars=TEXT_MAX)
            except Exception as e:  # noqa: BLE001 — said in the window
                core.log.exception("recall: the page's text")
                text = e
            emit(self, "_got", text)
        threading.Thread(target=work, name="recall-page-text", daemon=True).start()

    def _on_got(self, text):
        if isinstance(text, Exception) or not text:
            self.view.setPlainText(self.hit.get("quote") or tr("The text is no longer there."))
            return
        self.reader.show_text(text)


class RecallPage(QWidget):
    """What Recall holds: the pages read, newest first, or a search; the
    text of the one chosen; opening it at the passage; deleting."""
    _found = pyqtSignal(int, object, bool)
    _text = pyqtSignal(int, object)
    _forgot = pyqtSignal(object)

    def __init__(self, assist, parent=None):
        super().__init__(parent)
        self.assist = assist
        self.rows = []
        self.host = ""
        self._serial = self._text_serial = 0
        self._more = self._asking = False
        v = QVBoxLayout(self)
        v.setSpacing(theme.SPACE["m"])
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Search in what you read, or a site: heise.de"))
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumHeight(theme.CONTROL_HEIGHT + 8)
        v.addWidget(self.search)
        chips = QHBoxLayout()
        chips.setSpacing(theme.SPACE["s"])
        self.spans = QButtonGroup(self)
        for n, name in enumerate((tr("Everything"), tr("Today"), tr("Last 7 days"))):
            b = QPushButton(name)
            b.setCheckable(True)
            b.setChecked(n == 0)
            b.setStyleSheet(chip_css())
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            self.spans.addButton(b, n)
            chips.addWidget(b)
        self.notes_chip = QPushButton(tr("Notes"))
        self.notes_chip.setStyleSheet(chip_css())
        self.notes_chip.setCheckable(True)
        self.notes_chip.setCursor(Qt.CursorShape.PointingHandCursor)
        self.notes_chip.setToolTip(tr("Only what you noted yourself"))
        self.notes_chip.clicked.connect(lambda: self.load())
        chips.addSpacing(theme.SPACE["m"])
        chips.addWidget(self.notes_chip)
        self.site_chip = QPushButton()
        self.site_chip.setStyleSheet(chip_css())
        self.site_chip.setCheckable(True)
        self.site_chip.clicked.connect(lambda: self.only_site(""))
        self.site_chip.setToolTip(tr("Show all sites again"))
        self.site_chip.hide()
        chips.addWidget(self.site_chip)
        chips.addStretch()
        self.note = QLabel()
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        self.note.setStyleSheet(theme.caption_css())
        chips.addWidget(self.note)
        v.addLayout(chips)

        self.model = Rows(self)
        self.painter = RowPainter(self)
        self.list = QListView()
        self.list.setModel(self.model)
        self.list.setItemDelegate(self.painter)
        self.list.setMouseTracking(True)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setResizeMode(QListView.ResizeMode.Adjust)
        self.list.setStyleSheet("QListView { background: transparent; border: 0; outline: 0; }")
        self.list.selectionModel().selectionChanged.connect(lambda *_: self._show_selected())
        self.list.doubleClicked.connect(lambda _i: self._place())
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._row_menu)
        self.list.verticalScrollBar().valueChanged.connect(self._near_the_end)
        self.reader = Reader()
        self.view = self.reader.view
        right = QWidget()
        r = QVBoxLayout(right)
        r.setContentsMargins(theme.SPACE["l"], theme.SPACE["s"], 0, 0)
        r.setSpacing(theme.SPACE["m"])
        r.addWidget(self.reader, 1)
        buttons = QHBoxLayout()
        self.place_btn = QPushButton(tr("Show the place"))
        self.place_btn.setDefault(True)
        self.place_btn.clicked.connect(self._place)
        self.read_btn = QPushButton(tr("Read here"))
        self.read_btn.clicked.connect(self._read)
        buttons.addWidget(self.place_btn)
        self.note_btn = QPushButton(tr("Add a note …"))
        self.note_btn.clicked.connect(self._write_note)
        buttons.addWidget(self.read_btn)
        buttons.addWidget(self.note_btn)
        buttons.addStretch()
        r.addLayout(buttons)
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.addWidget(self.list)
        self.split.addWidget(right)
        self.split.setChildrenCollapsible(False)
        self.split.setStyleSheet("QSplitter::handle { background: transparent; image: none; }")
        self.list.setMinimumWidth(260)
        right.setMinimumWidth(300)
        self.split.setSizes([420, 520])
        self.split.setStretchFactor(0, 4)
        self.split.setStretchFactor(1, 5)
        self.empty = Empty()
        self.stack = QStackedWidget()
        self.stack.addWidget(self.split)
        self.stack.addWidget(self.empty)
        v.addWidget(self.stack, 1)

        foot = QHBoxLayout()
        self.delete_btn = QPushButton(tr("Delete"))
        menu = QMenu(self.delete_btn)
        self.del_page = menu.addAction(tr("This page"), lambda: self._forget("page"))
        self.del_site = menu.addAction("", lambda: self._forget("site"))
        menu.addSeparator()
        menu.addAction(tr("The last hour"), lambda: self._forget("hour"))
        menu.addAction(tr("Today"), lambda: self._forget("today"))
        menu.addSeparator()
        menu.addAction(tr("Everything Recall read …"), lambda: self._forget("everything"))
        menu.aboutToShow.connect(self._menu_labels)
        self.delete_btn.setMenu(menu)
        self.held = QLabel()
        self.held.setTextFormat(Qt.TextFormat.PlainText)
        self.held.setWordWrap(True)
        self.held.setStyleSheet(theme.caption_css())
        self.save_btn = QPushButton(tr("Save notes …"))
        self.save_btn.setToolTip(tr("All your notes as a file, to read or for another program"))
        self.save_btn.clicked.connect(self._save_notes)
        self.save_btn.hide()
        self.kept_btn = QPushButton(tr("What is kept …"))
        self.kept_btn.setToolTip(tr("What Recall remembers, a pause, forgetting a time or a site"))
        self.kept_btn.clicked.connect(self._show_kept)
        foot.addWidget(self.held, 1)
        foot.addWidget(self.kept_btn)
        foot.addWidget(self.save_btn)
        foot.addWidget(self.delete_btn)
        v.addLayout(foot)

        self._wait = QTimer(self)
        self._wait.setSingleShot(True)
        self._wait.setInterval(220)
        self._wait.timeout.connect(self.load)
        self.search.textChanged.connect(lambda _: self._wait.start())
        self.search.returnPressed.connect(self.list.setFocus)
        self.spans.idClicked.connect(lambda _: self.load())
        self._found.connect(self._on_found)
        self._text.connect(self._on_text)
        self._forgot.connect(self._on_forgot)
        self._show_selected()

    def refresh(self):
        self.load()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.list.hasFocus():
            self._place()
        elif event.key() == Qt.Key.Key_Delete and self.list.hasFocus():
            self._forget("page")
        else:
            super().keyPressEvent(event)

    # ------------------------------------------------------------------ what is listed
    def only_site(self, host):
        """Only pages of this site from now on, "" for all."""
        self.host = host
        self.site_chip.setText(f"{host}  ✕")
        self.site_chip.setChecked(True)
        self.site_chip.setVisible(bool(host))
        self.load()

    def _asked(self) -> tuple:
        """(words, site, since) as the field and the chips say; a site's address among the words is a site."""
        words, host = [], self.host
        for w in self.search.text().split():
            m = SITE.match(w)
            if m:
                host = m.group(1).lower()
            else:
                words.append(w)
        since = {0: None, 1: datetime.now().replace(hour=0, minute=0, second=0, microsecond=0),
                 2: datetime.now() - timedelta(days=7)}[self.spans.checkedId()]
        return " ".join(words), host, int(since.timestamp() * 1000) if since else None

    def load(self, more=False):
        """The pages for the words, the site and the time chosen. Reads in a thread."""
        store = self.assist.store if self.assist is not None else None
        self._serial += 1
        serial = self._serial
        words, host, since = self._asked()
        if store is None:
            self.rows = []
            self.empty.say(tr("Recall is switched off"), tr(
                "Switched on, it finds again what you read on the web: ask \"Where did I read that?\", and the page opens at the "
                "passage. Settings > Recall & Do it. What you read stays on this computer."))
            self._fill("")
            return
        limit = {"host": host, **({"since": since} if since is not None else {})}
        before = self.rows[-1]["time"] if more and self.rows else None
        notes = self.notes_chip.isChecked()
        self._asking = True

        def work():
            try:
                if notes:
                    rows = [note_row(n) for n in store.notes(words, limit=NOTES_MAX, **limit)]
                elif words:
                    rows = [search_row(h) for h in store.search(words, limit=60, **limit)["hits"]]
                else:
                    got = store.places(limit=PAGE, **limit, **({"before": before} if before else {}))
                    rows = [visit_row(x) for x in (got.get("visits") if isinstance(got, dict) else got) or []]
                if not notes:
                    rows = with_notes(rows, store.note_counts())
            except Exception as e:  # noqa: BLE001 — shown on the page
                core.log.exception("recall: reading the store")
                rows = e
            emit(self, "_found", serial, rows, more)
        threading.Thread(target=work, name="recall-page", daemon=True).start()

    def _near_the_end(self, value):
        bar = self.list.verticalScrollBar()
        if self._more and not self._asking and value > bar.maximum() - 400:
            self.load(more=True)

    def _on_found(self, serial, rows, more):
        if serial != self._serial:
            return
        self._asking = False
        words, host, since = self._asked()
        if isinstance(rows, Exception):
            self.rows, self._more = [], False
            self.empty.say(tr("That did not work"), tr("Could not read what Recall holds: {err}", err=rows))
            self._fill(words)
            return
        import assist_ui
        notes = self.notes_chip.isChecked()
        self._more = not words and not notes and len(rows) >= PAGE
        keep = self.list.verticalScrollBar().value() if more else 0
        chosen = self.current() if more else None
        self.rows = self.rows + rows if more else rows
        said, _colour = assist_ui.status_line(self.assist.cfg, self.assist.status())
        self.held.setText(said)
        self.save_btn.setVisible(notes and bool(self.rows))
        if notes and not (words or host or since is not None):
            self.empty.say(tr("No notes yet"), tr("Say \"Note:\" and your thought while a page is open. Recall keeps it with the page and the place "
                                                  "you were at, and finds it again."))
        elif notes:
            self.empty.say(tr("Nothing found"), tr("None of your notes fits."))
        elif words or host or since is not None:
            self.empty.say(tr("Nothing found"), tr("Nothing you read fits. Fewer or other words often help; Recall also finds "
                                                   "other forms of a word."))
        else:
            self.empty.say(tr("Nothing read yet"), tr("What you read in the browser from now on is found again here. ") + said)
        self._fill(words, chosen)
        if more:
            self.list.verticalScrollBar().setValue(keep)

    def _fill(self, words, chosen=None):
        self.painter.words = words
        self.model.fill(self.rows, days=not words)
        self.stack.setCurrentIndex(0 if self.rows else 1)
        n = len(self.rows)
        self.note.setText("" if not n else notes_said(n) if self.rows[0].get("note") else tr("{n} passages", n=n) if words else tr("{n} pages", n=f"{n}+" if self._more else n))
        for i, r in enumerate(self.model.items):
            if "day" not in r and (chosen is None or r is chosen):
                self.list.setCurrentIndex(self.model.index(i))
                break
        self._show_selected()

    # ------------------------------------------------------------------ the one chosen
    def current(self):
        index = self.list.currentIndex()
        r = index.data(Qt.ItemDataRole.UserRole) if index.isValid() else None
        return r if r and "day" not in r else None

    def _show_selected(self):
        r = self.current()
        for b in (self.place_btn, self.read_btn, self.note_btn):
            b.setEnabled(r is not None)
        note = r.get("note") if r else None
        self.read_btn.setVisible(not note)
        self.note_btn.setText(tr("Change …") if note else tr("Add a note …"))
        self.reader.show_notes([note] if note else [])
        self.delete_btn.setEnabled(self.assist is not None and self.assist.store is not None)
        self.kept_btn.setVisible(self.assist is not None and self.assist.store is not None and hasattr(getattr(self.assist, "service", None), "what_is_kept"))
        self._text_serial += 1
        if r is None:
            self.reader.head({"title": " "})
            self.view.clear()
            return
        self.place_btn.setText(tr("Show the place") if r["line"] else tr("Open page"))
        self.reader.head(r["hit"])
        if note:
            self.place_btn.setEnabled(bool(r["url"]))
            self.reader.show_text("\n".join(x for x in dict.fromkeys((note.get("heading"), *note.get("lines", ()), note.get("quote"))) if x) or
                                  tr("This note belongs to no page.") if not r["url"] or note.get("quote") or note.get("lines") else "")
            return
        self.view.setPlainText(r["line"] or tr("Loading…"))
        store, serial = self.assist.store, self._text_serial

        def work():
            text, notes = "", []
            try:
                text = store.page_text(r["page"], at=r["at"], max_chars=TEXT_MAX)
                notes = store.notes(url=r["at"] or r["url"], limit=50) if r.get("notes") else []
            except Exception:  # noqa: BLE001
                core.log.exception("recall: the page's text")
            emit(self, "_text", serial, (text, notes))
        threading.Thread(target=work, name="recall-page-text", daemon=True).start()

    def _on_text(self, serial, got):
        r, (text, notes) = self.current(), got
        if serial == self._text_serial and r is not None:
            self.reader.show_notes(notes)
            self.reader.show_text(text or r["line"] or tr("The text is no longer there."))

    def _place(self):
        r = self.current()
        if r is not None:
            self.assist.show_place(None, r["hit"])

    def _read(self):
        r = self.current()
        if r is not None:
            self.assist.read_here(r["hit"])

    def _row_menu(self, pos):
        index = self.list.indexAt(pos)
        r = index.data(Qt.ItemDataRole.UserRole) if index.isValid() else None
        if not r or "day" in r:
            return
        self.list.setCurrentIndex(index)
        menu = QMenu(self)
        if r["url"]:
            menu.addAction(tr("Show the place"), self._place)
        if not r.get("note"):
            menu.addAction(tr("Read here"), self._read)
        menu.addAction(tr("Change …") if r.get("note") else tr("Add a note …"), self._write_note)
        if r["host"]:
            menu.addAction(tr("Only {site}", site=r["host"]), lambda: self.only_site(r["host"]))
        menu.addSeparator()
        menu.addAction(tr("Delete this note …") if r.get("note") else tr("Delete this page"), lambda: self._forget("page"))
        if r["host"]:
            menu.addAction(tr("Everything from {site} …", site=r["host"]), lambda: self._forget("site"))
        menu.exec(self.list.viewport().mapToGlobal(pos))

    # ------------------------------------------------------------------ notes
    def _write_note(self):
        """A note typed to the page shown, or the note shown changed."""
        r, store = self.current(), self.assist.store
        if r is None or store is None:
            return
        old = r.get("note")
        text, ok = theme.ask_text(self, "Recall", tr("Your note:"), old["text"] if old else "")
        if not ok or not text.strip() or old and text == old["text"]:
            return
        try:
            if old:
                store.change_note(old["id"], text)
            else:
                store.add_note(text, r["at"] or r["url"], r["title"], quote=r["hit"].get("quote") or "", source="typed")
        except Exception as e:  # noqa: BLE001 — said on the page
            core.log.exception("recall: writing a note")
            theme.warn(self, "Recall", tr("The note could not be kept: {err}", err=e))
        self.load()

    def _save_notes(self):
        store = self.assist.store
        if store is None:
            return
        name, _ = QFileDialog.getSaveFileName(self, tr("Save notes …"), tr("My notes") + ".md", "Markdown (*.md);;Text (*.txt);;JSON (*.json)")
        if not name:
            return
        form = {"json": "json", "txt": "text"}.get(name.rsplit(".", 1)[-1].lower(), "markdown")
        try:
            with open(name, "w", encoding="utf-8") as f:
                f.write(store.export_notes(form))
        except Exception as e:  # noqa: BLE001 — said on the page
            core.log.exception("recall: saving the notes")
            theme.warn(self, "Recall", tr("Could not write the file: {err}", err=e))

    # ------------------------------------------------------------------ deleting
    def _show_kept(self):
        """The window with the numbers, the pause and all that can be forgotten."""
        import recall_memory_ui
        w = recall_memory_ui.MemoryWindow(self.assist.service, self)
        w.changed.connect(self.load)
        theme.run_modal(w)

    def _menu_labels(self):
        r = self.current()
        self.del_page.setEnabled(r is not None)
        self.del_page.setText(tr("This note …") if r and r.get("note") else tr("This page"))
        self.del_site.setEnabled(bool(r and r["host"]))
        self.del_site.setText(tr("Everything from {site} …", site=r["host"]) if r and r["host"] else tr("Everything from this site …"))

    def _forget(self, what):
        store = self.assist.store
        r = self.current()
        if store is None or what in ("page", "site") and r is None:
            return
        if what == "page" and r.get("note"):
            if theme.ask(self, "Recall", tr("Delete this note? This cannot be undone.")) == QMessageBox.StandardButton.Yes:
                store.delete_note(r["note"]["id"])
                self.load()
            return
        now = datetime.now()
        if what == "page":
            args, question, talks = {"page": r["page"], "at": r["at"]}, "", {"address": r["at"] or r["url"]}
        elif what == "site":
            args, talks = {"host": r["host"]}, {"host": r["host"]}
            question = tr("Delete everything Recall read on {site}, and the conversations with Recall that name it? "
                          "This cannot be undone.", site=r["host"])
        elif what == "hour":
            since = (now - timedelta(hours=1)).timestamp()
            args, question, talks = {"since": int(since * 1000)}, "", {"since": since}
        elif what == "today":
            since = now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
            args, talks = {"since": int(since * 1000)}, {"since": since}
            question = tr("Delete everything Recall read today, and today's conversations with Recall? This cannot be "
                          "undone.")
        else:
            args, talks = {"everything": True}, {}
            question = tr("Delete everything Recall ever read, your own notes too, and the conversations with Recall? This "
                          "cannot be undone.")
        if what in ("site", "today") and store.count_notes(**args):
            question += " " + tr("Your own notes stay.")
        if question and theme.ask(self, "Recall", question) != QMessageBox.StandardButton.Yes:
            return
        if what != "everything" and store.damaged() and theme.ask(self, "Recall", tr(
                "A damaged file of Recall from before is still kept and may hold these texts too. Delete that file as "
                "well?")) == QMessageBox.StandardButton.Yes:
            args["damaged"] = True
        self.delete_btn.setEnabled(False)

        def work():
            try:
                n = store.forget(**args)
                import conversations
                conversations.drop_backend("recall", **talks)       # they quote what was read
            except Exception as e:  # noqa: BLE001 — said on the page
                core.log.exception("recall: deleting")
                n = e
            emit(self, "_forgot", n)
        threading.Thread(target=work, name="recall-forget", daemon=True).start()

    def _on_forgot(self, n):
        self.load()
        if isinstance(n, Exception):
            theme.warn(self, "Recall", tr("Deleting did not work: {err}", err=n))


def chip_css() -> str:
    return (f"QPushButton {{ background: transparent; color: {theme.TEXT_MUTED}; border: 1px solid {theme.LINE_STRONG};"
            f" border-radius: 14px; padding: 0 {theme.SPACE['m']}px; min-height: 26px; max-height: 26px; min-width: 0;"
            f" font-size: {theme.TYPE['caption']}px; }}"
            f" QPushButton:hover {{ border-color: {theme.HOVER_LINE}; color: {theme.TEXT}; }}"
            f" QPushButton:checked {{ background: {theme.SIGNAL_SOFT}; color: {theme.SIGNAL_BRIGHT}; border-color: {theme.SIGNAL_SOFT}; }}")
