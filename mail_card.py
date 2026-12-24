"""The email in the answer window, as it will arrive: who gets it, the subject, the text, the picture. One sheet that fills while the
words are still coming, and that can be typed into.

    MailCard(draft)     shows a mail_draft.Draft and keeps showing it, whoever changes it: the model, a spoken word, the person's keys.
                        said(words, way): a button was pressed; the words go on as if they had been spoken, way is the button's id

What the person types goes into the Draft at once, so the next sentence ("förmlicher") changes what stands there. The sheet is light or
dark like the rest of their computer; what belongs to Brepper (the buttons under it) keeps Brepper's own look (theme.py).
"""
import re

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter, QPainterPath, QPen, QTextBlockFormat, QTextCursor
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QSizePolicy, QTextEdit, QVBoxLayout, QWidget

import mail_draft
import mail_ways
import theme
from i18n import tr

WIDTH = 580                     # the answer window is so wide while an email is in it
PICTURE_MOST = 260              # px, the height of the picture
BODY_MOST = 300                 # px, the text scrolls beyond
PICTURE_LEAST, BODY_LEAST = 96, 96
SHEETS = {
    "dark": {"ground": theme.INK, "line": theme.LINE, "edge": theme.LINE_STRONG, "text": theme.TEXT, "muted": theme.TEXT_FAINT, "field": theme.SURFACE, "badge": theme.SURFACE_HIGH, "warn": theme.WARN, "good": theme.OK},
    "light": {"ground": "#FCFCFA", "line": "#E4E6E0", "edge": "#FCFCFA", "text": theme.INK, "muted": "#646B7A", "field": "#F0F1EC", "badge": "#ECEEE7", "warn": "#8A5A00", "good": "#1F7A45"},
}
FACES = ("#7FB2FF", "#F2A97E", "#8FD6B4", "#D9A6F0", "#F2C14E", "#8CC7D9")      # behind the initials, one per person


def scheme() -> str:
    """Light or dark, as the person set their computer."""
    app = QGuiApplication.instance()
    return "light" if app is not None and app.styleHints().colorScheme() == Qt.ColorScheme.Light else "dark"


class Initials(QWidget):
    """A round field with the first letters of the name."""

    def __init__(self, name):
        super().__init__()
        words = [w for w in re.split(r"[\s._-]+", re.sub(r"@.*", "", name)) if w[:1].isalpha() and w.lower().rstrip(".") not in ("herr", "herrn", "frau", "mr", "mrs", "ms", "dr")]
        self.letters = "".join(w[0] for w in (words[:1] + words[-1:] if len(words) > 1 else words[:1])).upper() or "?"
        self.colour = QColor(FACES[sum(map(ord, name.lower())) % len(FACES)] if words else theme.TEXT_FAINT)
        self.setFixedSize(38, 38)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self.colour)
        p.drawEllipse(self.rect())
        font = QFont(theme.heading_family() or self.font().family())
        font.setPixelSize(14)
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor(theme.INK))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.letters)
        p.end()


class Badge(QLabel):
    """What has become of the email, in a word; with a check mark when it is out."""

    def __init__(self, ground):
        super().__init__()
        self.ground, self.colour, self.done = ground, "", False
        self.setTextFormat(Qt.TextFormat.PlainText)

    def say(self, text, colour, done=False):
        if (text, colour, done) == (self.text(), self.colour, self.done):
            return
        self.colour, self.done = colour, done
        self.setText(text)
        self.setStyleSheet(f"color: {colour}; background: {self.ground}; font-size: {theme.TYPE['caption']}px; font-weight: 600; border-radius: 11px; padding: 3px 10px 3px {25 if done else 10}px;")

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.done:                           # drawn: not every font has the sign
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QPen(QColor(self.colour), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            m = self.height() / 2
            p.drawPolyline([QPointF(10, m), QPointF(13.5, m + 3.5), QPointF(19.5, m - 3.5)])
            p.end()


class Photo(QWidget):
    """The picture that goes along, with round corners, as wide as the sheet allows. A click copies it, the cross takes it out."""
    dropped, pressed = pyqtSignal(), pyqtSignal()

    def __init__(self, file, colours):
        super().__init__()
        self.file, self.colours = file, colours
        self.image = QImage.fromData(file.png)
        self.most = PICTURE_MOST
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tr("{name}. Click to copy the picture.", name=file.name))
        self.cross = QPushButton(self)
        self.cross.setIcon(theme.icon("close"))
        self.cross.setFixedSize(28, 28)
        self.cross.setToolTip(tr("Send without it"))
        self.cross.setAccessibleName(tr("Send without it"))
        self.cross.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.cross.setStyleSheet(f"QPushButton {{ background: rgba(16, 19, 28, 200); border: none; border-radius: 14px; padding: 0; min-height: 0; min-width: 0; }} QPushButton:hover {{ background: {theme.INK}; }}")
        self.cross.clicked.connect(self.dropped.emit)
        self.cross.hide()                       # it would cover the picture: there while the pointer is on it
        self.can_drop = True
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def size_in(self, width) -> QSize:
        """How large it is shown: never larger than it was taken, never cut."""
        w, h = max(self.image.width(), 1), max(self.image.height(), 1)
        k = min(width / w, self.most / h, 1.0)
        return QSize(max(round(w * k), 1), max(round(h * k), 1))

    def sizeHint(self):
        return QSize(200, self.size_in(max(self.width(), 200)).height())

    def resizeEvent(self, event):
        s = self.size_in(self.width())
        if event.size().width() != event.oldSize().width():
            self.setFixedHeight(s.height())
        self.cross.move(max(s.width() - 34, 2), 6)

    def enterEvent(self, event):
        self.cross.setVisible(self.can_drop)

    def leaveEvent(self, event):
        self.cross.hide()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.pressed.emit()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        s = self.size_in(self.width())
        box = QRectF(0.5, 0.5, s.width() - 1, s.height() - 1)
        shape = QPainterPath()
        shape.addRoundedRect(box, theme.RADIUS["field"] + 2, theme.RADIUS["field"] + 2)
        p.setClipPath(shape)
        ratio = self.devicePixelRatioF()
        small = self.image.scaled(round(s.width() * ratio), round(s.height() * ratio), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        p.drawImage(QRectF(0, 0, s.width(), s.height()), small)
        p.setClipping(False)
        p.setPen(QPen(QColor(self.colours["line"]), 1))
        p.drawPath(shape)
        p.end()


class Body(QTextEdit):
    """The text of the email, as high as it is long."""
    grown, typed, begun = pyqtSignal(), pyqtSignal(str), pyqtSignal()

    def __init__(self):
        super().__init__()
        self.most, self._setting = BODY_MOST, False
        self.setAcceptRichText(False)
        self.setTabChangesFocus(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document().setDocumentMargin(0)
        self.textChanged.connect(self._on_text)

    def show_text(self, text):
        if text == self.toPlainText():
            return
        self._setting = True
        try:
            self.setPlainText(text)
            cur = QTextCursor(self.document())
            cur.select(QTextCursor.SelectionType.Document)
            air = QTextBlockFormat()
            air.setLineHeight(138, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
            cur.mergeBlockFormat(air)
            air.setLineHeight(70, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)     # an empty line is a gap, not a line
            block = self.document().firstBlock()
            while block.isValid():
                if not block.text().strip():
                    QTextCursor(block).mergeBlockFormat(air)
                block = block.next()
        finally:
            self._setting = False
        self.fit()

    def fit(self):
        self.document().setTextWidth(max(self.viewport().width(), 100))
        want = int(self.document().size().height()) + 2
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded if want > self.most else Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        if self.height() != min(want, self.most) or self.minimumHeight() != self.maximumHeight():
            self.setFixedHeight(max(min(want, self.most), 24))
            self.grown.emit()

    def _on_text(self):
        if not self._setting:
            self.typed.emit(self.toPlainText())
            self.fit()

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.begun.emit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.fit()


class MailCard(QWidget):
    said = pyqtSignal(str, str)         # words that go on as the next turn, and the way whose button it was
    grown = pyqtSignal()                # its height changed
    _news = pyqtSignal()                # the draft is new, told from any thread

    def __init__(self, draft, look=""):
        super().__init__()
        self.draft, self.colours = draft, SHEETS[look or scheme()]
        self._asking = self._busy = self._chips_on = False
        self._shown_people = self._shown_files = self._shown_ways = None
        self._soon = QTimer(self)               # while the words come, a few of them at once
        self._soon.setSingleShot(True)
        self._soon.setInterval(30)
        self._soon.timeout.connect(self.show_draft)
        self._news.connect(lambda: self._soon.isActive() or self._soon.start())
        self._build()
        self._tell = self._news.emit
        draft.listeners.append(self._tell)
        self.show_draft()

    def leave(self):
        """It shows this draft no longer."""
        if self._tell in self.draft.listeners:
            self.draft.listeners.remove(self._tell)
        self._soon.stop()

    # ---------------------------------------------------------------- the parts
    def _build(self):
        c, sp, ty = self.colours, theme.SPACE, theme.TYPE
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(sp["m"])
        self.sheet = QFrame()
        self.sheet.setObjectName("sheet")
        self.sheet.setStyleSheet(f"QFrame#sheet {{ background: {c['ground']}; border: 1px solid {c['edge']}; border-radius: {theme.RADIUS['panel']}px; }}")
        s = QVBoxLayout(self.sheet)
        s.setContentsMargins(sp["l"] + 4, sp["l"], sp["l"] + 4, sp["l"] + 4)
        s.setSpacing(sp["m"])
        top = QHBoxLayout()
        top.setSpacing(sp["s"])
        self.people = QVBoxLayout()
        self.people.setSpacing(sp["s"])
        top.addLayout(self.people, 1)
        self.badge = Badge(c["badge"])
        top.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight)
        s.addLayout(top)
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet(f"background: {c['line']}; border: none;")
        s.addWidget(line)
        plain = f"background: transparent; border: none; padding: 0; color: {c['text']}; selection-background-color: {theme.SIGNAL}; selection-color: {theme.INK};"
        self.subject = QLineEdit()
        self.subject.setPlaceholderText(tr("Subject"))
        self.subject.setAccessibleName(tr("Subject"))
        family = theme.heading_family()
        self.subject.setStyleSheet(f"QLineEdit {{ {plain} {'font-family: ' + repr(family) + ';' if family else ''} font-size: {ty['title']}px; font-weight: 700; min-height: 28px; }}")
        self.subject.setTextMargins(-2, 0, 0, 0)        # Qt keeps two pixels before the text: it stands where the rest stands
        self.subject.textEdited.connect(self._typed_subject)
        s.addWidget(self.subject)
        self.body = Body()
        self.body.setAccessibleName(tr("Text"))
        self.body.setStyleSheet(f"QTextEdit {{ {plain} font-size: {ty['lead']}px; }}")
        self.body.typed.connect(self._typed_body)
        self.body.begun.connect(self.draft.keep)
        self.body.grown.connect(self.grown.emit)
        s.addWidget(self.body)
        self.files = QVBoxLayout()
        self.files.setContentsMargins(0, sp["xs"], 0, 0)
        self.files.setSpacing(sp["s"])
        s.addLayout(self.files)
        v.addWidget(self.sheet)
        self.line = QLabel()                    # what is missing, what to look at, what became of it
        self.line.setWordWrap(True)
        self.line.setTextFormat(Qt.TextFormat.PlainText)
        v.addWidget(self.line)
        self.small = QWidget()
        chips = QHBoxLayout(self.small)
        chips.setContentsMargins(0, 0, 0, 0)
        chips.setSpacing(sp["s"])
        self.chips = []
        for label, words in ((tr("Shorter"), tr("Make it shorter")), (tr("More formal"), tr("More formal, please")), ("", ""), (tr("Without picture"), tr("Without the picture, please"))):
            b = self._chip(label)
            b.setProperty("words", words)
            b.clicked.connect(lambda _=False, b=b: self.said.emit(b.property("words"), ""))
            chips.addWidget(b)
            self.chips.append(b)
        chips.addStretch()
        v.addWidget(self.small)
        self.actions = QWidget()
        self.buttons = QHBoxLayout(self.actions)
        self.buttons.setContentsMargins(0, 0, 0, 0)
        self.buttons.setSpacing(sp["s"])
        v.addWidget(self.actions)

    def _chip(self, label, on_sheet=False):
        b = QPushButton(label)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        text, line, over = (self.colours["text"], self.colours["line"], self.colours["badge"]) if on_sheet else (theme.TEXT_MUTED, theme.LINE_STRONG, theme.SURFACE_HIGH)
        b.setStyleSheet(f"QPushButton {{ font-size: {theme.TYPE['caption']}px; font-weight: 500; color: {text}; background: transparent; border: 1px solid {line}; border-radius: 13px; padding: 3px 12px; min-height: 18px; }}"
                        f"QPushButton:hover {{ background: {over}; }} QPushButton:disabled {{ color: {theme.DISABLED}; }}")
        return b

    # ---------------------------------------------------------------- what stands there
    def show_draft(self):
        d, c = self.draft, self.colours
        writing = d.state == "writing"
        editable = d.state in ("ready", "opened")
        if self.subject.text() != d.subject:
            self.subject.setText(d.subject)
            self.subject.setCursorPosition(0)
        self.body.show_text(d.body if d.body or not writing else tr("Writing …"))
        for w in (self.subject, self.body):
            w.setReadOnly(not editable)
        people = [(p.name, p.address, tuple(p.choices)) for p in d.people], d.looking, editable, tuple(w.id for w in d.ways if w.does == "look")
        if people != self._shown_people:
            self._shown_people = people
            self._show_people(editable)
        files = [(f.name, f.path, len(f.png)) for f in d.files], editable
        if files != self._shown_files:
            self._shown_files = files
            self._show_files(editable)
        text, colour = {"writing": (tr("Writing …"), c["muted"]), "ready": (tr("Not sent yet"), c["muted"]), "opened": (tr("Not sent yet"), c["muted"]), "sending": (tr("Is being sent …"), c["muted"]),
                        "sent": (tr("Sent"), c["good"]), "drafted": (tr("In your drafts"), c["good"]), "gone": (tr("Thrown away"), c["muted"])}[d.state]
        self.badge.say(text, colour, d.state in ("sent", "drafted"))
        check = [x for x in d.check if x in f"{d.subject}\n{d.body}"]
        note = tr("Please look at this, you did not say it: {what}", what=", ".join(check[:5])) if check and editable else d.note if editable else ""
        self.line.setText(note)
        self.line.setStyleSheet(theme.caption_css(theme.WARN if check else theme.TEXT_MUTED))
        self.line.setVisible(bool(note))
        self._show_buttons(editable, writing)
        self.grown.emit()

    def _empty(self, layout):
        while layout.count():
            item = layout.takeAt(0)
            if item.widget() is not None:
                item.widget().hide()
                item.widget().deleteLater()
            elif item.layout() is not None:
                self._empty(item.layout())

    def _show_people(self, editable):
        self._empty(self.people)
        d, c = self.draft, self.colours
        for p in d.people or [None]:
            row = QHBoxLayout()
            row.setSpacing(theme.SPACE["m"])
            row.addWidget(Initials((p.name or p.address) if p else ""), 0, Qt.AlignmentFlag.AlignTop)
            who = QVBoxLayout()
            who.setSpacing(1)
            if p and p.name and p.name != p.address:
                name = QLabel(p.name)
                name.setTextFormat(Qt.TextFormat.PlainText)
                name.setStyleSheet(theme.heading_css(theme.TYPE["lead"], 700) + f" color: {c['text']};")
                who.addWidget(name)
            field = QLineEdit(p.address if p else "")
            field.setAccessibleName(tr("Address"))
            field.setTextMargins(-2, 0, 0, 0)
            field.setReadOnly(not editable)
            missing = editable and not (p and p.address)
            field.setPlaceholderText(tr("{name} is looking for the address …", name=d.looking) if d.looking and p else tr("Which address?") if p else tr("Who shall get it? Name or address") if editable else "")
            field.setStyleSheet(f"QLineEdit {{ background: {c['field'] if missing else 'transparent'}; border: none; border-radius: 6px; padding: {'5px 8px' if missing else '0'}; min-height: 18px; color: {c['muted'] if not missing else c['text']};"
                                f" font-size: {theme.TYPE['body']}px; selection-background-color: {theme.SIGNAL}; selection-color: {theme.INK}; }}")
            field.editingFinished.connect(lambda p=p, field=field: self._typed_address(p, field))
            who.addWidget(field)
            offers = [(f"{n} · {a}" if n and n != a.split("@")[0] else a, lambda _=False, p=p, n=n, a=a: self._pick(p, n, a)) for n, a in (p.choices if p and not p.address and editable else [])]
            offers += [(w.label, lambda _=False, w=w: self.said.emit(w.label, w.id)) for w in d.ways if w.does == "look" and p and not p.address and editable and not p.choices and not d.looking]
            if offers:
                for label, act in offers:
                    who.addSpacing(theme.SPACE["xs"])
                    b = self._chip(label, on_sheet=True)
                    b.clicked.connect(act)
                    who.addWidget(b, 0, Qt.AlignmentFlag.AlignLeft)
            row.addLayout(who, 1)
            self.people.addLayout(row)

    def _show_files(self, editable):
        self._empty(self.files)
        c = self.colours
        for f in self.draft.files:
            if f.png and not QImage.fromData(f.png).isNull():
                photo = Photo(f, c)
                photo.can_drop = editable
                photo.dropped.connect(lambda f=f: self._drop(f))
                photo.pressed.connect(lambda f=f: self._copy(f))
                self.files.addWidget(photo)
                continue
            row = QFrame()
            row.setObjectName("file")
            row.setStyleSheet(f"QFrame#file {{ background: {c['field']}; border: none; border-radius: {theme.RADIUS['field']}px; }}")
            h = QHBoxLayout(row)
            h.setContentsMargins(theme.SPACE["m"], theme.SPACE["s"], theme.SPACE["s"], theme.SPACE["s"])
            name = QLabel(f.name)
            name.setTextFormat(Qt.TextFormat.PlainText)
            name.setWordWrap(True)
            name.setStyleSheet(f"color: {c['text']}; font-size: {theme.TYPE['body']}px;")
            h.addWidget(name, 1)
            size = QLabel(f"{f.size / 1_000_000:.1f} MB" if f.size >= 1_000_000 else f"{max(1, round(f.size / 1000))} KB")
            size.setStyleSheet(f"color: {c['muted']}; font-size: {theme.TYPE['caption']}px;")
            h.addWidget(size)
            if editable:
                b = self._chip(tr("Remove"), on_sheet=True)
                b.clicked.connect(lambda _=False, f=f: self._drop(f))
                h.addWidget(b)
            self.files.addWidget(row)

    def _show_buttons(self, editable, writing):
        d = self.draft
        self._chips_on = (editable or writing) and not self._asking
        self.small.setVisible(self._chips_on)
        self.actions.setVisible((editable or writing) and not self._asking)
        other = ("In English", "In English, please") if not d.lang.startswith("en") else ("In German", "In German, please")
        self.chips[2].setText(tr(other[0]))
        self.chips[2].setProperty("words", tr(other[1]))
        self.chips[3].setVisible(bool(d.files))
        self.chips[3].setText(tr("Without picture") if all(f.png for f in d.files) else tr("Without attachment"))
        for b in self.chips:
            b.setEnabled(editable and not self._busy)
        ways = [w for w in mail_ways.in_order(d) if w.does != "look"]
        key = [(w.id, w.label) for w in ways], editable and not self._busy, d.addressed
        if key == self._shown_ways:
            return
        self._shown_ways = key
        self._empty(self.buttons)
        for i, w in enumerate(ways[:2]):
            b = QPushButton(w.label)
            b.setDefault(i == 0)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)    # an Enter meant for the text sends nothing
            b.setEnabled(editable and not self._busy and (w.does == "open" or d.addressed))
            if d.files and not w.files:
                b.setToolTip(tr("The file lies on the clipboard then: Ctrl+V puts it in.") if w.does == "open" else mail_ways.without_file(w))
            b.clicked.connect(lambda _=False, w=w: self.said.emit(w.label, w.id))
            self.buttons.addWidget(b)
        rest = ways[2:]
        if rest:
            more = QPushButton(tr("More"))
            more.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            more.setEnabled(editable and not self._busy)
            menu = QMenu(more)
            for w in rest:
                menu.addAction(w.label, lambda w=w: self.said.emit(w.label, w.id))
            more.setMenu(menu)
            self.buttons.addWidget(more)
        self.buttons.addStretch()

    # ---------------------------------------------------------------- what the window around it knows
    def asking(self, on):
        """A question about it is open (Yes and No stand below): its own buttons are away."""
        if on != self._asking:
            self._asking = on
            self.show_draft()

    def busy(self, on):
        if on != self._busy:
            self._busy = on
            self.show_draft()

    def give(self, over) -> int:
        """So many pixels too high for the screen: the picture gets smaller first, then the text scrolls, then the small buttons go.
        How many of them it gave; 0 brings all of it back."""
        photos = [w for i in range(self.files.count()) if isinstance(w := self.files.itemAt(i).widget(), Photo)]
        for w in photos:
            w.most = PICTURE_MOST
            w.setFixedHeight(w.size_in(max(w.width(), 100)).height())
        self.body.blockSignals(True)            # (it is the window that asks: telling it would begin all over again)
        self.body.most = BODY_MOST
        self.body.fit()
        self.small.setVisible(self._chips_on)
        given = 0
        for w in photos:
            take = min(max(over - given, 0), max(w.height() - PICTURE_LEAST, 0))
            if take:
                w.most = w.height() - take
                w.setFixedHeight(w.most)
                given += take
        for least in (BODY_LEAST, BODY_LEAST // 2):
            take = min(max(over - given, 0), max(self.body.height() - least, 0))
            if take:
                self.body.most = self.body.height() - take
                self.body.fit()
                given += take
            if over > given and least == BODY_LEAST and self._chips_on:
                given += self.small.sizeHint().height() + self.layout().spacing()
                self.small.hide()
        self.body.blockSignals(False)
        for w in (self.sheet, self.small, self.actions, self):      # what the layouts remember of their parts is from before
            w.updateGeometry()
            w.layout().invalidate()
            w.layout().activate()
        width = max(self.width(), 100)
        self.setFixedHeight(self.layout().totalHeightForWidth(width) if self.layout().hasHeightForWidth() else self.layout().totalSizeHint().height())
        return given

    # ---------------------------------------------------------------- what the person does to it
    def _typed_subject(self, text):
        self.draft.keep()
        self.draft.subject = text

    def _typed_body(self, text):
        self.draft.body = text

    def _typed_address(self, person, field):
        text = field.text().strip()
        m = mail_draft.ADDRESS.search(text)
        if person is None:
            if not text:
                return
            self.draft.people = [mail_draft.Person(mail_draft.name_of(m[0]), m[0].lower(), "typed") if m else mail_draft.Person(text)]
        elif (m[0].lower() if m else "") == person.address:
            return
        else:
            person.address, person.where = (m[0].lower(), "typed") if m else ("", "")
        self.draft.changed()

    def _pick(self, person, name, address):
        person.name, person.address, person.where, person.choices = name or person.name, address, "typed", []
        self.draft.changed()

    def _drop(self, file):
        self.draft.keep()
        self.draft.changed(files=[f for f in self.draft.files if f is not file])
        if re.search(r"\b(?:angehängt|anhang|anlage|anbei|attach\w*|enclosed)\b", self.draft.body, re.I) and not self.draft.files:
            self.said.emit(tr("Without the picture, please"), "")   # the text still speaks of it

    def _copy(self, file):
        try:
            done = mail_ways.to_clipboard([file])
        except (OSError, MemoryError):
            done = False
        if done:
            self.draft.changed(note=tr("The picture is on the clipboard."))
