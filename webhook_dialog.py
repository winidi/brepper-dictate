"""The "Webhooks" window of Settings > Circle: the user pastes the addresses
of their webhooks or drops a file (an n8n workflow, a Node-RED flow, Home
Assistant automations); what is found (webhook_import) shows as a list to
tick, named by the user's text model where it came without a clear name.
A webhook that came with its path only needs its server: that is taken from
the other addresses, or looked for in the local network.

What is ticked comes back in .chosen: [{"name", "url", "output", "kind"}].
"""
import threading

from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QApplication, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                             QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QTreeWidget,
                             QTreeWidgetItem, QVBoxLayout, QWidget)

import core
import theme
import webhook
import webhook_import as wi
from i18n import tr

KEY = Qt.ItemDataRole.UserRole
SHOWN = Qt.ItemDataRole.UserRole.value + 1      # the name as shown, to tell an edit from a tick


class _Signals(QObject):
    servers = pyqtSignal(str, object)        # kind, [addresses found]
    named = pyqtSignal(int, object)          # round, {key: {"name", "about"}} or None


class _PasteBox(QPlainTextEdit):
    """Text to paste into; a file dropped on it is read instead of its path written."""
    files_dropped = pyqtSignal(list)

    @staticmethod
    def _files(source):
        if source is None or not source.hasUrls():
            return []
        return [u.toLocalFile() for u in source.urls() if u.isLocalFile()]

    def canInsertFromMimeData(self, source):
        return bool(self._files(source)) or super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source):
        files = self._files(source)
        if files:
            self.files_dropped.emit(files)
        else:
            super().insertFromMimeData(source)


def _answer_label(output) -> str:
    return {"window": tr("answer window"), "type": tr("typed in")}.get(output, tr("short message"))


class WebhooksDialog(QDialog):

    def __init__(self, cfg, existing, free: int, place: str, parent=None):
        """existing: the webhook addresses already on the circle, each with the
        name of its entry (a dict) or without (a list); free: empty places
        where they would go; place: its name (a tile's, or "")."""
        super().__init__(parent)
        self.cfg = cfg
        pairs = existing.items() if isinstance(existing, dict) else ((u, "") for u in existing)
        self.existing = {u.strip(): n or "" for u, n in pairs if u and u.strip()}
        self.free, self.place = free, place
        self.items = []
        self.files = {}                  # path -> its text
        self.chosen = None
        self._edited = {}                # key -> the name the user gave
        self._off = set()                # keys the user unticked
        self._named = {}                 # key -> what the text model said
        self._asked = set()              # keys sent to the text model
        self._round = 0
        self._naming = False
        self._no_model = False
        self._searched = set()
        self._servers = {}               # kind -> (line, note)
        self._sig = _Signals()
        self._sig.servers.connect(self._found_servers)
        self._sig.named.connect(self._got_names)
        self.setWindowTitle(tr("Webhooks"))
        self.setMinimumSize(660, 620)

        v = QVBoxLayout(self)
        v.setContentsMargins(20, 18, 20, 14)
        intro = QLabel(tr("Paste the addresses of your webhooks, one a line, with a name in front if you like. "
                          "Or drop a file here: an n8n workflow, a Node-RED flow, Home Assistant automations. "
                          "Each webhook becomes an entry: what you say goes to it."))
        intro.setWordWrap(True)
        v.addWidget(intro)
        self.paste = _PasteBox()
        self.paste.setPlaceholderText(tr("Lamp on: http://192.168.0.20:8123/api/webhook/…"))
        self.paste.setFixedHeight(96)
        self.paste.files_dropped.connect(self.add_files)
        self._read_timer = QTimer(self)
        self._read_timer.setSingleShot(True)
        self._read_timer.setInterval(350)
        self._read_timer.timeout.connect(self._read)
        self.paste.textChanged.connect(self._read_timer.start)
        v.addWidget(self.paste)
        row = QHBoxLayout()
        self.open_btn = QPushButton(tr("Open a file …"))
        self.open_btn.clicked.connect(self._open_file)
        row.addWidget(self.open_btn)
        self.files_label = QLabel()
        self.files_label.setWordWrap(True)
        row.addWidget(self.files_label, 1)
        v.addLayout(row)
        self.server_box = QWidget()
        self.server_form = QFormLayout(self.server_box)
        self.server_form.setContentsMargins(0, 0, 0, 0)
        self.server_box.hide()
        v.addWidget(self.server_box)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels([tr("Entry"), tr("What it does")])
        self.tree.setRootIsDecorated(False)
        self.tree.setWordWrap(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.setColumnWidth(0, 200)
        self.tree.itemChanged.connect(self._item_changed)
        self.tree.itemDoubleClicked.connect(lambda item, col: self.tree.editItem(item, 0)
                                            if item.flags() & Qt.ItemFlag.ItemIsEditable else None)
        v.addWidget(self.tree, 1)
        hint = QLabel(tr("Double-click a name to change it."))
        hint.setStyleSheet(f"color: {theme.TEXT_MUTED};")
        v.addWidget(hint)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("Answer:")))
        self.output_box = QComboBox()
        self.output_box.addItem(tr("As suggested for each"), "")
        self.output_box.addItem(tr("Answer window (Insert, follow-ups)"), "window")
        self.output_box.addItem(tr("Typed straight in where the cursor is"), "type")
        self.output_box.addItem(tr("No answer: done in the background, a short message"), "quiet")
        self.output_box.setToolTip(tr("For every webhook ticked here. Each entry can be changed later."))
        row.addWidget(self.output_box, 1)
        v.addLayout(row)
        self.status = QLabel(tr("Nothing found yet."))
        self.status.setWordWrap(True)
        v.addWidget(self.status)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.add_btn = self.buttons.addButton(tr("Add"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.add_btn.setEnabled(False)
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        v.addWidget(self.buttons)

    def start(self):
        """What is on the clipboard comes in by itself, if webhooks are in it:
        copy the address there, open this window, done."""
        text = (QApplication.clipboard().text() or "")[:200000]
        if wi.find(text):
            self.paste.setPlainText(text)
            self._read()

    # --- what is pasted and dropped ----------------------------------------------------

    def _open_file(self):
        paths, _ = QFileDialog.getOpenFileNames(self, tr("Open a file …"), "",
                                                tr("Workflows and automations (*.json *.yaml *.yml *.txt);;"
                                                   "All files (*)"))
        if paths:
            self.add_files(paths)

    def add_files(self, paths):
        for p in paths:
            try:
                self.files[p] = wi.read_file(p)
            except OSError as e:
                core.log.warning("could not read %s: %s", p, e)
        self._read()

    def _read(self):
        self._read_timer.stop()
        found, seen = [], set()
        for text in [self.paste.toPlainText()] + list(self.files.values()):
            for item in wi.find(text, self.existing):
                k = wi.key(item)
                if k not in seen:
                    seen.add(k)
                    found.append(item)
        self.items = found
        names = []
        for p, text in self.files.items():
            n = len(wi.find(text))
            names.append(f"{p.replace(chr(92), '/').rsplit('/', 1)[-1]} ({n})")
        self.files_label.setText(tr("Read: {files}", files=", ".join(names)) if names else "")
        self._fill_servers()
        self._show()
        self._name_them()

    # --- servers of webhooks that came with their path only ----------------------------------

    def _fill_servers(self):
        known = wi.bases(self.items, self.existing)
        needed = sorted({i["kind"] for i in self.items if not i["url"] and i["kind"]})
        for kind in needed:
            if kind not in self._servers:
                line = QLineEdit()
                line.setPlaceholderText(f"http://192.168.0.20:{wi.PORTS[kind]}")
                line.textChanged.connect(lambda _: self._show())
                look = QPushButton(tr("Look in the network"))
                look.clicked.connect(lambda _, k=kind: self._search(k))
                note = QLabel()
                note.setWordWrap(True)
                note.setStyleSheet(f"color: {theme.TEXT_MUTED};")
                box = QWidget()
                h = QHBoxLayout(box)
                h.setContentsMargins(0, 0, 0, 0)
                h.addWidget(line, 1)
                h.addWidget(look)
                self.server_form.addRow(tr("{server} runs at:", server=wi.LABELS[kind]), box)
                self.server_form.addRow(note)
                self._servers[kind] = (line, note, box)
            line, note, box = self._servers[kind]
            if not line.text().strip() and known.get(kind):
                line.blockSignals(True)
                line.setText(known[kind])
                line.blockSignals(False)
                note.setText(tr("Taken from your other addresses for {server}.", server=wi.LABELS[kind]))
            if not line.text().strip() and kind not in self._searched:
                self._search(kind)
        for kind, (line, note, box) in self._servers.items():
            self.server_form.setRowVisible(box, kind in needed)
            self.server_form.setRowVisible(note, kind in needed)
        self.server_box.setVisible(bool(needed))

    def _search(self, kind):
        self._searched.add(kind)
        line, note, _ = self._servers[kind]
        note.setText(tr("Looking for {server} in your network …", server=wi.LABELS[kind]))

        def run():
            try:
                found = wi.search(kind)
            except Exception:
                core.log.exception("looking for %s failed", kind)
                found = []
            try:
                self._sig.servers.emit(kind, found)
            except RuntimeError:
                pass                     # the window is gone
        threading.Thread(target=run, daemon=True).start()

    def _found_servers(self, kind, found):
        line, note, _ = self._servers[kind]
        if not found:
            note.setText(tr("Not found in your network. Enter the address you open {server} with in the "
                            "browser, like {example}.", server=wi.LABELS[kind],
                            example=f"http://192.168.0.20:{wi.PORTS[kind]}"))
            return
        if not line.text().strip():
            line.setText(found[0])
        note.setText(tr("Found in your network: {where}.", where=", ".join(webhook.host_of(u) for u in found)))

    def servers(self) -> dict:
        out = {}
        for kind, (line, _, _) in self._servers.items():
            text = line.text().strip().rstrip("/")
            if text and "://" not in text:
                text = "http://" + text
            if webhook.valid_url(text):
                out[kind] = text
        return out

    # --- names from the text model -------------------------------------------------------

    def _name_them(self):
        """Ask the text model about the webhooks it has not seen yet, in a thread."""
        new = [i for i in self.items if wi.key(i) not in self._asked]
        if not new or self._no_model:
            return
        self._asked.update(wi.key(i) for i in new)
        self._round += 1
        n, cfg = self._round, self.cfg
        self._naming = True
        self._refresh_status()

        def run():
            try:
                said = wi.suggest(cfg, new)
                result = None if said is None else {wi.key(new[k - 1]): v for k, v in said.items()
                                                    if 1 <= k <= len(new)}
            except Exception as e:
                core.log.warning("the text model could not name the webhooks: %s", e)
                result = {}
            try:
                self._sig.named.emit(n, result)
            except RuntimeError:
                pass
        threading.Thread(target=run, daemon=True).start()

    def _got_names(self, n, result):
        if n == self._round:
            self._naming = False
        if result is None:
            self._no_model = True
        else:
            self._named.update(result)
        self._show()

    def _name(self, item) -> str:
        k = wi.key(item)
        if k in self._edited:
            return self._edited[k]
        # A name the user wrote (on the line, in the file, in the address:
        # "steckdose-…") stays theirs; the text model names only the rest.
        return item["name"] or self._named.get(k, {}).get("name", "")

    # --- the list --------------------------------------------------------------------------

    def _show(self):
        servers = self.servers()
        self.tree.blockSignals(True)
        self.tree.clear()
        for n, item in enumerate(self.items, 1):
            k = wi.key(item)
            url = wi.address(item, servers)
            known = item["known"] or url in self.existing
            name = self._name(item) or tr("Webhook {n}", n=n)
            about = self._named.get(k, {}).get("about", "")
            usable = bool(url) and not known
            if known:
                there = self.existing.get(url, "")
                head = (tr("Already on your circle as \"{name}\".", name=there) if there
                        else tr("Already on your circle."))
                details = head + ("\n" + about if about else "")
            else:
                where = webhook.host_of(url) if url else ""
                details = " · ".join(x for x in (about, where, tr("Answer: {how}", how=_answer_label(item["output"])))
                                     if x)
                if not url:
                    details = tr("{server}: address missing above", server=wi.LABELS.get(item["kind"], "?")) \
                        + "\n" + details
                elif item["note"]:
                    details += "\n" + item["note"]
            row = QTreeWidgetItem([name, details])
            row.setData(0, KEY, k)
            row.setData(0, SHOWN, name)
            row.setToolTip(0, details)
            row.setToolTip(1, details)
            if usable:
                row.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled
                             | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEditable)
                row.setCheckState(0, Qt.CheckState.Unchecked if k in self._off else Qt.CheckState.Checked)
            else:
                # no box to tick: the first line of details says why
                row.setFlags(Qt.ItemFlag.ItemIsEnabled)
                for col in (0, 1):
                    row.setForeground(col, QColor(theme.TEXT_MUTED))
            self.tree.addTopLevelItem(row)
        self.tree.blockSignals(False)
        self._refresh_status()

    def _item_changed(self, row, column):
        k = row.data(0, KEY)
        if column == 0:
            name = row.text(0).strip()
            if name and name != row.data(0, SHOWN):
                self._edited[k] = name[:wi.MAX_NAME]
                self.tree.blockSignals(True)
                row.setData(0, SHOWN, name)
                self.tree.blockSignals(False)
            if row.checkState(0) == Qt.CheckState.Checked:
                self._off.discard(k)
            else:
                self._off.add(k)
        self._refresh_status()

    def _ticked(self) -> list:
        servers = self.servers()
        out = []
        for n, item in enumerate(self.items, 1):
            row = self.tree.topLevelItem(n - 1)
            if row is None or row.checkState(0) != Qt.CheckState.Checked:
                continue
            out.append({"name": row.text(0).strip() or tr("Webhook {n}", n=n), "url": wi.address(item, servers),
                        "output": self.output_box.currentData() or item["output"], "kind": item["kind"]})
        return out

    def _on_circle(self) -> list:
        """The names of the entries the webhooks found already go to."""
        servers, names = self.servers(), []
        for item in self.items:
            there = self.existing.get(wi.address(item, servers), "")
            if there and there not in names:
                names.append(there)
        return names

    def _refresh_status(self):
        n = len(self._ticked())
        self.add_btn.setEnabled(n > 0)
        on_circle = self._on_circle()
        parts = []
        if on_circle:
            parts.append(tr("Already on your circle: {names}.", names=", ".join(on_circle)))
        if not self.items:
            parts.append(tr("Nothing found yet."))
        elif not n:
            parts.append(tr("Nothing new to add.") if on_circle else tr("Nothing ticked yet."))
        elif self.place:
            parts.append(tr("{n} ticked. They go onto the empty places of \"{tile}\" ({free} free); "
                            "the rest wait below the circle.", n=n, tile=self.place, free=self.free))
        else:
            parts.append(tr("{n} ticked. They go into a new tile, up to eight; the rest wait below the circle.",
                            n=n))
        if self._naming:
            parts.append(tr("Your text model is naming them …"))
        elif self._no_model and any(not self._name(i) for i in self.items):
            parts.append(tr("Without a text model (Settings > Written text) the names are yours to give."))
        self.status.setText(" ".join(parts))

    def _accept(self):
        chosen = self._ticked()
        if not chosen:
            return
        self.chosen = chosen
        self.accept()
