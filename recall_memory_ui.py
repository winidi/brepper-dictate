"""What Recall holds and what the person decides about it, in one window.

    MemoryWindow(service, parent)   how it stands, with a pause of an hour; what is
                                    kept, in numbers; forgetting a time, a site or
                                    all of it; what is never read; whether Windows
                                    encrypts the drive

Everything it says comes from recall_controls.py (part of the service), read
and done off the GUI thread. changed: something was deleted or paused.
"""
import threading
from datetime import datetime

from PyQt6.QtCore import QLocale, Qt, pyqtSignal
from PyQt6.QtWidgets import QCheckBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout

import core
import i18n
import theme
from i18n import tr
from recall_ui import chip_css, emit, notes_said

PAUSE_MIN = 60


def count(n) -> str:
    return QLocale(QLocale.Language.German if i18n.language() == "de" else QLocale.Language.English).toString(int(n or 0))


def size(n) -> str:
    return tr("{n} MB", n=count(max(1, round((n or 0) / 1e6)))) if (n or 0) < 1e9 else tr("{n} GB", n=f"{n / 1e9:.1f}")


def date_said(ms) -> str:
    where = QLocale(QLocale.Language.German if i18n.language() == "de" else QLocale.Language.English)
    d = datetime.fromtimestamp(ms / 1000)
    return where.toString(d.date(), "d. MMMM yyyy" if i18n.language() == "de" else "MMMM d, yyyy")


class MemoryWindow(QDialog):
    changed = pyqtSignal()
    _kept = pyqtSignal(object)
    _gone = pyqtSignal(object)

    def __init__(self, service, parent=None):
        super().__init__(parent)
        self.service, self.kept = service, None
        self.setWindowTitle(tr("What Recall remembers"))
        self.setMinimumWidth(600)
        v = QVBoxLayout(self)
        v.setContentsMargins(*[theme.SPACE["xl"]] * 4)
        v.setSpacing(theme.SPACE["m"])

        self.state, self.state_note = self._label(theme.heading_css(theme.TYPE["title"])), self._label(theme.note_css())
        self.pause_btn = QPushButton(tr("Pause for an hour"))
        self.pause_btn.clicked.connect(self._pause)
        top = QHBoxLayout()
        words = QVBoxLayout()
        words.setSpacing(theme.SPACE["xs"])
        words.addWidget(self.state)
        words.addWidget(self.state_note)
        top.addLayout(words, 1)
        top.addWidget(self.pause_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        v.addLayout(top)

        box = self._card(v, tr("Kept"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(theme.SPACE["xl"])
        grid.setVerticalSpacing(0)
        self.numbers = {}
        for i, (key, name) in enumerate((("pages", tr("pages")), ("sites", tr("sites")), ("notes", tr("notes of yours")), ("bytes", tr("on the drive")))):
            self.numbers[key], below = self._label(theme.heading_css(theme.TYPE["display"])), self._label(theme.caption_css(theme.TEXT_MUTED), name)
            for row, w in enumerate((self.numbers[key], below)):
                w.setWordWrap(False)
                grid.addWidget(w, row, i)
            grid.setColumnStretch(i, 1)
        box.addLayout(grid)
        self.kept_note = self._label(theme.caption_css())
        box.addWidget(self.kept_note)

        box = self._card(v, tr("Forget"))
        row = QHBoxLayout()
        row.setSpacing(theme.SPACE["s"])
        self.forget_btns = {}
        for what, name in (("hour", tr("The last hour")), ("today", tr("Today")), ("week", tr("The last 7 days")), ("site", tr("A site …")), ("everything", tr("Everything …"))):
            b = self.forget_btns[what] = QPushButton(name)
            b.setStyleSheet(chip_css())
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setAutoDefault(False)
            b.clicked.connect(lambda _=False, what=what: self._forget(what))
            row.addWidget(b)
        row.addStretch()
        box.addLayout(row)
        self.notes_too = QCheckBox(tr("My own notes of that time as well"))
        box.addWidget(self.notes_too)
        self.said = self._label(theme.caption_css(theme.SIGNAL_BRIGHT))
        self.said.hide()
        box.addWidget(self.said)

        box = self._card(v, tr("Never read"))
        self.never = self._label(theme.note_css())
        box.addWidget(self.never)
        self.disk = self._label(theme.note_css())
        v.addWidget(self.disk)
        v.addStretch()
        close = QPushButton(tr("Close"))
        close.setDefault(True)
        close.clicked.connect(self.accept)
        foot = QHBoxLayout()
        foot.addStretch()
        foot.addWidget(close)
        v.addLayout(foot)
        self._kept.connect(self._on_kept)
        self._gone.connect(self._on_gone)
        self.load()

    @staticmethod
    def _label(css, text="") -> QLabel:
        w = QLabel(text)
        w.setTextFormat(Qt.TextFormat.PlainText)
        w.setWordWrap(True)
        w.setStyleSheet(css)
        return w

    def _card(self, v, title) -> QVBoxLayout:
        frame = QFrame()
        frame.setObjectName("card")
        frame.setStyleSheet(theme.card_css("QFrame#card"))
        inner = QVBoxLayout(frame)
        inner.setContentsMargins(*[theme.SPACE["l"]] * 4)
        inner.setSpacing(theme.SPACE["s"])
        inner.addWidget(self._label(theme.caption_css(theme.TEXT_MUTED), title))
        v.addWidget(frame)
        return inner

    # ------------------------------------------------------------------ what it says
    def _work(self, signal, do):
        def work():
            try:
                got = do()
            except Exception as e:  # noqa: BLE001 — said in the window
                core.log.exception("recall: the window of what is kept")
                got = e
            emit(self, signal, got)
        threading.Thread(target=work, name="recall-memory", daemon=True).start()

    def load(self):
        self._work("_kept", self.service.what_is_kept)

    def _on_kept(self, k):
        if isinstance(k, Exception):
            self.state.setText(tr("Could not read what Recall holds: {err}", err=k))
            return
        self.kept, until = k, k["paused_until"]
        self.state.setText(tr("Recall is paused") if k["paused"] else tr("Recall reads along"))
        self.state_note.setText(tr("Until {time}. It goes on by itself.", time=f"{datetime.fromtimestamp(until / 1000):%H:%M}") if until else
                                tr("Until you go on in the settings.") if k["paused"] else
                                tr("What you read in the browser. The memory lies on this computer.") + " " +
                                (tr("For an answer the passages that fit go to the cloud model you chose, your own notes never.") if k.get("cloud") else tr("Nothing of it leaves it.")))
        self.pause_btn.setText(tr("Go on reading") if until else tr("Pause for an hour"))
        self.pause_btn.setVisible(bool(until) or not k["paused"])
        for key, label in self.numbers.items():
            label.setText(size(k["bytes"]) if key == "bytes" else count(k[key]))
        self.kept_note.setText(" ".join(x for x in (
            tr("Since {date}.", date=date_said(k["since"])) if k["since"] else "",
            tr("{n} texts you typed yourself.", n=count(k["typed"])) if k["typed"] else "",
            tr("Kept for good.") if k["days"] is None or k["days"] < 0 else tr("Deleted by itself after {n} days.", n=k["days"])) if x))
        never = ", ".join([tr("private windows"), tr("passwords and card numbers")] + [x["label"] for x in k["never"]])
        self.never.setText(never[:1].upper() + never[1:] + "." + ("\n" + tr("Your own list: {sites}", sites=", ".join(k["own_sites"])) if k["own_sites"] else ""))
        self.disk.setText({"open": tr("Windows does not encrypt this drive. Whoever gets hold of the computer could read the file. You can change that in Windows: "
                                      "Settings > Privacy & security > Device encryption."),
                           "encrypted": tr("Windows encrypts this drive: without your sign-in nobody can read the file.")}.get(k["disk"], ""))
        self.disk.setVisible(bool(self.disk.text()))
        self.notes_too.setVisible(k["notes"] > 0)
        self._fit()

    def _fit(self):
        """As high as its texts need at this width: a dialog does not see by itself that a line became two."""
        self.layout().activate()
        high = self.layout().totalHeightForWidth(self.width())
        self.setMinimumHeight(high)
        self.resize(self.width(), high)

    def _pause(self):
        paused = bool(self.kept and self.kept["paused_until"])
        self._work("_gone", lambda: self.service.go_on() if paused else self.service.pause_for(PAUSE_MIN))

    # ------------------------------------------------------------------ forgetting
    def _forget(self, what):
        host, notes = "", self.notes_too.isChecked() and self.notes_too.isVisibleTo(self)
        if what == "site":
            host, ok = theme.ask_text(self, "Recall", tr("Which site? (e.g. example.com)"))
            host = host.strip().lower().removeprefix("https://").removeprefix("http://").removeprefix("www.").split("/")[0]
            if not ok or not host:
                return
        n = self.kept["notes"] if self.kept else 0
        question = {
            "hour": tr("Delete what Recall read in the last hour?"), "today": tr("Delete what Recall read today?"),
            "week": tr("Delete what Recall read in the last 7 days?"), "site": tr("Delete what Recall read on {site}?", site=host),
            "everything": tr("Delete everything Recall ever read?")}[what]
        if what == "everything" and n:
            question += " " + tr("Your own notes go too: {n}.", n=notes_said(n))
        elif notes:
            question += " " + tr("Your own notes of it go too.")
        if theme.ask(self, "Recall", question + " " + tr("This cannot be undone.")) != QMessageBox.StandardButton.Yes:
            return
        for b in self.forget_btns.values():
            b.setEnabled(False)
        now = datetime.now()
        since = {"hour": now.timestamp() - 3600, "today": now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp(), "week": now.timestamp() - 7 * 86400}.get(what)

        def do():
            gone = self.service.forget(what, host=host, notes=notes)
            import conversations
            conversations.drop_backend("recall", **({"host": host} if host else {"since": since} if since else {}))      # they quote what was read
            return gone
        self._work("_gone", do)

    def _on_gone(self, got):
        for b in self.forget_btns.values():
            b.setEnabled(True)
        if isinstance(got, Exception):
            theme.warn(self, "Recall", tr("That did not work: {err}", err=got))
        elif isinstance(got, dict):
            self.said.setText(tr("Deleted: {n} texts.", n=count(got["texts"])) + (" " + tr("And {n}.", n=notes_said(got["notes"])) if got["notes"] else "") if got["texts"] or got["notes"]
                              else tr("There was nothing of it."))
            self.said.show()
        self.load()                 # (and it fits itself to the new line then)
        self.changed.emit()
