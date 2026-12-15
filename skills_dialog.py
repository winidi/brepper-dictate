"""The "Skills" window of Settings > Circle: the skills of the user's agents
(skills.sources, read in a thread), one agent at a time, with a search.
What is ticked comes back in .chosen as (target, agent label, [skills]).
"""
import threading

from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit,
                             QListWidget, QListWidgetItem, QVBoxLayout)

import core
import skills
from i18n import tr

SHORT = 150                      # characters of a description shown in the list


class _Signals(QObject):
    found = pyqtSignal(object)


class SkillsDialog(QDialog):

    def __init__(self, cfg, free: int, place: str, parent=None):
        """free: empty places where they would go; place: its name (a tile's, or "")."""
        super().__init__(parent)
        self.free, self.place = free, place
        self.sources = []
        self.chosen = None
        self._ticked = {}                # (target, name) -> skill, across agents and searches
        self._sig = _Signals()
        self._sig.found.connect(self._fill)
        self.setWindowTitle(tr("Skills of your agents"))
        self.setMinimumSize(620, 560)

        v = QVBoxLayout(self)
        v.setContentsMargins(20, 18, 20, 14)
        intro = QLabel(tr("Tick skills to put them on the circle. Each becomes an entry: what you say goes to "
                          "the agent, which uses that skill."))
        intro.setWordWrap(True)
        v.addWidget(intro)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("Agent:")))
        self.agent_box = QComboBox()
        self.agent_box.currentIndexChanged.connect(lambda _: self._show())
        row.addWidget(self.agent_box, 1)
        v.addLayout(row)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.hide()
        v.addWidget(self.note)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Search skills …"))
        self.search.textChanged.connect(lambda _: self._show())
        v.addWidget(self.search)
        self.list = QListWidget()
        self.list.setWordWrap(True)
        self.list.setAlternatingRowColors(True)
        self.list.itemChanged.connect(self._ticked_changed)
        v.addWidget(self.list, 1)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("Answer:")))
        self.output_box = QComboBox()
        self.output_box.addItem(tr("Answer window (Insert, follow-ups)"), "window")
        self.output_box.addItem(tr("Typed straight in where the cursor is"), "type")
        self.output_box.addItem(tr("No answer: done in the background, a short message"), "quiet")
        self.output_box.setToolTip(tr("For every skill ticked here. Each entry can be changed later."))
        row.addWidget(self.output_box, 1)
        v.addLayout(row)
        self.status = QLabel(tr("Looking for skills …"))
        self.status.setWordWrap(True)
        v.addWidget(self.status)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.add_btn = self.buttons.addButton(tr("Add"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.add_btn.setEnabled(False)
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        v.addWidget(self.buttons)

    def start(self, cfg):
        """Read the agents' skills in a thread; the list fills when they are in."""
        def run():
            try:
                found = skills.sources(cfg)
            except Exception:
                core.log.exception("could not read the agents' skills")
                found = []
            try:
                self._sig.found.emit(found)
            except RuntimeError:
                pass                     # the window is gone
        threading.Thread(target=run, daemon=True).start()

    def _fill(self, sources):
        self.sources = sources
        self.agent_box.blockSignals(True)
        self.agent_box.clear()
        for s in sources:
            self.agent_box.addItem(f"{s['label']} ({len(s['skills'])})")
        self.agent_box.blockSignals(False)
        if not sources:
            self.status.setText(tr("No agent with skills was found on this computer (Claude Code, Hermes, Pi)."))
            return
        first = next((i for i, s in enumerate(sources) if s["skills"] and not s["note"]), 0)
        self.agent_box.setCurrentIndex(first)
        self._show()

    def _source(self):
        i = self.agent_box.currentIndex()
        return self.sources[i] if 0 <= i < len(self.sources) else None

    def _show(self):
        """The skills of the agent chosen that match the search."""
        src = self._source()
        self.list.blockSignals(True)
        self.list.clear()
        if src is None:
            self.list.blockSignals(False)
            return
        self.note.setText(src["note"])
        self.note.setVisible(bool(src["note"]))
        words = self.search.text().lower().split()
        for s in src["skills"]:
            hay = f"{s['name']} {s['description']} {s['category']}".lower()
            if not all(w in hay for w in words):
                continue
            desc = s["description"] if len(s["description"]) <= SHORT else s["description"][:SHORT].rstrip() + " …"
            head = f"{s['name']}   · {s['category']}" if s["category"] else s["name"]
            item = QListWidgetItem(f"{head}\n{desc}" if desc else head)
            item.setToolTip(s["description"])
            item.setData(Qt.ItemDataRole.UserRole, s)
            usable = not src["note"]
            item.setFlags((Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled) if usable
                          else Qt.ItemFlag.NoItemFlags)
            on = (src["target"], s["name"]) in self._ticked
            item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
            self.list.addItem(item)
        self.list.blockSignals(False)
        if not src["skills"] and not src["note"]:
            self.status.setText(tr("{agent} has no skills yet.", agent=src["label"]))
        else:
            self._refresh_status()

    def _ticked_changed(self, item):
        src = self._source()
        s = item.data(Qt.ItemDataRole.UserRole)
        if src is None or s is None:
            return
        key = (src["target"], s["name"])
        if item.checkState() == Qt.CheckState.Checked:
            # One agent at a time: ticking here clears what was ticked for another.
            self._ticked = {k: v for k, v in self._ticked.items() if k[0] == src["target"]}
            self._ticked[key] = s
        else:
            self._ticked.pop(key, None)
        self._refresh_status()

    def _refresh_status(self):
        n = len(self._ticked)
        self.add_btn.setEnabled(n > 0)
        if not n:
            self.status.setText(tr("Nothing ticked yet."))
        elif self.place:
            self.status.setText(tr("{n} ticked. They go onto the empty places of \"{tile}\" ({free} free); "
                                   "the rest wait below the circle.", n=n, tile=self.place, free=self.free))
        else:
            self.status.setText(tr("{n} ticked. They go into a new tile named after the agent, up to eight; "
                                   "the rest wait below the circle.", n=n))

    def _accept(self):
        if not self._ticked:
            return
        target = next(iter(self._ticked))[0]
        label = next((s["label"] for s in self.sources if s["target"] == target), target)
        self.chosen = (target, label, sorted(self._ticked.values(), key=lambda s: s["name"].lower()),
                       self.output_box.currentData() or "window")
        self.accept()
