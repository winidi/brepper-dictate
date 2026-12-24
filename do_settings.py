"""What the settings of "Do it" need beside the page itself (assist_ui.AssistPage):
the keys to hold, the one question before it is switched on for the first
time (ask_consent), and on Linux the fields for Dexter (DexterFields), a
second hand somebody may have installed on their own (docs/do-it.md).
WaysDialog shows the ways that worked (pc_ways.py) and forgets them."""
import glob
import subprocess
import time
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QCheckBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                             QMessageBox, QPushButton, QVBoxLayout, QWidget)

import core
import doer
import pc_ways
import theme
from i18n import tr

KEYS = [("", "None"), ("shift", "Shift"), ("ctrl_r", "Right Ctrl"), ("alt_r", "Right Alt / AltGr"),
        ("pause", "Pause"), ("scroll_lock", "Scroll Lock"), ("insert", "Insert"), ("f9", "F9"), ("f10", "F10"),
        ("mouse_side", "Mouse side button")]
GUIDE = "https://github.com/winidi/brepper-dictate/blob/main/docs/do-it.md"
DEXTER_URL = "ws://127.0.0.1:8765/ws"


def own_risk() -> str:
    """The sentence beside what is still a beta: Recall and "Do it"."""
    return tr("This part is a beta: you use it at your own risk and without warranty. Check what matters.")


def ask_consent(parent) -> bool:
    """Once, when "Do it" is switched on for the first time: what it does, and how it stops."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle(tr("Do it"))
    box.setText(tr("Switch on Do it?"))
    box.setInformativeText(tr(
        "Brepper then opens programs and pages, clicks and types for you, in the window you are in. It asks before "
        "it sends, deletes or the like. It never buys, pays or types a password.\n\nPress Esc, "
        "and it stops. Have an eye on it: a model can be wrong.") + "\n\n" + own_risk())
    box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
    box.button(QMessageBox.StandardButton.Yes).setText(tr("Turn on"))
    box.button(QMessageBox.StandardButton.No).setText(tr("Not now"))
    return theme.run_modal(box) == QMessageBox.StandardButton.Yes


class WaysDialog(QDialog):
    """The ways that worked, as they are kept: what was clicked, where, how often."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Ways that worked"))
        self.resize(600, 440)
        box = QVBoxLayout(self)
        note = QLabel(tr("The next time you ask for something like it, Brepper tries this way first. What you typed is never kept."))
        note.setWordWrap(True)
        note.setStyleSheet(theme.caption_css())
        self.list = QListWidget()
        self.list.setWordWrap(True)
        self.list.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.empty = QLabel(tr("Nothing remembered yet."))
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.one_btn, self.all_btn, close = QPushButton(tr("Forget this one")), QPushButton(tr("Forget all of them")), QPushButton(tr("Close"))
        self.one_btn.clicked.connect(lambda: self._forget(self.list.currentItem().data(Qt.ItemDataRole.UserRole)))
        self.all_btn.clicked.connect(lambda: self._forget(None))
        close.clicked.connect(self.accept)
        row = QHBoxLayout()
        for w in (self.one_btn, self.all_btn):
            row.addWidget(w)
        row.addStretch(1)
        row.addWidget(close)
        for w in (note, self.list, self.empty):
            box.addWidget(w, 0 if w is note else 1)
        box.addLayout(row)
        self.list.itemSelectionChanged.connect(lambda: self.one_btn.setEnabled(bool(self.list.selectedItems())))
        self.fill()

    def fill(self):
        self.list.clear()
        for w in pc_ways.listed():
            way = " › ".join(n or tr("what you named") for n in w["names"])
            often = tr("worked once") if w["times"] == 1 else tr("worked {n} times", n=w["times"])
            item = QListWidgetItem(f"{way}\n{w['place']} · {often} · {time.strftime('%d.%m.%Y', time.localtime(w['last']))}")
            item.setData(Qt.ItemDataRole.UserRole, w["id"])
            self.list.addItem(item)
        some = self.list.count() > 0
        self.list.setVisible(some)
        self.empty.setVisible(not some)
        self.all_btn.setEnabled(some)
        self.one_btn.setEnabled(False)

    def _forget(self, which):
        pc_ways.clear(which)
        self.fill()


def find_dexter() -> str:
    """The Python of a Dexter install in the usual places, or ""."""
    home = Path.home()
    patterns = [str(home / "dexter/server/.venv/bin/python"), str(core.DATA_DIR / "dexter/server/.venv/bin/python"),
                str(home / "*/dexter/server/.venv/bin/python"), str(home / "*/*/dexter/server/.venv/bin/python")]
    for pattern in patterns:
        for python in sorted(glob.glob(pattern)):
            if Path(python).is_file() and (Path(python).parent / "dexter-server").is_file():
                return python
    return ""


def check_dexter(cfg) -> str:
    """What of Dexter works and what does not, in a few lines."""
    python = (cfg.get("do_dexter_python") or "").strip()
    if not python:
        return tr("Without Dexter: the model finds the place to click by itself.")
    if not Path(python).is_file():
        return tr("Dexter's Python was not found: check its path in the settings.")
    try:
        ok = subprocess.run([python, "-c", "import vla_client, mss, Xlib, PIL"], capture_output=True, timeout=60).returncode == 0
    except (OSError, subprocess.SubprocessError):
        ok = False
    lines = [tr("Dexter's Python has what the bridge needs.") if ok
             else tr("Dexter's Python lacks vla_client, mss, python-xlib or Pillow.")]
    url = (cfg.get("do_dexter_url") or DEXTER_URL).strip()
    if doer.port_open(url):
        lines.append(tr("Dexter's server answers at {url}.", url=url))
    elif cfg.get("do_dexter_autostart", True) and doer.server_command(cfg):
        lines.append(tr("Dexter's server is not running; Brepper starts it at the first task."))
    else:
        lines.append(tr("Dexter's server does not answer at {url}.", url=url))
    return "\n".join(lines)


class DexterFields:
    """The rows for Dexter in the folded part of the settings (Linux)."""

    def __init__(self, cfg, form, note):
        form.addRow(note(tr("Dexter (optional): a second model that moves the mouse by itself. Leave it empty unless you "
                            "installed it as the guide says: {url}", url=GUIDE)))
        self.python = QLineEdit((cfg.get("do_dexter_python") or "").strip())
        self.python.setPlaceholderText(".../dexter/server/.venv/bin/python")
        self.find_btn, self.pick_btn = QPushButton(tr("Find")), QPushButton(tr("Choose..."))
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.python, 1)
        row.addWidget(self.find_btn)
        row.addWidget(self.pick_btn)
        form.addRow(tr("Dexter's Python"), holder)
        self.url = QLineEdit((cfg.get("do_dexter_url") or DEXTER_URL).strip())
        form.addRow(tr("Dexter's server"), self.url)
        self.device = QLineEdit((cfg.get("do_dexter_device") or "cuda:0").strip())
        form.addRow(tr("Graphics card"), self.device)
        self.autostart = QCheckBox(tr("Start it when a task comes, stop it after 10 minutes"))
        self.autostart.setChecked(bool(cfg.get("do_dexter_autostart", True)))
        form.addRow("", self.autostart)
        self.state = QLabel()
        self.state.setWordWrap(True)
        self.state.setStyleSheet(f"color: {theme.TEXT_MUTED};")
        check = QPushButton(tr("Check"))
        form.addRow("", check)
        form.addRow("", self.state)
        self.find_btn.clicked.connect(self._found)
        self.pick_btn.clicked.connect(lambda: self.python.setText(
            QFileDialog.getOpenFileName(holder, tr("Dexter's Python"), str(Path.home()))[0] or self.python.text()))
        check.clicked.connect(lambda: self.state.setText(check_dexter({**cfg, **self.values()})))

    def _found(self):
        python = find_dexter()
        if python:
            self.python.setText(python)
        else:
            self.state.setText(tr("No Dexter found. Install it as the guide says: {url}", url=GUIDE))

    def values(self) -> dict:
        return {"do_dexter_python": self.python.text().strip(), "do_dexter_url": self.url.text().strip() or DEXTER_URL,
                "do_dexter_autostart": self.autostart.isChecked(), "do_dexter_device": self.device.text().strip() or "cuda:0"}
