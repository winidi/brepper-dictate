"""The first start in the main window: the set-up in front of it, the downloads behind it, and what a newcomer hears when
something does not work. Who has a working Brepper sees none of it."""
import json
import threading
import types

import pytest
from PyQt6.QtWidgets import QDialog

import assist_ui
import core
import fetch
import gui
import history
import loads
import local_model
import local_stt
import pie
import polish
import this_pc
import welcome
from test_gui import FakeListener, FakeRecorder, app, wait_for, window  # noqa: F401


@pytest.fixture
def new(window, app, monkeypatch):  # noqa: F811
    """The main window of somebody who has just installed Brepper: hold the key, recognition on this computer."""
    window.there = False
    monkeypatch.setattr(local_stt, "model_installed", lambda model="": window.there)
    monkeypatch.setattr(local_stt, "is_loaded", lambda model="": True, raising=False)
    monkeypatch.setattr(window, "_preload_local_if_needed", lambda: None)
    monkeypatch.setattr(this_pc, "microphone", lambda: this_pc.OK)
    monkeypatch.setattr(this_pc, "graphics", lambda: ("Intel(R) UHD Graphics", 0.1, ""))
    monkeypatch.setattr(gui.wm, "active_window_info", lambda *a, **k: gui.wm.WMInfo(), raising=False)
    window.notes, window.signs, window.shown = [], [], []
    monkeypatch.setattr(core, "notify", lambda text, *a, **kw: window.notes.append(text))
    monkeypatch.setattr(window.assist, "say", lambda text, ok=True, *a: window.signs.append(text))
    monkeypatch.setattr(window.speech_load, "start", lambda: window.shown.append("speech"))
    monkeypatch.setattr(window, "_pie_show", lambda ring, pos=None, title="", centre="": window.shown.append((len(ring), centre)))
    monkeypatch.setattr(window, "_pie_stop", lambda *a, **k: None)
    window.cfg.update(provider="parakeet_local", api_key="", mode="ptt", threshold=1.0, circle_spot=True, first_days=dict(welcome.FIRST_DAYS))
    return window


def in_front(monkeypatch, script):
    """The set-up opens, script(dlg) is what the person does in it, then it closes."""
    met = []

    def run(dlg):
        monkeypatch.setattr(dlg, "isActiveWindow", lambda: True)
        dlg.show()
        met.append(dlg)
        script(dlg)
        dlg.close()
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(gui.theme, "run_modal", run)
    return met


def held(win, seconds=2.0):
    """The hotkey held so long, with something said."""
    win.on_press()
    win.press_time -= seconds
    win.on_release()


# --- the first sentence -------------------------------------------------------------------------------------------------------------------

def test_the_first_sentence_shows_in_the_set_up_and_is_typed_nowhere(new, app, monkeypatch):  # noqa: F811
    new.there = True

    def person(dlg):
        held(new)
        assert wait_for(lambda: dlg.words.text() == "Hallo Welt, das ist ein Test.", app)
        assert dlg.title.text() == gui.tr("It works!")
    assert in_front(monkeypatch, person) == [] and new.open_setup("try") is None
    assert new.shown == [(0, pie.centre_label(new.cfg))]            # no places around it: nothing to pick by accident
    assert new.typed == [] and new.last.toPlainText() == "Hallo Welt, das ist ein Test."
    held(new)                                                       # the set-up is closed: typed as ever, the whole circle
    assert wait_for(lambda: new.typed, app) and new.shown[-1][0] > 1


def test_too_short_is_said_and_no_longer_just_forgotten(new, app, monkeypatch):  # noqa: F811
    new.there = True
    told = []

    def person(dlg):
        held(new, 0.6)
        told.append(dlg.words.text())
    in_front(monkeypatch, person)
    new.open_setup("try")
    assert told == [gui.tr("That was too short. Hold the key as long as you speak.")]
    for _ in range(9):
        held(new, 0.6)
    assert new.signs == [gui.tr("Hold it a little longer")] * welcome.FIRST_DAYS["hold"]         # then they know
    new.cfg["first_days"], new.signs[:] = {}, []
    held(new, 0.6)
    assert new.signs == [] and new.transcribed == []


def test_a_shortcut_is_no_sentence_that_was_too_short(new, app, monkeypatch):  # noqa: F811
    new.there = True

    def person(dlg):
        new.on_press()                      # Ctrl+C
        new.on_other_press()
        new.on_release()
        assert dlg.words.text() == gui.tr("Your words appear here.") and dlg.face.state == "calm"
    in_front(monkeypatch, person)
    new.open_setup("try")
    assert new.signs == []


@pytest.mark.parametrize("secs, peak, mic, says", [
    (0.3, 9000, this_pc.OK, "That was too short. Hold the key as long as you speak."),
    (3.0, 12, this_pc.OK, "I heard nothing. Speak a little louder, or closer to the microphone."),
    (3.0, 0, this_pc.MUTED, None), (3.0, 0, this_pc.BLOCKED, None), (3.0, 0, this_pc.NONE, None),
    (3.0, 9000, this_pc.OK, "I heard you, but understood no words. Say it once more.")])
def test_why_no_word_came_is_a_sentence(new, monkeypatch, secs, peak, mic, says):
    monkeypatch.setattr(this_pc, "microphone", lambda: mic)
    assert new._nothing_heard(secs, peak) == (gui.tr(says) if says else this_pc.microphone_trouble(mic))


def test_who_knows_brepper_keeps_the_measurements(new, app, monkeypatch):  # noqa: F811
    new.there = True
    monkeypatch.setattr(core, "transcribe", lambda *a, **k: "")
    held(new)
    assert wait_for(lambda: new._status[0] == "error", app) and gui.tr("I heard you, but understood no words. Say it once more.")[:60] in new.status_label.text()
    new.cfg["first_days"] = {}
    held(new)
    assert wait_for(lambda: "Nothing transcribed" in new.status_label.text() or "Nichts erkannt" in new.status_label.text(), app)


# --- while the recognition is missing -----------------------------------------------------------------------------------------------------

def test_the_key_before_the_recognition_is_there_says_how_far_it_is(new, app, monkeypatch):  # noqa: F811
    load, opened = new.speech_load, []
    load.state, load.share = loads.LOADING, .42
    monkeypatch.setattr(new, "open_setup", lambda page="all": opened.append(page))
    held(new)
    app.processEvents()
    assert "42 %" in new.notes[0] and opened == [] and not new.recording_active and "API" not in new.status_label.text()
    assert not new.setup_box.isHidden() and "42 %" in new.setup_label.text()
    load.state, load.share = loads.IDLE, None
    held(new)
    app.processEvents()
    assert opened == ["all"]
    new.there = True
    new._on_speech_loaded(True)
    assert new.setup_box.isHidden() and welcome.talk_key(new.cfg) in new.notes[-1]


def test_a_download_that_had_begun_goes_on_at_the_next_start(new, monkeypatch, tmp_path):
    monkeypatch.setattr(local_stt, "model_dir", lambda model="": tmp_path)
    met = in_front(monkeypatch, lambda dlg: None)
    new.first_run()
    (tmp_path / (next(iter(local_stt.MODELS[local_stt.DEFAULT_MODEL]["files"])) + ".part")).write_bytes(b"x")
    new.first_run()
    assert [d.page() for d in met] == ["hello", "try"] and new.shown == ["speech"]


def test_an_existing_user_notices_nothing(window):  # noqa: F811
    assert window.setup_box.isHidden() and window._setup_dlg is None and window.speech_load.state == window.brain_load.state == loads.IDLE
    assert window.cfg["first_days"] == {} and window._hint("hold") is False and "CTRL" in window.info_label.text()
    for page in welcome.PAGES[1:]:
        assert window._trying() is None


def test_the_line_below_the_status_tells_a_newcomer_what_to_do(new):
    new.update_info()
    assert new.info_label.text() == gui.tr("Hold {key} and speak.", key=welcome.key_name("ctrl"))
    new.cfg.update(pc_enabled=True, do_key="ctrl_r")
    new.update_info()
    assert welcome.key_name("ctrl_l") in new.info_label.text() and gui.tr("Hold {key} and say what should happen.", key=welcome.key_name("ctrl_r")) in new.info_label.text()


def test_only_a_new_installation_gets_the_shorter_hold(monkeypatch, tmp_path):
    monkeypatch.setattr(core, "CONFIG_PATH", tmp_path / "config.json")
    assert core.load_config()["threshold"] == 1.0
    (tmp_path / "config.json").write_text(json.dumps({"provider": "groq"}))
    old = core.load_config()
    assert old["threshold"] == core.DEFAULT_CONFIG["threshold"] == 2.0 and old["first_days"] == {}


# --- "Do it" --------------------------------------------------------------------------------------------------------------------------------

def test_the_right_ctrl_is_do_it_and_the_left_one_still_dictates(new, app, monkeypatch):  # noqa: F811
    got, events = {}, []
    monkeypatch.setattr(gui, "_make_listener", lambda on_press, on_release, *a, **kw: got.update(press=on_press, release=on_release) or FakeListener())
    monkeypatch.setattr(gui.pc_place, "touched", lambda *a: None)
    monkeypatch.setitem(core.KEY_MAP, "ctrl", {"LEFT", "RIGHT"})
    monkeypatch.setitem(core.KEY_MAP, "ctrl_r", {"RIGHT"})
    for name in ("hotkey_press", "hotkey_release", "do_key_press", "do_key_release"):
        getattr(new.bridge, name).disconnect()
        getattr(new.bridge, name).connect(lambda *a, n=name: events.append(n))
    new.cfg.update(key="ctrl", do_key="ctrl_r", pc_enabled=True)

    def press(key):
        events.clear()
        got["press"](key)
        got["release"](key)
        app.processEvents()
        return list(events)
    new.restart_listener()
    assert press("RIGHT") == ["do_key_press", "do_key_release"] and press("LEFT") == ["hotkey_press", "hotkey_release"]
    new.cfg.update(pc_enabled=False)
    assert press("RIGHT") == ["hotkey_press", "hotkey_release"]
    new.cfg.update(pc_enabled=True, key="ctrl_r")           # the same key twice: it dictates, as before
    new.restart_listener()
    assert press("RIGHT") == ["hotkey_press", "hotkey_release"]


def test_a_short_command_and_a_long_task_both_show_that_they_worked(new, app, monkeypatch):  # noqa: F811
    new.there = True
    new.cfg.update(pc_enabled=True, do_agreed=True, do_key="ctrl_r")
    titles = []

    def person(dlg):
        new.on_do_key_press()
        new.press_time -= 1             # held long enough, but the recording had not begun yet: a word about it all the same
        new.on_do_key_release()
        assert dlg.do_status.text() == gui.tr("That was too short. Hold the key as long as you speak.")
        new.bridge.did.emit(True, "Calculator is open.")
        titles.append((dlg.title.text(), dlg.do_status.text()))
        dlg.go("brain")
        new.bridge.did.emit(False, "no")            # they went on: nothing is written over the next page
        titles.append(dlg.page())
    in_front(monkeypatch, person)
    new.open_setup("do")
    assert titles == [(gui.tr("It works!"), "Calculator is open."), "brain"]


def ask(new, app, monkeypatch, client):  # noqa: F811
    monkeypatch.setattr(new.assist, "client", lambda *a, **k: client)
    monkeypatch.setattr(new.assist, "keep_steps", lambda *a, **k: None)
    monkeypatch.setattr(new.assist, "speak", lambda *a, **k: None)
    win = new._new_answer_window("pc")
    new._ask(win, "Schreib eine Mail an Erna", "")
    new._ask_thread.join(5)
    app.processEvents()
    app.processEvents()
    return win


class Client:
    response_id = ""

    def __init__(self, fails=None, without=False):
        self.fails, self.without_extension = fails, without

    def stream(self, messages, timeout=None, previous=""):
        if self.fails:
            raise self.fails
        yield "Done."

    def stop(self):
        pass


def test_a_task_without_a_language_model_leads_to_the_page_that_gets_one(new, app, monkeypatch):  # noqa: F811
    opened = []
    monkeypatch.setattr(new, "open_setup", opened.append)
    old = gui.MainWindow._new_answer_window

    def made(self, *a, **k):
        win = old(self, *a, **k)
        win.setup_requested.disconnect()
        win.setup_requested.connect(opened.append)
        return win
    monkeypatch.setattr(gui.MainWindow, "_new_answer_window", made)
    win = ask(new, app, monkeypatch, Client(local_model.NoModel("No local model was found. …")))
    assert win.status.text() == gui.tr("For that Brepper needs a language model, and there is none yet.") and not win.offer_btn.isHidden()
    win.offer_btn.click()
    assert opened == ["brain"]
    win.close()
    new.cfg["first_days"] = {}                              # not new here: one found by itself may only be down
    win = ask(new, app, monkeypatch, Client(local_model.NoModel("No local model answers.")))
    assert win.status.text() == "No local model answers." and not win.offer_btn.isHidden()
    win.close()
    new.cfg["assist_url"] = "http://127.0.0.1:1/v1"         # one is set up, it is only down: that is said, as before
    win = ask(new, app, monkeypatch, Client(local_model.NoModel("The model server does not answer.")))
    assert win.status.text() == "The model server does not answer." and win.offer_btn.isHidden()
    win.close()


def test_a_longer_task_tells_the_set_up_how_it_went(new, app, monkeypatch):  # noqa: F811
    new.there = True
    new.cfg.update(pc_enabled=True, do_agreed=True, do_key="ctrl_r")

    def person(dlg):
        ask(new, app, monkeypatch, Client(RuntimeError("The window is gone."))).close()
        assert dlg.do_status.text() == "The window is gone." and dlg.title.text() == gui.tr("Now say what I should do")
        ask(new, app, monkeypatch, Client()).close()
        assert dlg.do_status.text() == "Done." and dlg.title.text() == gui.tr("It works!")
    met = in_front(monkeypatch, person)
    new.open_setup("do")
    assert len(met) == 1


def test_the_extension_is_offered_when_a_web_page_went_without_it_twice_at_most(new, app, monkeypatch):  # noqa: F811
    def offered(without=True):
        win = ask(new, app, monkeypatch, Client(without=without))
        shown = not win.offer_btn.isHidden()
        win.close()
        return shown
    assert [offered(False), offered(), offered(), offered()] == [False, True, True, False]
    new.cfg["first_days"] = {}
    assert offered() is False


def test_the_window_gets_its_turn_while_names_are_read(monkeypatch):
    """Measured with 55,000 names: 53 stops of more than 0.1 s in 12 s before, none with this."""
    import signal
    import sys
    before, handler = sys.getswitchinterval(), signal.getsignal(signal.SIGINT)

    def no_app(*a):
        raise SystemExit
    monkeypatch.setattr(gui, "QApplication", no_app)
    try:
        with pytest.raises(SystemExit):
            gui.main()
        assert sys.getswitchinterval() < 0.001
    finally:
        sys.setswitchinterval(before)
        signal.signal(signal.SIGINT, handler)


def test_the_first_press_does_not_wait_for_the_agent_to_load(new, monkeypatch):
    import sys
    began = []
    new.cfg.update(pc_enabled=True)
    new.assist.service = new.assist.service or object()
    monkeypatch.delitem(sys.modules, "pc_agent", raising=False)
    monkeypatch.setattr(assist_ui, "threading", types.SimpleNamespace(Thread=lambda **k: types.SimpleNamespace(start=lambda: began.append(k["name"]))))
    new.assist.get_ready(7)
    assert began == ["pc-load"] and "pc_agent" not in sys.modules
    loaded = types.SimpleNamespace(warm=lambda cfg, service, front: began.append(front))
    monkeypatch.setitem(sys.modules, "pc_agent", loaded)
    new.assist.get_ready(7)
    assert began == ["pc-load", 7]


# --- the language model on this computer --------------------------------------------------------------------------------------------------

@pytest.fixture
def card(monkeypatch):
    monkeypatch.setattr(this_pc, "text_model", lambda card=None: ("gemma4-e4b-q4", "cuda"))
    monkeypatch.setattr(polish, "download_all", lambda cfg, *a, **k: None)
    monkeypatch.setattr(polish, "stop_server", lambda: None)
    works, tried = set(), []

    def own(cfg):
        tried.append(cfg["polish_device"])
        assert cfg["polish_enabled"] and cfg["polish_model"] == "gemma4-e4b-q4"
        return types.SimpleNamespace(chat=lambda *a, **k: "ready") if cfg["polish_device"] in works else None
    monkeypatch.setattr(local_model, "_own_polish", own)
    return types.SimpleNamespace(works=works, tried=tried)


def test_the_model_counts_as_there_only_after_it_has_answered(new, app, monkeypatch, card):  # noqa: F811
    monkeypatch.setattr(new, "_start_polish_if_needed", lambda: None)
    said = []
    with pytest.raises(fetch.Trouble) as e:
        new._fetch_brain(said.append, lambda x: None, threading.Event())
    assert card.tried == ["cuda", "vulkan"] and gui.tr("Trying it out …") in said and str(e.value) and not new.cfg["polish_enabled"]
    card.works.add("vulkan")                                # the card's own way does not start, the general one does
    new._fetch_brain(said.append, lambda x: None, threading.Event())
    new._on_brain_loaded(True)
    assert new.cfg["polish_enabled"] and new.cfg["polish_device"] == "vulkan" and new.cfg["assist_where"] == "here"
    assert not pie.centre_writes(new.cfg)                   # what is dictated stays word for word


def test_a_service_chosen_meanwhile_stays(new, monkeypatch, card):
    monkeypatch.setattr(new, "_start_polish_if_needed", lambda: None)
    card.works.add("cuda")
    new._fetch_brain(lambda t: None, lambda x: None, threading.Event())
    new.cfg.update(assist_where="cloud")
    new._on_brain_loaded(True)
    assert new.cfg["assist_where"] == "cloud" and new.cfg["polish_enabled"]


# --- finding it again ---------------------------------------------------------------------------------------------------------------------

def test_the_set_up_is_found_again_in_the_settings(new, app, monkeypatch):  # noqa: F811
    new.there = True
    opened = []
    monkeypatch.setattr(new, "open_setup", lambda page="all": opened.append(page))

    def run(dlg):
        dlg.setup_btn.click()
        return dlg.result()
    monkeypatch.setattr(gui.theme, "run_modal", run)
    new.open_settings()
    app.processEvents()
    assert opened == ["all"]


def test_it_opens_at_the_overview_or_where_nothing_works_yet_at_the_beginning(new, monkeypatch):
    met = in_front(monkeypatch, lambda dlg: None)
    new.open_setup()
    new.there = True
    new.open_setup()
    assert [d.page() for d in met] == ["hello", "all"]


def test_a_new_language_reaches_the_set_up_too(new):
    new.speech_load.state = loads.IDLE
    new._refresh_setup()
    assert new.setup_btn.text() == gui.tr("Setup…") and new.setup_label.text() == gui.tr("Brepper cannot listen yet: the speech recognition is missing.")
