"""The set-up: what a person sees who has just installed Brepper, and the one
place to come back to later ("Setup" in the tray menu and in the settings).

    hello     what Brepper does, and one button. A code from another Brepper
              PC and the full settings are two quiet links.
    try       a sentence to say, as soon as the speech recognition is loaded;
              what is wrong with the microphone is said here
    do        "Do it": on or not, its key, and a first command
    brain     the language model: the one way that fits this computer
              (this_pc.py), its graphics card or a service on the internet
    browser   the extension, three steps, noticed by itself when it is there
    all       every part with its state and one button. Later the set-up
              begins here.

Every page can be passed over. The person is asked nothing they cannot judge:
which speech recognition, which model and where it runs is Brepper's choice.

The window saves nothing itself: on_link(code) connects through "Use a
workstation" (link_dialog.py) and says whether it worked, on_save(values) puts
settings into the config and restarts what needs it. The two downloads belong
to the main window (loads.py) and go on when this window is closed. What is
said while the window is in front comes to heard(), not to the clipboard.
"""
import re
import threading
import time
import webbrowser

from PyQt6.QtCore import QEvent, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QProgressBar,
                             QPushButton, QRadioButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

import assist_ui
import cloud_guard
import cloud_models
import cloud_ui
import core
import do_settings
import face
import loads
import pie
import polish
import theme
import this_pc
from i18n import tr

CODE = re.compile(r"dictate://(?:setup|join)\?\S+", re.IGNORECASE)
LOCAL = "parakeet_local"
PAGES = ("hello", "try", "do", "brain", "browser", "all")
# How the window was left, for the main window: the settings are wanted ("" otherwise).
USE_ADVANCED, USE_MODEL_SETTINGS = "advanced", "model"
LOWEST = 210                # a page is at least so high, so the window does not jump about
WATCH_MS = 1500             # so often the microphone and the extension are looked at while their page shows
FIRST_DAYS = {"hold": 5, "browser": 2}      # how often a newcomer is told: hold it longer; the browser needs the extension


def find_code(text) -> str:
    """The first Dictate code in text (a bare code or a whole message), or ""."""
    m = CODE.search(str(text or ""))
    return m.group(0).rstrip(".,;)>\"'") if m else ""


def key_name(key: str) -> str:
    """A key as it is printed on the keyboard, with its side: "ctrl_r" -> "Right Ctrl"."""
    name = assist_ui.key_label(key)
    return tr("Right {key}", key=name) if key.endswith("_r") else tr("Left {key}", key=name) if key.endswith("_l") else name


def talk_key(cfg) -> str:
    """The key to dictate with. Where the right Ctrl belongs to "Do it", the left one is meant."""
    key = cfg.get("key") or core.DEFAULT_CONFIG["key"]
    if cfg.get("pc_enabled") and cfg.get("do_key") in (key + "_r", key + "_l"):
        return key_name(key + ("_l" if cfg["do_key"].endswith("_r") else "_r"))
    return key_name(key)


def do_values(cfg) -> dict:
    """What switching "Do it" on means: a key of its own, and its place on the circle."""
    out = {"pc_enabled": True, "do_agreed": True}
    if not cfg.get("do_key") and not core.IS_MACOS and cfg.get("key") != "ctrl_r":
        out["do_key"] = "ctrl_r"
    if not pie.has_entry(cfg, pie.PC_ID):
        slots = pie.slot_ids(cfg)
        right = len(slots) // 4
        if "" in slots:
            slots[slots.index("")] = pie.PC_ID
            out["pie_slots"] = slots
        elif not cfg.get("pie_slots"):                  # nobody arranged it: the first writing mode gives up its place
            mode = next((i for i, x in enumerate(slots) if x.startswith("mode:")), right)
            slots[mode], slots[right] = slots[right], pie.PC_ID
            out["pie_slots"] = slots
    return out


def how_to_dictate(cfg) -> str:
    key = talk_key(cfg)
    return tr("Tap {key}, speak, tap again.", key=key) if cfg.get("mode") == "toggle" else tr("Hold {key} and speak.", key=key)


def how_to_do(cfg) -> str:
    return (tr("Hold {key} and say what should happen.", key=key_name(cfg["do_key"])) if cfg.get("do_key") else
            tr("Hold {key}, move to “Do it” on the circle and say what should happen.", key=talk_key(cfg)))


def brain(cfg) -> str:
    """Which language model "Do it" and Recall would ask: "cloud", "own" (Brepper's, on this computer), "server", or "" for none."""
    import local_model
    if cloud_models.where(cfg) == "cloud":
        p = cloud_models.PROVIDERS.get(cfg.get("cloud_provider") or "")
        keys = cfg.get("cloud_keys") if isinstance(cfg.get("cloud_keys"), dict) else {}
        return "cloud" if p and cloud_models.agreed(cfg, p) and (p.key == "own" or keys.get(p.key)) else ""
    if local_model.choices(cfg):
        return "server"
    return "own" if cfg.get("polish_enabled") and cfg.get("polish_backend", "builtin") != "external" and polish.installed(cfg) else ""


def brain_values(model, device) -> dict:
    return {"assist_where": "here", "polish_enabled": True, "polish_backend": "builtin", "polish_model": model, "polish_device": device}


class Link(QPushButton):
    """A way for the few who need it, quieter than a button."""

    def __init__(self, text, then):
        super().__init__(text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAutoDefault(False)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.setStyleSheet(f"QPushButton {{ background: transparent; border: 1px solid transparent; border-radius: 6px; padding: 3px 4px;"
                           f" color: {theme.TEXT_MUTED}; text-decoration: underline; font-size: {theme.TYPE['body']}px; }}"
                           f" QPushButton:hover {{ color: {theme.TEXT}; }} QPushButton:focus {{ border-color: {theme.TEXT_MUTED}; }}")
        self.clicked.connect(lambda _=False: then())


class KeyCap(QLabel):
    """A key of the keyboard, drawn; lit while it is held."""

    def __init__(self):
        super().__init__()
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.light(False)

    def light(self, on):
        self.setStyleSheet(f"{theme.heading_css(theme.TYPE['title'], 600)} color: {theme.INK if on else theme.TEXT}; background: "
                           f"{theme.SIGNAL if on else theme.SURFACE_HIGH}; border: 1px solid {theme.LINE_CONTROL}; border-bottom-width: "
                           f"{1 if on else 4}px; border-radius: 9px; padding: 9px 18px;")


class WelcomeDialog(QDialog):
    """self.choice says how it was left: "", USE_ADVANCED or USE_MODEL_SETTINGS (the caller opens the settings there)."""
    _tested = pyqtSignal(int, bool, str)

    def __init__(self, cfg, on_link, on_save, parent=None, speech=None, brain_load=None, connected=None, start="hello"):
        super().__init__(parent)
        self.cfg, self.on_link, self.on_save = cfg, on_link, on_save
        self.speech, self.brain_load = speech or loads.Load(lambda *a: None, self), brain_load or loads.Load(lambda *a: None, self)
        self.connected = connected or (lambda: False)
        self.choice, self.first = "", start in ("hello", "try")
        self._mic, self._serial, self._testing, self._said, self._did = this_pc.OK, 0, False, False, False
        self.setWindowTitle(tr("Welcome to Brepper") if self.first else tr("Setup"))
        self.setMinimumWidth(620)

        sp = theme.SPACE
        v = QVBoxLayout(self)
        v.setContentsMargins(sp["xl"], sp["l"] + 4, sp["xl"], sp["l"])
        v.setSpacing(sp["l"])
        self.face = face.Face(64)
        self.title = QLabel()
        self.title.setWordWrap(True)
        self.title.setStyleSheet(theme.heading_css(theme.TYPE["display"] - 2))
        head = QHBoxLayout()
        head.setSpacing(sp["l"])
        head.addWidget(self.face)
        head.addWidget(self.title, 1)
        v.addLayout(head)
        self.pages, self._page = {}, start
        inner = QWidget()
        column = QVBoxLayout(inner)
        column.setContentsMargins(0, 0, 0, 0)
        for name in PAGES:
            self.pages[name] = getattr(self, f"_page_{name}")()
            self.pages[name].hide()
            column.addWidget(self.pages[name])
        self.inner, self.scroll = inner, QScrollArea()          # it scrolls only where the screen is too low for a page
        self.scroll.setWidget(inner)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        inner.installEventFilter(self)
        v.addWidget(self.scroll, 1)

        self.later_btn, self.next_btn = QPushButton(), QPushButton()
        self.later_btn.setAutoDefault(False)
        self.next_btn.setDefault(True)
        self.later_btn.clicked.connect(self._pass)
        self.next_btn.clicked.connect(self._next)
        row = QHBoxLayout()
        row.addWidget(self.later_btn)
        row.addStretch(1)
        row.addWidget(self.next_btn)
        v.addLayout(row)

        self._watch = QTimer(self)
        self._watch.setInterval(WATCH_MS)
        self._watch.timeout.connect(self._look)
        self._watch.start()
        self.speech.changed.connect(self._refresh)
        self.brain_load.changed.connect(self._refresh)
        self._tested.connect(self._on_tested)
        self.go(start)
        self.next_btn.setFocus()

    # --- pieces -----------------------------------------------------------------------------------------------------------

    @staticmethod
    def _dress(label, size="lead", colour=""):
        label.setStyleSheet(f"font-size: {theme.TYPE[size]}px; color: {colour or theme.TEXT};")

    def _text(self, text="", size="lead", colour="") -> QLabel:
        label = QLabel(text)
        label.setWordWrap(True)
        self._dress(label, size, colour)
        return label

    def _quiet(self, text="") -> QLabel:
        return self._text(text, "body", theme.TEXT_MUTED)

    @staticmethod
    def _column(*parts) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(theme.SPACE["m"])
        for p in parts:
            v.addLayout(p) if isinstance(p, (QHBoxLayout, QVBoxLayout, QGridLayout)) else v.addWidget(p)
        v.addStretch(1)
        return page

    @staticmethod
    def _row(*parts, spread=None) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(theme.SPACE["m"])
        for p in parts:
            row.addWidget(p, 1 if p is spread else 0)
        if spread is None:
            row.addStretch(1)
        return row

    @staticmethod
    def _button(text, then) -> QPushButton:
        b = QPushButton(text)
        b.setAutoDefault(False)
        b.clicked.connect(lambda _=False: then())
        return b

    @staticmethod
    def _bar() -> QProgressBar:
        bar = QProgressBar()
        bar.setTextVisible(False)
        bar.setStyleSheet(f"QProgressBar::chunk {{ background: {theme.SIGNAL}; border-radius: 3px; }}")
        return bar

    @staticmethod
    def _box(*parts) -> QFrame:
        frame = QFrame()
        frame.setObjectName("setupBox")
        frame.setStyleSheet(theme.card_css("QFrame#setupBox"))
        v = QVBoxLayout(frame)
        v.setContentsMargins(*[theme.SPACE["l"]] * 4)
        v.setSpacing(theme.SPACE["m"])
        for p in parts:
            v.addLayout(p) if isinstance(p, QHBoxLayout) else v.addWidget(p)
        return frame

    # --- the pages ----------------------------------------------------------------------------------------------------------

    def _page_hello(self) -> QWidget:
        import local_stt
        self.hello_text = self._text(tr("You hold a key and speak. Brepper writes it where your cursor is: in the mail, in the document, in the chat."))
        self.hello_load = self._text(tr("For that it fetches a speech recognition from the internet, once ({mb} MB). From then on it works on this "
                                        "computer, and your voice does not leave it.", mb=local_stt.download_mb(this_pc.speech_model())))
        tongue = this_pc.system_tongue()
        self.hello_tongue = self._text(tr("It understands 25 European languages. The language of this computer is not one of them."), colour=theme.WARN)
        self.hello_tongue.setVisible(bool(tongue) and tongue not in this_pc.UNDERSTOOD)
        self.code_link = Link(tr("I have a code from another Brepper computer"), lambda: self._show_code(True))
        self.own_link = Link(tr("I'd rather set everything up myself"), lambda: self._leave(USE_ADVANCED))
        self.code_edit = QLineEdit()
        self.code_edit.setPlaceholderText(tr("The code begins with dictate://"))
        paste = self._button(tr("Paste"), lambda: self.code_edit.setText(find_code(QGuiApplication.clipboard().text())
                                                                         or QGuiApplication.clipboard().text().strip()))
        self.code_note = self._quiet(tr("That PC then does the speech recognition, the written text and the bot "
                                        "for this one."))
        self.code_box = self._box(self._row(self.code_edit, paste, spread=self.code_edit), self.code_note)
        self.code_box.hide()
        found = find_code(QGuiApplication.clipboard().text()) if self.first else ""
        if found:
            self.code_edit.setText(found)
            self.code_edit.setCursorPosition(0)       # "dictate://…" shows, not the token at its end
            self.code_note.setText(tr("Found on the clipboard.") + " " + self.code_note.text())
            self._show_code(True)
        self.hello_risk = self._quiet(tr("Brepper is free. You use it at your own risk and without warranty. “Do it” and Recall are still a beta: they can be wrong, "
                                         "and they are off until you switch them on."))
        return self._column(self.hello_text, self.hello_load, self.hello_tongue, self.code_box, self._row(self.code_link), self._row(self.own_link), self.hello_risk)

    def _show_code(self, on):
        self.code_box.setVisible(on)
        self.code_link.setVisible(not on)
        self.hello_load.setVisible(not on)
        self._refresh()

    def _page_try(self) -> QWidget:
        self.mic_text = self._text(colour=theme.WARN)
        self.mic_btn = self._button(tr("Open the Windows settings"), lambda: this_pc.open_microphone_settings(self._mic))
        self.mic_btn.setVisible(core.IS_WINDOWS)
        self.mic_box = self._box(self.mic_text, self._row(self.mic_btn))
        self.cap, self.try_hint = KeyCap(), self._text()
        self.example = self._text(tr("“Hello, today I am writing with my voice.”"), "title")
        self.words = self._text()
        self.words.setMinimumHeight(52)
        self.words.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.load_text, self.load_bar = self._quiet(), self._bar()
        self.retry_btn = self._button(tr("Try again"), self._load_speech)
        self.key_link = Link(tr("Another key"), lambda: (self.key_row.show(), self.key_link.hide()))
        self.key_box = QComboBox()                   # the same keys as in Settings
        for k in core.KEY_MAP:
            if core.IS_LINUX or k not in core.EVDEV_ONLY_KEYS:
                self.key_box.addItem(key_name(k), k)
        self.key_box.setCurrentIndex(max(self.key_box.findData(self.cfg.get("key") or core.DEFAULT_CONFIG["key"]), 0))
        self.mode = QButtonGroup(self)
        self.r_hold, self.r_tap = QRadioButton(tr("hold it and speak")), QRadioButton(tr("tap, speak, tap"))
        self.mode.addButton(self.r_hold)
        self.mode.addButton(self.r_tap)
        (self.r_tap if self.cfg.get("mode") == "toggle" else self.r_hold).setChecked(True)
        self.key_box.activated.connect(lambda _: self._keep_key())
        self.mode.buttonClicked.connect(lambda _: self._keep_key())
        self.key_row = QWidget()
        self.key_row.setLayout(self._row(self.key_box, self.r_hold, self.r_tap))
        self.key_row.hide()
        self.retry_row = QWidget()
        self.retry_row.setLayout(self._row(self.retry_btn))
        self.words_box = self._box(self.words)
        return self._column(self.mic_box, self._row(self.cap, self.try_hint, spread=self.try_hint), self.example, self.words_box,
                            self.load_text, self.load_bar, self.retry_row, self._row(self.key_link), self.key_row)

    def _keep_key(self):
        self._keep({"mode": "toggle" if self.r_tap.isChecked() else "ptt", "key": self.key_box.currentData()})
        self._refresh()

    def _load_speech(self):
        """The recognition the settings name, or, on a new computer, the one that fits it."""
        import local_stt
        if self.cfg.get("provider") != LOCAL or not local_stt.model_installed(self.cfg.get("model") or ""):
            self.speech.start()

    def _page_do(self) -> QWidget:
        self.do_off = self._column(
            self._text(tr("You say what should happen, and Brepper clicks and types for you:")),
            self._text(tr("“Open the calculator.”\n“Search YouTube for how to change a bicycle tube.”"), "title"),
            self._quiet(tr("It asks you before it sends or deletes something. It never buys or pays, and never types a password. Esc stops it. "
                           "Keep an eye on it: it can be wrong.") + " " + do_settings.own_risk()))
        self.do_cap, self.do_hint = KeyCap(), self._text()
        self.do_status = self._quiet()
        self.do_link = Link(tr("My keyboard has no such key"), lambda: (self.do_box.show(), self.do_link.hide()))
        self.do_box = QComboBox()
        for value, name in do_settings.KEYS:
            self.do_box.addItem(tr(name) if value else tr("No key: only the circle"), value)
        self.do_box.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.do_box.hide()
        self.do_box.activated.connect(lambda _: (self._keep({"do_key": self.do_box.currentData()}), self._refresh()))
        self.do_stop = Link(tr("Turn “Do it” off again"), lambda: (self._keep({"pc_enabled": False}), self.go("all")))
        self.do_on = self._column(self._row(self.do_cap, self.do_hint, spread=self.do_hint), self._text(tr("“Open the calculator.”"), "title"),
                                  self.do_status, self._row(self.do_link), self.do_box, self._row(self.do_stop))
        return self._column(self.do_off, self.do_on)

    def _page_brain(self) -> QWidget:
        self.model, self.device = this_pc.text_model()
        self.way = "own" if self.model else "cloud"
        self.brain_text = self._text(tr("Brepper can already do short commands. To understand what you say in your own words, it needs a language model."))
        size = polish.MODELS[self.model]["size_mb"] / 1000 if self.model else 0
        self.own_text = self._text(tr("Your graphics card is strong enough for one. It costs nothing, and nothing leaves this computer. "
                                      "The download is {gb} GB, once.", gb=cloud_models._number(size, 1)))
        self.own_note = self._quiet()
        self.own_status, self.own_bar = self._quiet(), self._bar()
        self.cloud_link = Link(tr("I'd rather take a service on the internet"), lambda: self._take_way("cloud"))
        self.own_part = self._column(self.own_text, self.own_note, self.own_status, self.own_bar, self._row(self.cloud_link))

        self.cloud_text = self._text((tr("This computer is too weak for a good one.") + " " if not self.model else "") + tr(
            "A service on the internet can do the thinking. You need an account there and a key: a kind of password for Brepper."))
        self.provider_box = QComboBox()
        for key in cloud_models.ORDER:
            if key != "own":
                self.provider_box.addItem(cloud_models.PROVIDERS[key].name, key)
        self.provider_box.setCurrentIndex(max(self.provider_box.findData(self.cfg.get("cloud_provider") or ""), 0))
        self.provider_box.currentIndexChanged.connect(lambda _: self._provider_changed())
        self.price = self._quiet()
        self.page_btn = self._button(tr("Get a key"), lambda: webbrowser.open(self.provider().keys_at))
        self.page_note = self._quiet(tr("Opens the page of the service: sign in, make a key, copy it."))
        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.textChanged.connect(lambda _: self._cloud_changed())
        self.paste_btn = self._button(tr("Paste"), lambda: self.key_edit.setText(QGuiApplication.clipboard().text().strip()))
        self.leaves = self._quiet()
        self.yes_box = QCheckBox()
        self.yes_box.toggled.connect(lambda _: self._cloud_changed())
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(theme.SPACE["m"])
        grid.setVerticalSpacing(theme.SPACE["s"])
        for i, (left, right) in enumerate(((self.provider_box, self.price), (self.page_btn, self.page_note), (self.paste_btn, self.key_edit))):
            grid.addWidget(left, i, 0)
            grid.addWidget(right, i, 1)
        grid.setColumnStretch(1, 1)
        fields = QWidget()
        fields.setLayout(grid)
        self.cloud_fields = self._column(fields, self.leaves, self.yes_box)
        self.cloud_status = self._quiet()
        self.own_link2 = Link(tr("Back to the graphics card"), lambda: self._take_way("own"))
        self.other_btn = Link(tr("Take another service"), lambda: self._change_cloud())
        self.cloud_part = self._column(self.cloud_text, self.cloud_fields, self.cloud_status, self._row(self.own_link2, self.other_btn))
        self.server_part = self._text(tr("Brepper asks the model you named in the settings."))
        self.have_link = Link(tr("I already run a model (Ollama, LM Studio …)"), lambda: self._leave(USE_MODEL_SETTINGS))
        page = self._column(self.brain_text, self.server_part, self.own_part, self.cloud_part, self._row(self.have_link))
        self._changing = False
        self._provider_changed()
        return page

    def _page_browser(self) -> QWidget:
        self.browser_text = self._text(tr("With a small extension Brepper sees web pages properly and works in them. It is needed once per browser: "
                                          "Chrome, Edge, Brave and the like. Firefox does not work."))
        self.copy_page_btn = self._button(tr("Copy the address"), lambda: self._copy(self.copy_page_btn, assist_ui.EXTENSIONS_PAGE))
        self.copy_dir_btn = self._button(tr("Copy the folder"), lambda: self._copy(self.copy_dir_btn, assist_ui.extension_folder(None)))
        steps = QGridLayout()
        steps.setContentsMargins(0, 0, 0, 0)
        steps.setHorizontalSpacing(theme.SPACE["m"])
        steps.setVerticalSpacing(theme.SPACE["l"])
        for i, (text, btn) in enumerate((
                (tr("Copy this address, paste it into the address bar of your browser and press Enter: {page}", page=assist_ui.EXTENSIONS_PAGE), self.copy_page_btn),
                (tr("Switch on “Developer mode” there, and leave it on."), None),
                (tr("Press “Load unpacked”. In the window that opens, paste the folder at the bottom and confirm."), self.copy_dir_btn))):
            n = QLabel(str(i + 1))
            n.setStyleSheet(f"{theme.heading_css(theme.TYPE['title'])} color: {theme.SIGNAL};")
            steps.addWidget(n, i, 0, Qt.AlignmentFlag.AlignTop)
            steps.addWidget(self._text(text), i, 1)
            if btn is not None:
                steps.addWidget(btn, i, 2, Qt.AlignmentFlag.AlignTop)
        steps.setColumnStretch(1, 1)
        self.browser_steps = QWidget()
        self.browser_steps.setLayout(steps)
        self.browser_status = self._text()
        return self._column(self.browser_text, self.browser_steps, self.browser_status)

    @staticmethod
    def _copy(btn, text):
        QGuiApplication.clipboard().setText(text)
        btn.setIcon(theme.icon("done"))

    def _page_all(self) -> QWidget:
        self.parts = {}
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(theme.SPACE["m"])
        grid.setVerticalSpacing(theme.SPACE["l"])
        for i, (part, name) in enumerate((("speech", tr("Dictating")), ("do", tr("Do it") + " (Beta)"), ("brain", tr("Language model")), ("browser", tr("Web browser")))):
            title, state, dot = QLabel(name), self._quiet(), QLabel("●")
            title.setStyleSheet(theme.heading_css(theme.TYPE["lead"], 600))
            btn = self._button("", lambda p=part: self.go("try" if p == "speech" else p))
            words = QVBoxLayout()
            words.setSpacing(2)
            words.addWidget(title)
            words.addWidget(state)
            grid.addWidget(dot, i, 0, Qt.AlignmentFlag.AlignTop)
            grid.addLayout(words, i, 1)
            grid.addWidget(btn, i, 2, Qt.AlignmentFlag.AlignVCenter)
            self.parts[part] = dot, state, btn
        grid.setColumnStretch(1, 1)
        self.all_note = self._quiet(tr("You find this again under “Setup”: in the menu of the Brepper icon beside the clock, and in the settings."))
        return self._column(grid, self.all_note)

    # --- where it is ---------------------------------------------------------------------------------------------------------

    def page(self) -> str:
        return self._page

    def go(self, name):
        self._said = self._did = self._changing = False
        if name == "brain":
            self.way = brain(self.cfg) or ("own" if self.model else "cloud")
        for page, widget in self.pages.items():
            widget.setVisible(page == name)
        self._page = name
        self.words.setText(tr("Your words appear here."))
        self._dress(self.words, "lead", theme.TEXT_FAINT)
        self.do_status.setText("")
        self.face.show_state("happy" if name in ("hello", "all") else "calm")
        self._look()

    def _leave(self, choice=""):
        self.choice = choice
        self.accept()

    def _next(self):
        page = self.page()
        if page == "hello":
            if self.code_box.isVisibleTo(self):
                self._connect()
                return
            self._keep({"provider": LOCAL, "model": this_pc.speech_model(), "circle_hint_shown": True, "first_days": dict(FIRST_DAYS)})
            self._load_speech()
            self.go("try")
        elif page == "try":
            self.go("do" if self.first else "all")
        elif page == "do" and not self.cfg.get("pc_enabled"):
            self._keep(do_values(self.cfg))
            self._refresh()
        elif page == "do":
            self.go("brain" if self.first and not brain(self.cfg) else "all")
        elif page == "brain" and not self._brain_done():
            self._fetch_or_test()
        elif page == "all":
            self._leave()
        else:
            self.go("all")

    def _pass(self):
        """"Later", "Skip", "Back": nothing is switched on."""
        self.reject() if self.page() == "hello" else self.go("all")

    def _connect(self):
        code = find_code(self.code_edit.text())
        if not code:
            self.code_note.setText(tr("That is not a code from \"Connect devices\". It starts with "
                                      "dictate://"))
            self._dress(self.code_note, "body", theme.ERROR)
        elif self.on_link(code):                # else the link window said why; the code stays to try again
            self._keep({"first_days": dict(FIRST_DAYS)})
            self.go("try")

    def _keep(self, values):
        self.on_save(values)
        self.cfg.update(values)                 # the same dict as the main window's, or a copy of it

    # --- what shows --------------------------------------------------------------------------------------------------------------

    def _look(self):
        """What can change without a click: the microphone gets plugged in, the extension connects."""
        if self.page() in ("try", "all"):
            self._mic = this_pc.microphone()
        self._refresh()

    def _refresh(self):
        if not hasattr(self, "next_btn"):
            return                              # still being built
        page = self.page()
        getattr(self, f"_show_{page}")()
        self.next_btn.setEnabled(page != "brain" or self._brain_done() or self.way == "own" or bool(self._key()) and self.yes_box.isChecked() and not self._testing)
        # While the speech recognition loads one can go on, but nothing asks for it.
        urge = page != "try" or self.can_hear()
        self.next_btn.setAutoDefault(urge)
        self.next_btn.setDefault(urge)
        self.later_btn.setText(tr("Later") if page == "hello" else tr("Skip") if self.first else tr("Back"))
        # Beside "Next" there is a second way only where "Next" would switch something on.
        self.later_btn.setVisible(page == "hello" or page == "do" and not self.cfg.get("pc_enabled") or page == "brain" and not self._brain_done())
        self._fit()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.LayoutRequest:           # what a page needs is known only now, after its parts came or went
            QTimer.singleShot(0, self._fit)
        return super().eventFilter(watched, event)

    def _fit(self):
        """As high as the page needs, and no higher than the screen."""
        width = max(self.width(), self.minimumWidth())
        m = self.layout().contentsMargins()
        inside = width - m.left() - m.right()
        self.inner.ensurePolished()
        needs = self.inner.layout().totalHeightForWidth(inside)
        self.layout().activate()
        around = self.height() - self.scroll.viewport().height()        # the head and the buttons, as they stand now
        screen = self.screen() or QGuiApplication.primaryScreen()
        height = min(max(needs, LOWEST) + around, screen.availableGeometry().height() - 60)
        if height != self.height():
            self.resize(width, height)
            low = self.y() + height + 40 - screen.availableGeometry().bottom()
            if low > 0 and self.isVisible():
                self.move(self.x(), max(screen.availableGeometry().top(), self.y() - low))

    def _progress(self, load, label, bar, loading, ready=""):
        bar.setVisible(load.busy())
        if load.busy():
            bar.setRange(0, 0 if load.share is None else 1000)
            bar.setValue(int((load.share or 0) * 1000))
        text = {loads.LOADING: f"{loading} {load.text}".strip(), loads.WAITING: load.text, loads.FAILED: load.text}.get(load.state, ready)
        label.setText(text)
        label.setVisible(bool(text))
        self._dress(label, "body", {loads.WAITING: theme.WARN, loads.FAILED: theme.ERROR}.get(load.state, theme.TEXT_MUTED))

    def can_hear(self) -> bool:
        return bool(core.provider_key(self.cfg))

    def _show_hello(self):
        self.title.setText(tr("Hello, I am Brepper."))
        self.next_btn.setText(tr("Connect") if self.code_box.isVisibleTo(self) else tr("Let's go"))

    def _show_try(self):
        ready, tap = self.can_hear(), self.cfg.get("mode") == "toggle"
        self.title.setText(tr("It works!") if self._said else tr("Try it out") if ready else tr("One moment, I am learning to listen"))
        self.cap.setText(talk_key(self.cfg))
        if not ready:
            hint = tr("As soon as I can listen, the exercise starts here by itself.") if self.speech.busy() else ""
        elif self._said:
            hint = (tr("That is how it goes everywhere: click where the text belongs, tap the key, speak, tap again.") if tap else
                    tr("That is how it goes everywhere: click where the text belongs, hold the key, speak."))
        else:
            hint = tr("Tap this key, say the sentence, tap it again.") if tap else tr("Hold this key down, say the sentence, let go.")
        self.try_hint.setText(hint)
        self.try_hint.setVisible(bool(hint))
        self.cap.setVisible(ready)
        self.key_link.setVisible(ready and self.key_row.isHidden())
        self.example.setVisible(ready and not self._said)
        self.words_box.setVisible(ready or self.words.text() != tr("Your words appear here."))      # (who presses the key now is answered there)
        trouble = this_pc.microphone_trouble(self._mic)
        self.mic_box.setVisible(bool(trouble))
        self.mic_text.setText(trouble)
        self._progress(self.speech, self.load_text, self.load_bar, tr("The speech recognition is loading."),
                       "" if ready else tr("The speech recognition is not there yet."))
        self.retry_row.setVisible(not ready and not self.speech.busy())
        self.next_btn.setText(tr("Next") if self.first else tr("Finish"))

    def _show_do(self):
        on = bool(self.cfg.get("pc_enabled"))
        self.do_off.setVisible(not on)
        self.do_on.setVisible(on)
        self.do_stop.setVisible(not self.first)
        self.title.setText(tr("Shall I do things for you, too?") if not on else tr("It works!") if self._did else tr("Now say what I should do"))
        key = self.cfg.get("do_key") or ""
        self.do_cap.setText(key_name(key) if key else talk_key(self.cfg))
        self.do_hint.setText(tr("Hold this key down, say it, let go.") if key else
                             tr("Hold this key down, move the mouse to “Do it” on the circle, say it, let go."))
        self.do_box.setCurrentIndex(max(self.do_box.findData(key), 0))
        wait = tr("You can try it as soon as the speech recognition is there.")
        if self.do_status.text() in ("", wait):
            self.do_status.setText("" if self.can_hear() else wait)
        self.do_status.setVisible(bool(self.do_status.text()))
        self.next_btn.setText(tr("Turn on") if not on else tr("Next") if self.first else tr("Finish"))

    # the language model
    def provider(self):
        return cloud_models.PROVIDERS[self.provider_box.currentData()]

    def _take_way(self, way):
        self.way = way
        self._refresh()

    def _change_cloud(self):
        self._changing = True
        self._cloud_changed()

    def _brain_done(self) -> bool:
        """Nothing is left to click for it: it is there, or on its way."""
        has = brain(self.cfg)
        return self.brain_load.busy() if self.way == "own" and has != "own" else has == self.way and not self._changing

    def _keys(self) -> dict:
        return dict(self.cfg.get("cloud_keys")) if isinstance(self.cfg.get("cloud_keys"), dict) else {}

    def _key(self) -> str:
        return self.key_edit.text().strip() or cloud_guard.reveal(self._keys().get(self.provider().key) or "")

    def _provider_changed(self):
        p = self.provider()
        eu = cloud_models.in_eu(self.cfg, p)
        each = cloud_models.task_cost(p.model(p.quick), p.eu_factor if eu else 1.0)
        self.price.setText((tr("Works in the EU.") + " " if eu else "") + tr("100 tasks cost about {cost}.", cost=cloud_models.euros(each * 100)))
        self.leaves.setText(cloud_models.what_leaves(p))
        self.yes_box.setText(tr("Yes, that may go to {name}", name=p.name))
        self.yes_box.setChecked(False)
        self.key_edit.clear()
        self.key_edit.setPlaceholderText(cloud_ui._shown_key(self._keys().get(p.key) or ""))
        self._cloud_changed()

    def _cloud_changed(self):
        self._serial += 1                       # an answer to what was in the fields before no longer counts
        self._testing = False
        if hasattr(self, "cloud_status"):
            self.cloud_status.setText("")
        self._refresh()

    def cloud_values(self) -> dict:
        p, keys = self.provider(), self._keys()
        if self.key_edit.text().strip():
            keys[p.key] = cloud_guard.protect(self.key_edit.text().strip())
        out = {"assist_where": "cloud", "cloud_provider": p.key, "cloud_keys": keys, "cloud_pictures": False}
        return {**out, "cloud_agreed": cloud_models.agreement({**self.cfg, **out}, p, time.strftime("%Y-%m-%d"))}

    def _fetch_or_test(self):
        if self.way == "own":
            self.brain_load.start()
            return
        self._serial += 1
        self._testing, self._values = True, self.cloud_values()
        self._dress(self.cloud_status, "body", theme.TEXT_MUTED)
        self.cloud_status.setText(tr("Checking …"))
        self.face.show_state("thinking")
        self._refresh()

        def work(serial=self._serial, cfg={**self.cfg, **self._values}):
            try:
                text, ok = cloud_ui.try_model(cfg), True
            except Exception as e:  # noqa: BLE001 — shown on the page
                text, ok = assist_ui.error_text(e), False
            try:
                self._tested.emit(serial, ok, text)
            except RuntimeError:
                pass                            # the window is closed
        threading.Thread(target=work, name="setup-model-test", daemon=True).start()

    def _on_tested(self, serial, ok, text):
        if serial != self._serial:
            return
        if ok:
            self._keep(self._values)
            self._provider_changed()            # the key's field is empty again
            self._changing = False
        self._testing = False
        self.cloud_status.setText(text)
        self._dress(self.cloud_status, "body", theme.OK if ok else theme.ERROR)
        self.face.show_state("happy" if ok else "sorry")
        self._refresh()

    def _show_brain(self):
        done, busy, has = self._brain_done(), self.brain_load.busy(), brain(self.cfg)
        self.title.setText(tr("I understand you") if done and not busy else tr("A language model for me"))
        self.brain_text.setVisible(not done or busy)
        self.server_part.setVisible(self.way == "server")
        self.own_part.setVisible(self.way == "own")
        self.cloud_part.setVisible(self.way == "cloud")
        self.cloud_text.setVisible(not done)
        self.cloud_fields.setVisible(not done)
        self.cloud_status.setVisible(bool(self.cloud_status.text()) or done)
        if done and self.way == "cloud" and not self.cloud_status.text():
            self.cloud_status.setText(self.states()["brain"][0])
        self.own_link2.setVisible(bool(self.model) and not done)
        self.other_btn.setVisible(done)
        self.cloud_link.setVisible(not busy)
        self.have_link.setVisible(not busy)
        self.own_text.setVisible(has != "own")
        self.own_note.setText(tr("You can go on meanwhile. Brepper tells you when it is ready.") if busy else
                              tr("It manages everyday tasks, not every one. The large services on the internet can do more.") if self.model == "gemma4-12b-q4" else
                              tr("It manages simple tasks. For harder ones a service on the internet is better."))
        self._progress(self.brain_load, self.own_status, self.own_bar, "", tr("It is there and works on this computer.") if has == "own" else "")
        self.next_btn.setText((tr("Next") if self.first else tr("Finish")) if done else tr("Test and turn on") if self.way == "cloud" else
                              tr("Try again") if self.brain_load.state == loads.FAILED else tr("Download"))

    def _show_browser(self):
        on = self.connected()
        self.title.setText(tr("The browser is connected") if on else tr("Connect the browser"))
        self.browser_text.setVisible(not on)
        self.browser_steps.setVisible(not on)
        self.browser_status.setText(tr("Brepper can now read web pages and work in them.") if on else
                                    tr("Waiting for the browser … It shows here by itself when it is connected."))
        self._dress(self.browser_status, "lead" if on else "body", theme.OK if on else theme.TEXT_MUTED)
        if on:
            self.face.show_state("happy")
        self.next_btn.setText(tr("Finish") if on else tr("Back"))

    def states(self) -> dict:
        """Every part: (what it is at, in a sentence; its colour; what its button says, "" for none)."""
        cfg, trouble = self.cfg, this_pc.microphone_trouble(self._mic)
        on, has = bool(cfg.get("pc_enabled")), brain(cfg)

        def loading(load, text):
            return load.text if load.state == loads.WAITING else f"{text} {int((load.share or 0) * 100)} %"
        if self.can_hear():
            how = how_to_dictate(cfg)
            speech = (trouble, theme.WARN, tr("Show")) if trouble else (how, theme.OK, tr("Try it"))
        elif self.speech.busy():
            speech = loading(self.speech, tr("The speech recognition is loading.")), theme.WARN, tr("Show")
        else:
            speech = tr("The speech recognition is not there yet."), theme.WARN, tr("Download")
        if not on:
            do = tr("Off. Brepper opens, clicks and types what you say."), theme.TEXT_FAINT, tr("Turn on")
        else:
            do = how_to_do(cfg), theme.OK, tr("Try it")
        provider = cloud_models.PROVIDERS.get(cfg.get("cloud_provider") or "")
        if self.brain_load.busy() and has != "own":
            model = loading(self.brain_load, tr("It is loading.")), theme.WARN, tr("Show")
        elif has:
            model = {"own": tr("On this computer."), "server": tr("The one from your settings."),
                     "cloud": tr("{name}, on the internet.", name=cloud_models.provider_name(provider) if provider else "")}[has], theme.OK, tr("Change")
        else:
            model = (tr("None yet. Without one, “Do it” only knows short commands.") if on else tr("Only needed with “Do it”."),
                     theme.WARN if on else theme.TEXT_FAINT, tr("Set up") if on else "")
        if self.connected():
            browser = tr("Connected."), theme.OK, ""
        elif assist_ui.on(cfg):
            browser = tr("Not connected. “Do it” needs it for web pages."), theme.WARN if has else theme.TEXT_FAINT, tr("Connect")
        else:
            browser = tr("Only needed with “Do it”."), theme.TEXT_FAINT, ""
        return {"speech": speech, "do": do, "brain": model, "browser": browser}

    def _show_all(self):
        self.title.setText(tr("You can start") if self.first and self.can_hear() else tr("Setup"))
        for part, (text, colour, button) in self.states().items():
            dot, state, btn = self.parts[part]
            state.setText(text)
            dot.setStyleSheet(f"color: {colour}; font-size: {theme.TYPE['lead']}px;")
            btn.setText(button)
            btn.setVisible(bool(button))
        self.next_btn.setText(tr("Finish"))

    # --- what is said while the window is in front (the main window tells) -------------------------------------------------------

    def takes_words(self) -> bool:
        return self.isVisible() and self.isActiveWindow() and self.page() in ("try", "do")

    def listening(self, on, dropped=False):
        """The recording began or ended. dropped: nothing comes of it (Esc, or a shortcut such as Ctrl+C)."""
        for cap in (self.do_cap, self.cap):
            cap.light(on and cap.isVisible())
        self.face.show_state("listening" if on else "calm" if dropped else "thinking")
        self._tell(tr("I am listening …") if on else "" if dropped else tr("One moment …"))

    def heard(self, text):
        """A dictation: on the page to try it, or with the wrong key on that of "Do it"."""
        if self.page() == "do":
            self.face.show_state("asking")
            self._tell(tr("I wrote that down: “{said}”. For “Do it” hold {key}.", said=text[:60], key=self.do_cap.text()), theme.WARN)
            return
        self.face.show_state("happy")
        self._said = True
        self.words.setText(text)
        self._dress(self.words, "title")
        self._refresh()

    def did(self, ok, text=""):
        """"Do it" carried a short command out, or could not."""
        self._did = self._did or ok
        self.face.show_state("happy" if ok else "sorry")
        self._tell(text or (tr("Done.") if ok else tr("That did not work.")), theme.OK if ok else theme.WARN)

    def trouble(self, text):
        self.face.show_state("sorry")
        self._tell(text, theme.WARN)

    def _tell(self, text, colour=theme.TEXT_MUTED):
        """What just happened with the voice, where the words would be."""
        if self.page() == "do":
            self.do_status.setText(text)
            self._dress(self.do_status, "lead", colour)
        else:
            self._said = False
            self.words.setText(text or tr("Your words appear here."))
            self._dress(self.words, "lead", colour)
        self._refresh()
