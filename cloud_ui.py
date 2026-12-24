"""Settings: "Where does the thinking happen?" (docs/cloud.md): on this
computer, on a server of the person's own, or with a cloud model and the
person's own key.

    Thinking     the rows for the page Recall & PC, put into its form; values()
                 is what is saved
    sign         the mark of a cloud model for the answer window: text, colour,
                 and what the pointer shows; sign_for: the same by the settings

This computer is the first choice and the one that is set. A cloud model is
used only when three things are there: the choice, a key, and a yes to the
text that says what leaves the computer. The yes counts for one provider;
another one, or pictures on top, asks again. The test sends a made-up text,
nothing of the person's.
"""
import html
import sys
import threading
import time
from urllib.parse import urlsplit

from PyQt6.QtCore import QObject, QSignalBlocker, QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QLabel, QLineEdit, QPushButton,
                             QRadioButton)

import cloud_guard
import cloud_models
import theme
from i18n import tr

# What the test asks: as long and as shaped as one small step of the PC control, about nobody.
TEST_TEXT = ("In front: Chromium, window \"Garden shop\"\n[1] link \"Home\"\n[2] field \"Search\"\n[3] button \"Search\"\n"
             "[4] link \"Watering cans\"\n[5] link \"Flower pots\"\n\nThe task: show the flower pots.\nWhich number is to be clicked?")
TEST_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["number", "why"],
               "properties": {"number": {"type": "integer"}, "why": {"type": "string"}}}


def sign(model) -> tuple:
    """("Cloud: Mistral", colour, explanation) for a model whose answers come
    from outside the person's own network, ("", "", "") for one at home.
    model: the LocalModel or CloudModel that is asked (None: none)."""
    if model is not None and getattr(model, "cloud", False):
        return _cloud_sign(model.choice)
    url = getattr(model, "url", "")
    return _outside_sign(url) if url and (getattr(model, "elsewhere", False) or not _own(url)) else ("", "", "")


def sign_for(cfg, backend="pc") -> tuple:
    """The same for the settings, before the model is asked. backend: what the
    answer window works with; only Recall ("recall") and the PC control ("pc")
    use this model."""
    if backend not in ("recall", "pc"):
        return "", "", ""
    if cloud_models.where(cfg) == "cloud":
        try:
            choice = cloud_models.chosen(cfg)
        except ValueError:
            return "", "", ""                   # nothing is asked: the answer window says what is missing
        return _cloud_sign(choice) if cloud_models.agreed(cfg, choice.provider) else ("", "", "")
    import local_model
    first = next((url for _, url, _, _ in local_model.choices(cfg) if _own(url) or cfg.get("assist_allow_remote")), "")
    return _outside_sign(first) if first and not _own(first) else ("", "", "")


def _cloud_sign(choice) -> tuple:
    name = choice.provider.name or urlsplit(choice.url).hostname or ""
    return (tr("Cloud: {name}", name=name), theme.WARN,
            tr("{name} works this out, with the model {model}. The words needed for it leave this computer.", name=name, model=choice.model.name))


def _outside_sign(url) -> tuple:
    host = urlsplit(url).hostname or url
    return tr("Outside: {name}", name=host), theme.WARN, tr("The model at {host} works this out, outside your own network.", host=host)


def _own(url) -> bool:
    import local_model
    return local_model.is_own(url)


def _shown_key(kept) -> str:
    """The line in the empty key field: that there is one, and how it ends."""
    key = cloud_guard.reveal(kept) if kept else ""
    if kept and not key:
        return tr("stored by another Windows account, enter it again")
    return tr("stored, ends in …{end}", end=key[-4:]) if len(key) >= 12 else tr("stored") if key else tr("paste your key here")


class Beside(QLabel):
    """Words beside a field, over as many lines as they need. A plain QLabel
    asks for the height of a narrow column, and the form leaves a gap."""

    def __init__(self, colour=theme.TEXT_MUTED, text=""):
        super().__init__(text)
        self.setWordWrap(True)
        self.setStyleSheet(f"color: {colour};")

    def sizeHint(self):
        width = max(self.width(), 300) if self.isVisible() else 480
        return QSize(300, max(self.heightForWidth(width), 0))


class Thinking(QObject):
    """The part "Where does the thinking happen?" of the page `page`
    (assist_ui.AssistPage: its cfg and its helpers _section, _note, _row)."""
    checked = pyqtSignal(int, str, bool)
    answered = pyqtSignal(bool)              # the small question was answered, or not (for the page around it)

    def __init__(self, page, form):
        super().__init__(page)
        self.page, self.form, cfg = page, form, page.cfg
        self._serial = 0
        self._keys = {k: v for k, v in (cfg.get("cloud_keys") or {}).items()} if isinstance(cfg.get("cloud_keys"), dict) else {}
        self._models = {k: dict(v) for k, v in (cfg.get("cloud_model") or {}).items() if isinstance(v, dict)} if isinstance(cfg.get("cloud_model"), dict) else {}
        self._eu = dict(cfg.get("cloud_eu") or {}) if isinstance(cfg.get("cloud_eu"), dict) else {}
        said = cfg.get("cloud_agreed")
        self._agreed = dict(said) if isinstance(said, dict) else {}
        self._rows = {"here": [], "server": [], "cloud": []}
        self.checked.connect(self._on_checked)
        first, self._wanted = form.rowCount(), True
        page._section(form, tr("Where does the thinking happen?"))
        form.addRow(page._note(tr("Recall and \"Do it\" need a language model. Both work with the same one.")))
        self._choice(form)
        self._here()
        self._server(cfg)
        self._cloud(cfg)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.check_btn = QPushButton(tr("Check"))
        self.check_btn.clicked.connect(self.check)
        form.addRow(tr("Now:"), page._row(self.status, self.check_btn))
        items = (form.itemAt(i, role) for i in range(first, form.rowCount())
                 for role in (QFormLayout.ItemRole.SpanningRole, QFormLayout.ItemRole.FieldRole))
        self._every = [item.widget() for item in items if item is not None and item.widget() is not None]
        self._fill_provider()
        self._changed()
        self._as_saved = self._state() if cloud_models.where(cfg) == "cloud" else None
        self._say_what_is_missing()

    # -- the rows
    def _choice(self, form):
        self.group, now = QButtonGroup(self), cloud_models.where(self.page.cfg)
        self.where_btns = {}
        for key, text in (("here", tr("On this computer (recommended): nothing leaves it")),
                          ("server", tr("On my own server: I give its address")),
                          ("cloud", tr("In the cloud, with my own key: for computers without a graphics card"))):
            b = self.where_btns[key] = QRadioButton(text)
            b.setChecked(key == now)
            b.toggled.connect(lambda on, self=self: on and self._changed())
            self.group.addButton(b)
            form.addRow("", b)

    def _add(self, part, label, widget):
        """A row that shows only while `part` is chosen."""
        self.form.addRow(label, widget) if label is not None else self.form.addRow(widget)
        self._rows[part].append(widget)
        return widget

    def _here(self):
        self._add("here", None, self.page._note(tr(
            "A model you already set up in Brepper is used. None yet? Switch on \"Written text\": Brepper downloads one there. "
            "Without a model Recall works as a plain search, and \"Do it\" does the common commands.")))

    def _server(self, cfg):
        self.url_edit = QLineEdit(cfg.get("assist_url") or "")
        self.url_edit.setPlaceholderText("http://127.0.0.1:11434/v1")
        self._add("server", tr("Address:"), self.url_edit)
        self.model_edit = QLineEdit(cfg.get("assist_model") or "")
        self.model_edit.setPlaceholderText(tr("empty: the first one the server offers"))
        self._add("server", tr("Model:"), self.model_edit)
        self.key_edit = QLineEdit(cfg.get("assist_key") or "")
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText(tr("optional"))
        self._add("server", tr("Key:"), self.key_edit)
        self.remote_box = QCheckBox(tr("It may be outside my own network: what I read then goes there"))
        self.remote_box.setChecked(bool(cfg.get("assist_allow_remote")))
        self._add("server", "", self.remote_box)

    def _cloud(self, cfg):
        row, note = self.page._row, Beside
        self.provider_box = QComboBox()
        for key in cloud_models.ORDER:
            p = cloud_models.PROVIDERS[key]
            self.provider_box.addItem(tr("{name} (EU)", name=p.name) if p.eu_first else cloud_models.provider_name(p), key)
        self.provider_box.setCurrentIndex(max(self.provider_box.findData(cfg.get("cloud_provider") or ""), 0))
        self.provider_box.currentIndexChanged.connect(self._other_provider)
        self._add("cloud", tr("Provider:"), self.provider_box)
        self.cloud_url_edit = QLineEdit(cfg.get("cloud_url") or "")
        self.cloud_url_edit.setPlaceholderText("https://…/v1")
        self.cloud_url_edit.textChanged.connect(self._terms_changed)
        self._add("cloud", tr("Address:"), self.cloud_url_edit)
        self.cloud_key_edit = QLineEdit()
        self.cloud_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.cloud_key_edit.textChanged.connect(self._say_what_is_missing)
        self.forget_btn = QPushButton(tr("Forget"))
        self.forget_btn.clicked.connect(self._forget)
        self._add("cloud", tr("Key:"), row(self.cloud_key_edit, self.forget_btn))
        self.key_note = self._add("cloud", "", note())
        self.key_note.setTextFormat(Qt.TextFormat.RichText)
        self.key_note.setOpenExternalLinks(True)
        self.quick_box, self.eyes_box = QComboBox(), QComboBox()
        for box in (self.quick_box, self.eyes_box):
            box.setEditable(True)               # models come and go: a name can be typed as well
            box.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            box.lineEdit().setPlaceholderText(tr("name of the model"))
            box.currentTextChanged.connect(self._cost_changed)
        self._add("cloud", tr("Model:"), self.quick_box)
        self.cost_note = self._add("cloud", "", note())
        self.eu_box = QCheckBox()
        self.eu_box.clicked.connect(self._cost_changed)
        self._add("cloud", "", self.eu_box)
        self.eu_note = self._add("cloud", "", note())
        self.cloud_pictures_box = QCheckBox(tr("Pictures of the window may go there as well"))
        self.cloud_pictures_box.setChecked(bool(cfg.get("cloud_pictures")))
        self.cloud_pictures_box.clicked.connect(self._terms_changed)
        self._add("cloud", "", self.cloud_pictures_box)
        self._add("cloud", tr("Model for pictures:"), self.eyes_box)
        self.limit_box = QDoubleSpinBox()
        self.limit_box.setRange(0.10, 500.0)
        self.limit_box.setSingleStep(0.50)
        self.limit_box.setDecimals(2)
        self.limit_box.setPrefix("€ ")
        self.limit_box.setValue(cloud_models.limit_of(cfg))
        self.spent = note()
        self._add("cloud", tr("At most a day:"), row(self.limit_box, self.spent, stretch=1))
        self.terms = self._add("cloud", tr("What leaves this computer:"), note(theme.TEXT))
        self.yes_box = QCheckBox()
        self.yes_box.clicked.connect(self._say_what_is_missing)
        self._add("cloud", "", self.yes_box)

    # -- what follows from what
    def where(self) -> str:
        return next((k for k, b in self.where_btns.items() if b.isChecked()), "here")

    def provider(self):
        return cloud_models.PROVIDERS[self.provider_box.currentData()]

    def _changed(self):
        """Another place was chosen: its rows, not those of the others."""
        self._fit_rows()
        self._serial += 1                       # an answer still under way is about the place before
        self.status.setText("")
        self._say_what_is_missing()

    def _fit_rows(self):
        now = self.where() if self._wanted else ""
        for part, widgets in self._rows.items():
            for w in widgets:
                self.form.setRowVisible(w, part == now)
        if now == "cloud":
            self._show_for_provider()

    def show(self, on):
        """On the page only while something on it needs a model."""
        if on == self._wanted:
            return
        self._wanted = on
        for w in self._every:
            self.form.setRowVisible(w, on)
        self._fit_rows()

    def _show_for_provider(self):
        p, pictures = self.provider(), self.cloud_pictures_box.isChecked()
        self.form.setRowVisible(self.cloud_url_edit, p.key == "own")
        self.form.setRowVisible(self.eu_box, bool(p.url_eu))
        self.form.setRowVisible(self.eu_note, bool(p.url_eu and p.eu_note))
        self.form.setRowVisible(self.eyes_box, pictures and not self._one_for_both())

    def _one_for_both(self) -> bool:
        """Does the model for words look at pictures too? Then there is nothing to choose."""
        p, name = self.provider(), self._chosen_name(self.quick_box)
        return p.key != "own" and p.eyes == p.quick and name == p.quick and not (self._models.get(p.key) or {}).get("eyes")

    def _fill_provider(self):
        """The fields as they were left for this provider."""
        p = self.provider()
        self._shown = p.key
        names = self._models.get(p.key) or {}
        for box, chosen, usual in ((self.quick_box, names.get("quick"), p.quick), (self.eyes_box, names.get("eyes"), p.eyes)):
            with QSignalBlocker(box):
                box.clear()
                for m in p.models:
                    if box is self.quick_box or m.sees:
                        box.addItem(m.name + (f" ({tr(m.note)})" if m.note else ""), m.id)
                at = box.findData(chosen or usual)
                if at >= 0:
                    box.setCurrentIndex(at)
                else:
                    box.setCurrentIndex(-1)
                    box.setEditText(chosen or "")
        with QSignalBlocker(self.cloud_key_edit):
            self.cloud_key_edit.clear()
        self.cloud_key_edit.setPlaceholderText(_shown_key(self._keys.get(p.key)))
        self.forget_btn.setVisible(bool(self._keys.get(p.key)))
        kept = (tr("Windows encrypts it for your account.") if sys.platform == "win32"
                else tr("It is kept in Brepper's settings file, which only your account can read."))
        where_from = tr("You get one at {link}.", link=f'<a style="color:{theme.SIGNAL}" href="{html.escape(p.keys_at)}">'
                        f"{html.escape(urlsplit(p.keys_at).hostname or '')}</a>") if p.keys_at else tr("Leave it empty if that server wants none.")
        self.key_note.setText(where_from + " " + html.escape(kept))
        self.eu_box.setText(tr("Worked on in the EU") + (f" (+{round((p.eu_factor - 1) * 100)} %)" if p.eu_factor > 1 else ""))
        self.eu_note.setText(tr(p.eu_note) if p.eu_note else "")
        self.eu_box.setChecked(bool(self._eu.get(p.key, p.eu_first)))
        self._terms_changed()
        self._cost_changed()

    def _other_provider(self):
        self._keep_provider()
        self._fill_provider()
        self._changed()

    def _keep_provider(self):
        """What is in the fields, kept for the provider it was entered for."""
        key = self._shown
        entered = self.cloud_key_edit.text().strip()
        if entered:
            self._keys[key] = cloud_guard.protect(entered)
        p = cloud_models.PROVIDERS[key]
        names = {"quick": self._chosen_name(self.quick_box), "eyes": self._chosen_name(self.eyes_box)}
        # The usual ones are not written down: when Brepper learns of a better one, it is used.
        names = {k: v for k, v in names.items() if v and v != {"quick": p.quick, "eyes": p.eyes}[k]}
        self._models[key] = names
        if not names:
            del self._models[key]
        if p.url_eu and self.eu_box.isChecked() != p.eu_first:
            self._eu[key] = self.eu_box.isChecked()
        else:
            self._eu.pop(key, None)

    @staticmethod
    def _chosen_name(box) -> str:
        text = box.currentText().strip()
        at = box.findText(text)
        return box.itemData(at) if at >= 0 and text else text

    def _forget(self):
        self._keys.pop(self.provider().key, None)
        self.cloud_key_edit.clear()
        self.cloud_key_edit.setPlaceholderText(_shown_key(""))
        self.forget_btn.hide()
        self._as_saved = None
        self._say_what_is_missing()

    def _terms_changed(self, *_):
        """Another provider, address, or pictures: the text says so, and the yes has to be a new one."""
        p, pictures = self.provider(), self.cloud_pictures_box.isChecked()
        host = urlsplit(self.cloud_url_edit.text().strip()).hostname or ""
        name = p.name or host or tr("this server")
        self.terms.setText(cloud_models.what_leaves(p, pictures, host))
        self.yes_box.setText(tr("Yes, that may go to {name}", name=name))
        self.yes_box.setChecked(cloud_models.agreed({"cloud_agreed": self._agreed, "cloud_pictures": pictures,
                                                     "cloud_url": self.cloud_url_edit.text()}, p))
        self._show_for_provider()
        self._say_what_is_missing()

    def _cost_changed(self, *_):
        p = self.provider()
        m = p.model(self._chosen_name(self.quick_box))
        each = cloud_models.task_cost(m, p.eu_factor if p.url_eu and self.eu_box.isChecked() else 1.0)
        self.cost_note.setText(tr("100 tasks cost about {cost}.", cost=cloud_models.euros(each * 100)) if each else tr(
            "Brepper does not know this model's price. It cannot count the cost, and the limit below does not hold."))
        self._show_for_provider()
        self._say_what_is_missing()

    def show_spent(self):
        d = cloud_guard.ledger.today()
        self.spent.setText(tr("Then Brepper asks you. Used today: {cost}.", cost=cloud_models.euros(d.get("eur", 0)))
                           if d.get("tasks") else tr("Then Brepper asks you. Nothing used today."))

    def missing(self) -> str:
        """What a cloud model still lacks before it is used; "" when nothing."""
        p = self.provider()
        if p.key == "own" and not urlsplit(self.cloud_url_edit.text().strip()).hostname:
            return tr("Not in use yet: the address is missing.")
        if p.key != "own" and not self.cloud_key_edit.text().strip() and not cloud_guard.reveal(self._keys.get(p.key) or ""):
            return tr("Not in use yet: the key is missing.")
        if not self._chosen_name(self.quick_box):
            return tr("Not in use yet: the model is missing.")
        return "" if self.yes_box.isChecked() else tr("Not in use yet: your yes above is missing.")

    def _say_what_is_missing(self, *_):
        if not hasattr(self, "status"):
            return                              # still being built
        cloud = self.where() == "cloud"
        self.check_btn.setText(tr("Test") if cloud else tr("Check"))
        self.check_btn.setToolTip(tr("Sends a made-up question, nothing of yours. It costs less than 0.1 cents.") if cloud else "")
        if not cloud:
            return
        self.show_spent()
        lacks = self.missing()
        self._serial += 1
        used = not lacks and self._state() == getattr(self, "_as_saved", None)
        self._say(lacks or (tr("In use.") if used else tr("Ready. Brepper uses it once you save.")), theme.WARN if lacks else theme.OK if used else theme.TEXT_MUTED)

    def _state(self) -> tuple:
        return (self.where(), self.provider().key, self.cloud_url_edit.text(), self.cloud_key_edit.text(), self.quick_box.currentText(),
                self.eyes_box.currentText(), self.eu_box.isChecked(), self.cloud_pictures_box.isChecked(), self.yes_box.isChecked())

    def _say(self, text, colour):
        self.status.setText(text)
        self.status.setStyleSheet(f"color: {colour};")

    # -- what is saved
    def values(self) -> dict:
        self._keep_provider()
        p, pictures = self.provider(), self.cloud_pictures_box.isChecked()
        out = {"assist_where": self.where(),
               "assist_url": self.url_edit.text().strip(), "assist_model": self.model_edit.text().strip(),
               "assist_key": self.key_edit.text().strip(), "assist_allow_remote": self.remote_box.isChecked(),
               "cloud_provider": p.key if self.where() == "cloud" or self.page.cfg.get("cloud_provider") else "",
               "cloud_url": self.cloud_url_edit.text().strip().rstrip("/"), "cloud_keys": dict(self._keys),
               "cloud_model": {k: dict(v) for k, v in self._models.items()}, "cloud_eu": dict(self._eu),
               "cloud_pictures": pictures, "cloud_limit": round(self.limit_box.value(), 2)}
        if not self.yes_box.isChecked():
            self._agreed = {}
        elif not cloud_models.agreed({**out, "cloud_agreed": self._agreed}, p):
            self._agreed = cloud_models.agreement(out, p, time.strftime("%Y-%m-%d"))
        out["cloud_agreed"] = dict(self._agreed)
        return out

    # -- does it answer?
    def check(self):
        """Asks the model a small made-up question, in a thread: the first answer may take seconds."""
        self._serial += 1
        serial, cfg = self._serial, {**self.page.cfg, **self.values()}
        self._say(tr("Checking …"), theme.TEXT_MUTED)
        cloud = cfg["assist_where"] == "cloud"
        lacks = self.missing() if cloud else ""
        if cloud:       # the test holds nothing of the person's: it may go out before the yes
            cfg["cloud_agreed"] = cloud_models.agreement(cfg, self.provider(), "")

        def work():
            import assist_ui
            try:
                text, ok = try_model(cfg), True
                if lacks:
                    text += " " + lacks
            except Exception as e:  # noqa: BLE001 — shown on the page
                text, ok = assist_ui.error_text(e), False
            try:
                self.checked.emit(serial, text, ok and not lacks)
            except RuntimeError:
                pass                              # the settings are closed
        threading.Thread(target=work, name="assist-model-check", daemon=True).start()

    def _on_checked(self, serial, text, ok):
        if serial == self._serial:
            self._say(text, theme.OK if ok else theme.WARN)
            self.answered.emit(ok)
            if self.where() == "cloud":
                self.show_spent()


def try_model(cfg) -> str:
    """One small question to the model of these settings: how long it took, and
    for a cloud model what a hundred tasks would cost."""
    import local_model
    m = local_model.for_config(cfg)
    t = time.monotonic()
    if not m.cloud:
        m.chat([{"role": "user", "content": "Answer with the word: ready"}], max_tokens=8, timeout=(5, 40))
        return tr("{model} on {host} answers in {s} s.", model=m.model or tr("The model"), host=urlsplit(m.url).hostname or "?",
                  s=f"{time.monotonic() - t:.1f}")
    got = m.json([{"role": "system", "content": "You operate a computer for a person, one small step at a time."}, {"role": "user", "content": TEST_TEXT}],
                 TEST_SCHEMA, max_tokens=120, timeout=(5, 40))
    seconds, text = time.monotonic() - t, []
    text.append(tr("{model} answers in {s} s.", model=m.choice.model.name, s=cloud_models.seconds(seconds)))
    if got.get("number") != 5:
        text.append(tr("It got the small test task wrong: another model may do better."))
    each = cloud_models.task_cost(m.choice.model, m.choice.factor)
    if each:
        text.append(tr("100 tasks cost about {cost}.", cost=cloud_models.euros(each * 100)))
    if m.choice.eyes is not None:
        m.chat([{"role": "user", "content": [{"type": "text", "text": "Which colour is this? One word."},
                                             {"type": "image_url", "image_url": {"url": _red_square()}}]}], max_tokens=10, timeout=(5, 40))
        text.append(tr("It sees pictures."))
    return " ".join(text)


def _red_square() -> str:
    """A small picture of nothing, for the test."""
    import base64

    from PyQt6.QtCore import QBuffer, QIODevice
    from PyQt6.QtGui import QColor, QImage
    image = QImage(96, 96, QImage.Format.Format_RGB32)
    image.fill(QColor("#C03030"))
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buf, "JPEG", 80)
    return "data:image/jpeg;base64," + base64.b64encode(bytes(buf.data())).decode("ascii")
