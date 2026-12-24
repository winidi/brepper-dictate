"""live_ui.py: the sign, the settings and the way between session and main
window. Offscreen; no microphone, no model, no sound."""
import time
from types import SimpleNamespace as NS

import pytest
from PyQt6.QtCore import QEvent, QObject, QPointF, Qt, pyqtSignal
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication, QFormLayout, QLabel, QWidget

import core
import live_notes
import live_ui
import wm
from live_session import Deed, Entry, Where
from live_ui import Live, LiveSettings, Pill, buttons_for, taken_for
from live_words import Heard


@pytest.fixture(scope="module")
def app():
    yield QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def quiet(monkeypatch, tmp_path):
    monkeypatch.setattr(core, "save_config", lambda cfg: None)
    monkeypatch.setattr(live_notes, "FILE", tmp_path / "notes.jsonl")
    monkeypatch.setattr(live_ui.live_around, "able", lambda: True)


def entry(kind, text="Worte", deed=None, sure=True, **k):
    return Entry(Heard(text, kind, text, sure=sure), Where(), deed, serial=1, **k)


def until(app, test, seconds=3.0):
    end = time.monotonic() + seconds
    while not test() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.005)
    return test()


def undo():
    return True


# ================================================================ the sign
@pytest.mark.parametrize("e, what", [
    (entry("write", deed=Deed(True, "", undo)), ["undo", "note"]), (entry("note", deed=Deed(True, "Noted.", undo)), ["undo", "write"]),
    (entry("command", deed=Deed(True, "Louder", undo)), ["undo"]), (entry("command", deed=Deed(True, "It is ten.")), []),
    (entry("command", deed=Deed(True, "Shall I?", asks=True)), ["yes", "no"]), (entry("do", deed=Deed(True, "", running=True)), ["stop"]),
    (entry("write", sure=False), ["write", "note", "do"]), (entry("other"), ["write", "note", "do"]), (entry("stop"), []),
    (entry("write", deed=Deed(False, "No field.")), ["note"]), (entry("write", deed=Deed(True, "", undo), undone=True), ["note", "do"])])
def test_the_buttons_of_a_sentence(e, what):
    assert [w for _, w in buttons_for(e)] == what and taken_for(e)


def test_the_sign_stays_while_the_microphone_is_open(app):
    p = Pill()
    p.show_state("listening")
    p.show_entry(entry("note", deed=Deed(True, "Noted.", undo)))
    p._card_over()
    assert p.isVisible() and p.card.isHidden() and not p._gone.isActive()
    p.show_state("paused")
    assert p.isVisible() and "off" in p.label.text()
    p.show_state("off")
    assert p._gone.isActive()
    p.show_state("listening")                   # started again at once: it does not vanish
    assert not p._gone.isActive()
    p.hide()


def _mouse(p, kind, x, y, button=Qt.MouseButton.LeftButton):
    at = QPointF(x, y)
    g = QPointF(p.mapToGlobal(at.toPoint()))
    QApplication.sendEvent(p, QMouseEvent(kind, at, g, button, button, Qt.KeyboardModifier.NoModifier))


def test_click_pauses_drag_moves_right_click_ends(app):
    p, got = Pill(), []
    p.clicked.connect(lambda: got.append("click"))
    p.ended.connect(lambda: got.append("end"))
    p.moved.connect(lambda x, y: got.append((x, y)))
    p.place(300, 300)
    p.show_state("listening")
    y = p.bar.geometry().center().y()
    _mouse(p, QEvent.Type.MouseButtonPress, 20, y)
    _mouse(p, QEvent.Type.MouseButtonRelease, 20, y)
    assert got == ["click"]
    _mouse(p, QEvent.Type.MouseButtonPress, 20, y)
    _mouse(p, QEvent.Type.MouseMove, 80, y)
    _mouse(p, QEvent.Type.MouseButtonRelease, 20, y)
    assert got[1:] == [(360, 300)]
    _mouse(p, QEvent.Type.MouseButtonPress, 20, y, Qt.MouseButton.RightButton)
    assert got[-1] == "end"
    p.hide()


def test_the_bar_stays_in_place_when_a_card_opens(app):
    p = Pill()
    g = p.screen().availableGeometry()
    for y in (g.top() + 40, g.bottom() - 80):
        p.place(g.left() + 100, y)
        p.show_state("listening")
        before = p.mapToGlobal(p.bar.pos())
        p.show_entry(entry("do", "Ein ziemlich langer Satz, der über die ganze Breite geht und noch weiter " * 3, Deed(True, "", running=True)))
        assert p.mapToGlobal(p.bar.pos()) == before
        assert g.contains(p.geometry())
        p._hide_card()
    p.place(g.right() - 5, g.bottom() - 5)          # a corner that is off the screen now: a smaller monitor
    p.show_entry(entry("note", deed=Deed(True, "Noted.", undo)))
    assert g.contains(p.geometry())
    p.hide()


def test_a_card_that_is_brought_up_to_date_has_room_for_its_buttons(app):
    p = Pill()
    p.show_state("listening")
    p.show_entry(entry("note", deed=Deed(True, "Noted.", undo)))
    app.processEvents()
    whole = p.card.height()
    p._hide_card()
    p.show_entry(entry("note"))                     # first the words, then what became of them
    app.processEvents()
    p.show_entry(entry("note", deed=Deed(True, "Noted.", undo)))
    assert p.card.height() == whole
    app.processEvents()
    assert all(b.isVisible() and p.card.rect().contains(b.geometry()) and b.height() >= b.sizeHint().height() for b in p.buttons)
    p.hide()


# ================================================================ the way to the main window
class Window(QObject):
    """An answer window, as far as the session knows it."""
    released = pyqtSignal()

    def __init__(self, backend):
        super().__init__()
        self.backend, self.gone, self.streaming, self.front, self._text, self.card, self.heard = backend, False, True, None, "", None, []

    def busy(self):
        return self.streaming

    def text(self):
        return self._text

    def open_question(self):
        return self.card

    def said(self, text):
        self.heard.append(text)
        self.card = None

    def finish(self, text):
        self._text, self.streaming = text, False
        self.released.emit()


class Program(QObject):
    def __init__(self, **cfg):
        super().__init__()
        self.cfg = {"live_enabled": True, "pc_enabled": True, "live_sounds": False, **cfg}
        self.recorder, self.assist, self._answers = NS(recording=False), NS(service=None, _warm=lambda cfg: None), []
        self.context, self.context_image, self._press_wid, self._press_title, self._answer_target = "mine", None, 1, "t", None
        self.asked, self.stopped = [], []

    def on_ask_bot(self, text, reasoning, picture, backend):
        self.asked.append((text, backend, picture, self._press_wid, self._answer_target))
        if self._answer_target is None:
            self._answers.append(Window(backend))
        else:
            self._answer_target.streaming = True

    def _stop_turn(self, w):
        self.stopped.append(w)


class Session:
    def __init__(self):
        self.on = self.always = self.paused = self.silent = self.itself = False
        self.ended = self.error = self.call = ""
        self.state, self.sense = "listening", NS(able=True)
        self.ear, self.calls, self.works = None, [], True

    def start(self, always=False, itself=False):
        self.calls.append(("start", always, True) if itself else ("start", always))
        self.on, self.always, self.itself = self.works, always, itself
        if self.works:
            self.on_state("listening")
        else:
            self.error = "No microphone."
        return self.works

    def stop(self, why=""):
        if self.on:
            self.on, self.ended = False, why
            self.on_state("off")

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *a: self.calls.append((name, *a))


class Voice:
    speaking = False

    def __init__(self):
        self.said = []

    def say(self, text):
        self.said.append(text)

    def tone(self, up):
        self.said.append("up" if up else "down")

    def stop(self):
        self.said.append("quiet")

    def forget(self):
        pass


@pytest.fixture
def live(app, monkeypatch):
    made = []

    def make(**cfg):
        p = Program(**cfg)
        x = Live(p, session=Session(), speaker=Voice(), judge=NS(ready=lambda: None, forget=lambda: None))
        made.append(x)
        return x
    monkeypatch.setattr(wm, "get_backend", lambda: NS(get_info=lambda deep=False: wm.WMInfo(app_name="chrome", window_title="Page")))
    yield make
    for x in made:
        x._watch.stop()
        if x.pill is not None:
            x.pill.hide()


def test_the_key_starts_and_ends_and_a_held_key_is_one_press(app, live):
    x = live(live_sounds=True)
    for _ in range(5):
        x.key()
    assert until(app, lambda: x.on and not x._starting) and x.session.calls.count(("start", False)) == 1
    assert x.pill.isVisible() and x.speaker.said == ["up"]
    x._key_at = 0
    x.key()
    assert until(app, lambda: not x.on) and x.speaker.said[-1] == "down"


def test_a_microphone_that_does_not_open_is_said_on_the_sign(app, live):
    x = live()
    x.session.works = False
    x.start()
    assert until(app, lambda: not x._starting) and x.pill.label.text() == "No microphone."


def test_nothing_starts_by_itself(app, live):
    for cfg in ({}, {"live_enabled": False, "live_always": True, "live_always_agreed": True}, {"live_always": True}):
        x = live(**cfg)
        x.apply()
        assert not x._starting and not x.on and x.pill is None


def test_always_ready_comes_back_after_the_lock_but_not_after_an_end_by_hand(app, live, monkeypatch):
    x = live(live_always=True, live_always_agreed=True)
    locked = [True]
    monkeypatch.setattr(x.desk, "locked", lambda: locked[0])
    x.apply()
    assert until(app, lambda: x.on and not x._starting) and x.session.always
    x.session.stop("locked")
    app.processEvents()
    x._look()
    assert not x._starting and x._watch.isActive()
    locked[0] = False
    x._look()
    assert until(app, lambda: x.on and not x._starting)
    x.end()
    app.processEvents()
    x._look()
    assert not x.on and not x._starting and not x._watch.isActive()


def test_the_key_switches_between_always_ready_and_a_session(app, live):
    x = live(live_always=True, live_always_agreed=True)
    x.apply()
    assert until(app, lambda: x.on and not x._starting) and x.session.always
    x.toggle()
    assert until(app, lambda: not x._starting) and x.on and not x.session.always
    x.session.state = "listening"
    x.toggle()
    assert x.on and x.session.always
    x.pill.ended.emit()
    assert not x.on and x._rest


def test_a_task_goes_to_a_window_and_its_end_is_told(app, live):
    x = live(live_speak=True)
    x.session.on = True
    where = Where(True, "chrome", "Page", NS(hwnd=42, title="Page", exe="chrome"))
    x._ask("pc", "Klick auf Senden.", where)
    p = x.program
    assert until(app, lambda: p.asked) and p.asked == [("Klick auf Senden.", "pc", False, 42, None)]
    assert (p.context, p._press_wid, p._answer_target) == ("mine", 1, None)          # as it was: the hotkey's own
    win = p._answers[0]
    win.finish("Die Mail ist raus.")
    assert ("finished",) in x.session.calls and x.speaker.said == ["Die Mail ist raus."]
    x._ask("pc", "Und jetzt schließ sie.", where)
    assert until(app, lambda: len(p.asked) == 2) and p.asked[1][4] is win and len(p._answers) == 1


def test_a_question_in_a_window_is_told_once_and_a_spoken_yes_reaches_it(app, live):
    x = live(live_speak=True)
    x.session.on = True
    win = Window("pc")
    win.live, win.card = True, {"title": "Soll ich senden?"}
    x.program._answers.append(win)
    x._look()
    x._look()
    assert x.session.calls.count(("asked",)) == 1 and x.speaker.said == ["Soll ich senden?"]
    x.desk.answer(True, "Ja, mach das.")
    app.processEvents()
    assert win.heard == ["Ja, mach das."]


def test_stop_reaches_the_window(app, live):
    x = live()
    win = Window("pc")
    x.program._answers.append(win)
    x.desk.interrupt()
    app.processEvents()
    assert x.program.stopped == [win]


def test_the_buttons_do_what_they_say(app, live):
    x = live()
    for what in ("undo", "yes", "no", "stop", "note"):
        x._on_chosen(what)
    assert x.session.calls == [("take_back",), ("reply", True), ("reply", False), ("interrupt",), ("change", "note")]


def test_what_is_spoken_is_short_and_only_when_wanted(app, live):
    x = live()
    e = entry("note", deed=Deed(True, "Noted.", undo))
    x._on_entry(e)
    assert x.speaker.said == []
    x.cfg["live_speak"] = True
    x._on_entry(e)
    x._on_entry(entry("write", deed=Deed(True, "", undo)))
    assert x.speaker.said == ["Noted."]


# ================================================================ settings
def settings(cfg):
    page = QWidget()
    f = QFormLayout(page)
    s = LiveSettings(f, cfg, lambda text: QLabel(text), lambda form, text: form.addRow(QLabel(text)), parent=page)
    s.page = page
    return s


def test_everything_is_off_until_it_is_switched_on(app):
    v = settings({}).values()
    assert not any(v[k] for k in ("live_enabled", "live_always", "live_speak", "live_headset", "live_key")) and v["live_idle_min"] == 5
    for k in v:
        assert k in core.DEFAULT_CONFIG
    assert not core.DEFAULT_CONFIG["live_enabled"] and not core.DEFAULT_CONFIG["live_always"]


def test_the_part_lies_in_the_page_and_shows_little_while_it_is_off(app):
    page = QWidget()
    f = QFormLayout(page)
    first, last = QLabel("Do it"), QLabel("Browser extension")
    f.addRow(first)
    f.addRow(last)
    s = LiveSettings(f, {}, lambda text: QLabel(text), lambda form, text: form.addRow(QLabel(text)), parent=page, before=last)
    assert f.getWidgetPosition(first)[0] == 0 and f.getWidgetPosition(last)[0] == f.rowCount() - 1
    assert not f.isRowVisible(s.always_box) and f.isRowVisible(s.on_box)
    s.on_box.click()
    assert f.isRowVisible(s.always_box) and not f.isRowVisible(s.voice_note)
    s.speak_box.click()
    assert f.isRowVisible(s.voice_note)


def test_always_ready_asks_once(app, monkeypatch):
    asked, answer = [], [False]
    monkeypatch.setattr(live_ui, "ask_always", lambda parent=None: asked.append(1) or answer[0])
    s = settings({"live_enabled": True})
    told = []
    s.switched.connect(told.append)
    s.always_box.click()
    assert asked == [1] and not s.always_box.isChecked() and told == [] and not s.values()["live_always"]
    answer[0] = True
    s.always_box.click()
    assert told == [{"live_always": True, "live_always_agreed": True}]
    s.always_box.click()
    s.always_box.click()
    assert len(asked) == 2 and s.values()["live_always"]


def test_deciding_itself_asks_once_and_is_said_as_it_is(app, monkeypatch):
    asked, answer, told = [], [False], []
    monkeypatch.setattr(live_ui, "ask_itself", lambda parent=None: asked.append(1) or answer[0])
    s = settings({"live_enabled": True, "live_always": True, "live_always_agreed": True})
    s.switched.connect(told.append)

    def choose(n):
        s.how_box.setCurrentIndex(n)
        s.how_box.activated.emit(n)
    assert s.how_box.currentIndex() == 0 and not s.values()["live_itself"]
    choose(1)
    assert asked == [1] and s.how_box.currentIndex() == 0 and told == []
    answer[0] = True
    choose(1)
    assert told == [{"live_itself": True, "live_itself_agreed": True}] and s.values()["live_itself"] and s.always_note.text() == live_ui.itself_text()
    choose(0)
    choose(1)
    assert len(asked) == 2 and s.always_note.text() == live_ui.itself_text()


def test_the_choice_is_there_only_while_it_listens_all_the_time(app, monkeypatch):
    s = settings({"live_enabled": True})
    assert not s.form.isRowVisible(s.how_box)
    s = settings({"live_enabled": True, "live_always": True, "live_always_agreed": True, "live_itself": True})
    assert s.form.isRowVisible(s.how_box) and s.how_box.currentIndex() == 0       # never agreed to
    monkeypatch.setattr(live_ui.live_around, "able", lambda: False)                # nobody can tell when there is a call
    s._able()
    assert not s.form.isRowVisible(s.how_box) and s.always_note.text() == live_ui.always_text()


def test_it_decides_itself_only_when_that_was_agreed_to(app, live):
    on = dict(live_always=True, live_always_agreed=True, live_itself=True)
    x = live(**on)
    x.apply()
    assert until(app, lambda: x.on and not x._starting) and not x.session.itself
    x.cfg["live_itself_agreed"] = True
    x.apply()
    assert until(app, lambda: x.session.itself and not x._starting) and x.session.always
    x.cfg["live_itself"] = False
    x.apply()
    assert until(app, lambda: not x.session.itself and not x._starting) and x.on


def test_the_sign_says_what_counts(app, live):
    x = live(live_always=True, live_always_agreed=True, live_itself=True, live_itself_agreed=True)
    x.apply()
    assert until(app, lambda: x.on and not x._starting)
    x._look()
    assert x.pill.label.text() == "Listens for commands"
    x.session.call = "zoom"
    x._on_state("listening")
    assert x.pill.label.text() == 'Call: waits for "Brepper"' and x.pill.toolTip().startswith("zoom uses the microphone")
    x.session.call, x.session.sense.able = "", False        # the model is gone
    x._look()
    assert x.pill.label.text() == 'Waits for "Brepper"'
    x.session.on = False


def test_a_small_question_is_silent_and_short(app, live):
    x = live(live_speak=True)
    heard = Heard("Mach den Tab zu.", "command", "Mach den Tab zu.", guessed=True)
    e = Entry(heard, Where(), Deed(True, "Mach den Tab zu?", asks=True, offer=True), serial=1)
    x._on_state("listening")
    x._on_entry(e)
    assert x.speaker.said == [] and [w for _, w in buttons_for(e)] == ["yes", "no"]
    assert x.pill.card.isVisible() and x.pill.what.text() == "Mach den Tab zu?" and "Mach den Tab zu." not in x.pill.words.text()
    assert x.pill.seconds(e) == live_ui.live_session.OFFER_S


def test_what_was_done_without_the_name_can_be_taken_back_with_one_click():
    done = Entry(Heard("Lauter.", "command", "Lauter.", guessed=True), Where(), Deed(True, "Louder", undo), serial=1)
    assert [w for _, w in buttons_for(done)] == ["none"]
    runs = Entry(done.heard, Where(), Deed(True, "", running=True), serial=2)
    assert [w for _, w in buttons_for(runs)] == ["stop", "none"]


def test_the_notes_can_be_seen_and_deleted(app):
    store = live_notes.Store()
    store.add("Rechnung am Freitag.", window="Mail", app="Outlook")
    store.add("Milch kaufen.", page="https://example.org")
    assert "2" in settings({"live_enabled": True}).notes_btn.text()
    d = live_ui.NotesDialog(store=store)
    d.list.item(0).setSelected(True)
    d.delete()
    assert d.list.count() == 1 and [n["text"] for n in store.notes()] == ["Rechnung am Freitag."]
