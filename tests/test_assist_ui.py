"""Recall and "Do it" in Brepper's windows: the circle, the settings,
the answer window, the history's tab; with a service made of stand-ins."""
import re
import threading
import time
import types

import pytest
from types import SimpleNamespace

pytest.importorskip("PyQt6")
from PyQt6.QtCore import QPoint, QRect, Qt  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

import answer  # noqa: E402
import assist_ui  # noqa: E402
import bot  # noqa: E402
import cards  # noqa: E402
import conversations  # noqa: E402
import core  # noqa: E402
import do_settings  # noqa: E402
import gui  # noqa: E402
import i18n  # noqa: E402
import local_model  # noqa: E402
import pc_open  # noqa: E402
import pie  # noqa: E402
from test_gui import app, window  # noqa: E402,F401

NOW = time.time() * 1000
HIT = {"title": "Balkonkraftwerk anmelden", "host": "heise.de", "time": NOW - 60000, "quote": "Seit Mai 2024 genügt die "
       "Anmeldung im Register.", "url": "https://www.heise.de/x", "link": "", "lines": [], "block": 7, "page": 3,
       "typed": False, "category": "", "visits": 1}


class Store:
    def __init__(self):
        self.forgot, self.asked = [], []

    def search(self, q, limit=30, host="", **kw):
        self.asked.append((q, host))
        return {"hits": [dict(HIT, page_url=HIT["url"])] if "anmeld" in q else []}

    def places(self, host="", limit=200, **kw):
        return {"visits": [{"url": "https://a.example/1", "title": "Eins", "host": "a.example", "first_at": NOW, "page": 1},
                           {"url": "https://b.example/2", "title": "", "host": "b.example", "first_at": NOW, "page": 2}]}

    def page_text(self, page, at="", max_chars=1):
        return "oben\n" * 60 + HIT["quote"] + "\n" + "unten\n" * 60

    def damaged(self):
        return []

    def notes(self, *a, **kw):
        return []

    def note_counts(self):
        return {}

    def count_notes(self, **kw):
        return 0

    def forget(self, **kw):
        self.forgot.append(kw)
        return 1


class Service:
    def __init__(self, cfg):
        self.applied, self.stopped, self.on_change = [], False, None
        self.store, self.bridge = Store(), types.SimpleNamespace(connected=lambda: True)

    def apply(self, cfg):
        self.applied.append({k: cfg.get(k) for k in ("recall_enabled", "recall_paused", "pc_enabled")})

    def stop(self):
        self.stopped = True

    def status(self):
        return {"running": True, "connected": True, "browser": "Brave", "pages": 2, "blocks": 1234, "bytes": 5e6, "last_batch_at": NOW}


@pytest.fixture
def service(monkeypatch):
    made = []

    def make(cfg):
        made.append(Service(cfg))
        return made[-1]
    monkeypatch.setitem(__import__("sys").modules, "assist_service",
                        types.SimpleNamespace(AssistService=make, extension_dir=lambda: r"C:\ext"))
    monkeypatch.setattr(pc_open, "warm", lambda: None)
    return made


def spin(until, seconds=3.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QApplication.processEvents()
        if until():
            return True
        time.sleep(0.01)
    return False


def close_answers(w):
    for a in list(w._answers):
        a.close()
    spin(lambda: False, 0.05)


# --- off by default ----------------------------------------------------------------

def test_both_are_off_and_nothing_starts(window, service):
    assert not core.DEFAULT_CONFIG["recall_enabled"] and not core.DEFAULT_CONFIG["pc_enabled"]
    assert window.assist.service is None and not service
    window.assist.apply(wait=True)
    assert not service


def test_a_new_circle_has_neither_and_the_editor_offers_both(app):
    cfg = dict(core.DEFAULT_CONFIG)
    assert not set(pie.ASSIST_IDS) & set(pie.slot_ids(cfg))
    entries = {e["id"]: e for e in pie.catalog(cfg)}
    assert all(entries[i]["setup"] for i in pie.ASSIST_IDS)


def test_a_place_stays_empty_until_the_part_is_switched_on(app):
    cfg = dict(core.DEFAULT_CONFIG, pie_count=4, pie_slots=[pie.RECALL_ID, pie.PC_ID, "", ""])
    assert pie.ring(cfg) == [None] * 4
    cfg["pc_enabled"] = True
    assert [e and e["id"] for e in pie.ring(cfg)] == [None, pie.PC_ID, None, None]


def test_the_circle_offers_them_without_written_text_and_without_a_bot(window):
    window.cfg.update(recall_enabled=True, polish_enabled=False)
    assert window._usable(pie.assist_entry(window.cfg, pie.RECALL_ID))["id"] == pie.RECALL_ID


# --- the settings ------------------------------------------------------------------

@pytest.fixture
def no_model(monkeypatch):
    monkeypatch.setattr(assist_ui.AssistPage, "check_model", lambda self: None)


def test_switching_on_counts_at_once_and_starts_the_service(window, service, no_model):
    dlg = gui.SettingsDialog(window.cfg, window)
    dlg.assist_switched.connect(window._on_assist_switched)
    dlg.assist_page.recall_box.click()
    assert window.cfg["recall_enabled"] is True
    assert spin(lambda: service and service[0].applied and service[0].applied[-1]["recall_enabled"])
    assert dlg.values()["recall_enabled"] is True and dlg.values()["pc_enabled"] is False
    # The circle's editor no longer shows the entry as waiting.
    assert not pie.assist_entry(dlg.pl_ring.cfg, pie.RECALL_ID).get("setup")
    dlg.assist_page.pause_btn.click()
    assert spin(lambda: service[0].applied[-1]["recall_paused"])
    dlg.assist_page.recall_box.click()
    assert spin(lambda: not service[0].applied[-1]["recall_enabled"])


def test_the_page_saves_what_it_shows(app, no_model):
    cfg = dict(core.DEFAULT_CONFIG, recall_days=90, recall_typed=False, pc_ask="always", pc_on_touch="stop", assist_url="http://a/v1",
               recall_blocklist=["x.example"], recall_categories={"mail": False})
    dlg = gui.SettingsDialog(cfg)
    v = dlg.values()
    for key in (k for k in core.DEFAULT_CONFIG if k.startswith(("recall_", "pc_", "assist_")) and k != "assist_port"):
        assert v[key] == cfg[key], key


@pytest.mark.parametrize("windows", [True, False])
def test_what_a_touch_does_is_a_choice_where_a_task_can_go_on_behind(app, no_model, monkeypatch, windows):
    monkeypatch.setattr(assist_ui.pc_place, "WINDOWS", windows)
    page = gui.SettingsDialog(dict(core.DEFAULT_CONFIG, pc_enabled=True)).assist_page
    page.refresh()
    assert page.form.isRowVisible(page.touch_box) is windows and page.touch_box.currentData() == "go_on"
    page = gui.SettingsDialog(dict(core.DEFAULT_CONFIG, pc_enabled=False)).assist_page
    page.refresh()
    assert not page.form.isRowVisible(page.touch_box)


def test_a_pause_for_a_time_is_said_with_its_end():
    text, colour = assist_ui.status_line({}, {"connected": True, "paused_until": time.mktime((2026, 12, 23, 15, 40, 0, 0, 0, -1)) * 1000})
    assert "15:40" in text and colour == assist_ui.theme.WARN


def test_the_guide_shows_only_while_no_extension_is_connected(window, service, no_model):
    window.cfg.update(recall_enabled=True)
    window.assist.apply(wait=True)
    dlg = gui.SettingsDialog(window.cfg, window)
    page = dlg.assist_page
    page.refresh()
    assert not page.form.isRowVisible(page.extension_row)
    assert "Brave" in page.status.text() and "1,234" in page.status.text()
    assert "Connected: Brave." in page.extension_state.text()
    page.extension_state.linkActivated.emit("again")         # another browser: the steps once more
    assert page.form.isRowVisible(page.extension_row)
    page.extension_state.linkActivated.emit("again")
    assert not page.form.isRowVisible(page.extension_row)
    service[0].status = lambda: {"running": True}
    page.refresh()
    assert page.form.isRowVisible(page.extension_row) and "ext</code>" in page.steps.text()
    service[0].status = lambda: {"error": "Port 28791 is taken."}
    page.refresh()
    assert page.status.text() == "Port 28791 is taken."


def test_one_click_puts_it_on_the_circle(window, service, no_model, monkeypatch):
    window.cfg.update(pc_enabled=True, pie_count=4, pie_slots=[pie.CLEAN_ID, "", "", ""])
    dlg = gui.SettingsDialog(window.cfg, window)
    page = dlg.assist_page
    page.refresh()
    assert page.form.isRowVisible(page.pc_offer) and not page.form.isRowVisible(page.recall_offer)
    asked = []
    monkeypatch.setattr(gui.SpotPlaceDialog, "open", lambda self: asked.append(self))
    page.wants_place.emit(pie.PC_ID)
    assert "Do it" in asked[0].windowTitle()
    asked[0].accept()
    assert dlg.pl_ring.placed(pie.PC_ID)
    assert not page.form.isRowVisible(page.pc_offer)


def test_do_it_is_switched_on_only_after_one_yes(window, service, no_model, monkeypatch):
    asked, answers = [], [False, True]
    monkeypatch.setattr(do_settings, "ask_consent", lambda parent: asked.append(1) or answers.pop(0))
    dlg = gui.SettingsDialog(window.cfg, window)
    dlg.assist_switched.connect(window._on_assist_switched)
    box = dlg.assist_page.pc_box
    box.click()
    assert asked == [1] and not box.isChecked() and not window.cfg["pc_enabled"]        # said no: it stays off
    box.click()
    assert box.isChecked() and window.cfg["pc_enabled"] and window.cfg["do_agreed"]
    box.click()
    box.click()
    assert len(asked) == 2 and window.cfg["pc_enabled"]                                 # agreed once: no question again


def test_the_page_shows_no_more_than_what_is_switched_on(app, no_model):
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG))
    page = dlg.assist_page
    shown = page.form.isRowVisible
    assert not any(shown(w) for w in (*page._recall_rows, *page._pc_rows, page.extension_state, page.extension_row))
    assert not page.fold.body.isVisibleTo(page.fold) and not any(shown(w) for w in page.think._every)
    page._switch(pc_enabled=True)
    assert shown(page.think.status.parentWidget()) and not shown(page.think.url_edit)
    assert all(shown(w) for w in page._pc_rows) and not any(shown(w) for w in page._recall_rows)
    assert not shown(page.facts_box)                         # no bot to ask
    page.fold.head.click()
    assert page.fold.body.isVisibleTo(page.fold)


def test_do_it_says_how_it_stands_with_and_without_a_model(app, no_model):
    page = gui.SettingsDialog(dict(core.DEFAULT_CONFIG, pc_enabled=True)).assist_page
    page.think._on_checked(page.think._serial, "no server", False)
    assert "short commands" in page.pc_state.text() and "Where does the thinking happen?" in page.pc_state.text()
    page.think._on_checked(page.think._serial, "qwen answers", True)
    assert page.pc_state.text() == "Ready."


@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize("linux", [False, True])
def test_nothing_on_the_page_is_wider_than_the_dialog_can_be(app, no_model, monkeypatch, language, linux):
    """860 px: a small laptop at 150 %. The page never scrolls sideways, so what is wider would be cut off."""
    monkeypatch.setattr(core, "IS_LINUX", linux)
    monkeypatch.setattr(assist_ui, "extension_folder", lambda a: r"C:\Users\Somebody-With-A-Long-Name\AppData\Local\Dictate\browser-extension")
    i18n.set_language(language)
    try:
        dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG, recall_enabled=True, pc_enabled=True, do_ask_bot=True))
        page = dlg.assist_page
        page.fold.head.click()
        page.think.where_btns["cloud"].setChecked(True)
        page._on_model(False)
        page.refresh()
        dlg.resize(860, 700)
        dlg.show()
        dlg.tabs.setCurrentIndex(dlg.TAB_ASSIST)
        spin(lambda: False, 0.05)
        area = dlg.tabs.widget(dlg.TAB_ASSIST)
        assert page.minimumSizeHint().width() <= area.viewport().width()
        dlg.close()
    finally:
        i18n.set_language("en")


def test_sites_never_read_are_kept_as_host_names():
    assert assist_ui.clean_sites("https://www.Example.com/a?b\n\n bank.de , bank.de\nsub.x.org") == [
        "example.com", "bank.de", "sub.x.org"]


def test_kinds_keep_only_what_differs_from_the_extension(app, monkeypatch):
    monkeypatch.setattr(assist_ui, "kinds", lambda: {"mail": ("Mail", True), "bank": ("Bank", False)})
    dlg = assist_ui.KindsDialog({"bank": True}, ["a.example"])
    assert dlg.categories() == {"bank": True} and dlg.blocklist() == ["a.example"]
    assert dlg.typed_box.isChecked() and dlg.secret_box.isChecked()
    dlg.boxes["mail"][0].setChecked(False)
    dlg.boxes["bank"][0].setChecked(False)
    assert dlg.categories() == {"mail": False}


# --- from the circle to the answer --------------------------------------------------

class Client:
    """Stands in for RecallClient and PcClient."""
    response_id, session_id, session_profile, model = "r1", "", "", "qwen"

    def __init__(self, pieces, seen=None):
        self.pieces, self.stopped, self.answers = pieces, threading.Event(), []
        self.seen = seen if seen is not None else []

    def stream(self, messages, timeout=None, previous=""):
        self.seen.append((messages, previous))
        for p in self.pieces:
            if p == "wait":
                self.stopped.wait(5)
                raise local_model.Stopped()
            if isinstance(p, Exception):
                raise p
            yield p

    def cancel(self):
        self.stopped.set()

    def answer_approval(self, fields, choice):
        self.answers.append((fields, choice))
        return True


def test_said_on_recall_the_answer_window_shows_the_hits(window, service, monkeypatch):
    window.cfg.update(recall_enabled=True)
    client = Client([bot.Progress("Suche"), "Das stand bei heise.", bot.Cards([
        {"type": "recall_found", "uid": "u", "hits": [dict(HIT)]}])])
    monkeypatch.setattr(window.assist, "client", lambda backend, front=None, win=None: client)
    shown, read = [], []
    monkeypatch.setattr(window.assist, "show_place", lambda w, hit: shown.append(hit))
    window._use_words("Wo stand das mit der Anmeldung?", 1.0, ("", ""), pie.assist_entry(window.cfg, pie.RECALL_ID))
    assert spin(lambda: window._answers and window._answers[0]._state == "done")
    win = window._answers[0]
    assert win.backend == "recall" and "heise" in win.text() and not win.can_stop
    assert client.seen[0][0][-1]["content"] == "Wo stand das mit der Anmeldung?"
    text = win.view.toPlainText()
    assert "Balkonkraftwerk anmelden" in text and "Seit Mai 2024" in text and "Show the place" in text
    win._on_link(answer.QUrl("brepper:show/0"))
    assert shown[0]["block"] == 7
    win.read_requested.connect(read.append)
    monkeypatch.setattr(window.assist, "read_here", lambda hit: None)
    win._on_link(answer.QUrl("brepper:read/0"))
    assert read[0]["page"] == 3
    # Kept like any conversation; the title leads to the page, the buttons are gone.
    assert spin(lambda: conversations.load(window.cfg))         # written by a thread of its own
    entry = conversations.load(window.cfg)[0]
    assert entry["backend"] == "recall" and "(https://www.heise.de/x)" in entry["text"]
    assert "brepper:" not in entry["text"]
    close_answers(window)


def test_an_instant_command_opens_no_window(window, service, monkeypatch):
    window.cfg.update(pc_enabled=True)
    said = []
    monkeypatch.setattr(window.assist, "instant", lambda text, front=None: types.SimpleNamespace(ok=True, text="Lauter"))
    monkeypatch.setattr(window.assist, "say", lambda text, ok=True, picture=None, tells=False: said.append((text, ok)))
    window._use_words("lauter", 1.0, ("", ""), pie.assist_entry(window.cfg, pie.PC_ID))
    spin(lambda: False, 0.1)
    assert said == [("Lauter", True)] and not window._answers


def test_undo_right_after_a_command_takes_that_one_back(window, service, monkeypatch):
    import pc_agent
    window.cfg.update(pc_enabled=True)
    window.assist.apply(wait=True)
    back = []
    result = types.SimpleNamespace(ok=True, text="Louder", ask="", go=None, choices=(),
                                   undo=lambda: back.append(1) or types.SimpleNamespace(ok=True, text="As before"))
    monkeypatch.setattr(pc_agent, "instant", lambda cfg, service, text, front: result)
    window.assist.done(window.assist.instant("lauter"))
    assert window.assist.instant("mach das rückgängig").text == "As before" and back == [1]
    assert window.assist.instant("rückgängig") is result                # once; then it is ctrl+z in the program again
    window.assist.done(result)
    monkeypatch.setattr(assist_ui, "UNDO_S", 0)
    assert window.assist.instant("rückgängig") is result and back == [1]


def test_a_command_that_takes_long_says_so(window, service, monkeypatch):
    import pc_agent
    window.cfg.update(pc_enabled=True)
    window.assist.apply(wait=True)
    said = []
    monkeypatch.setattr(window.assist, "say", lambda text, ok=True, picture=None, tells=False: said.append(text))
    monkeypatch.setattr(assist_ui, "SLOW_S", 0.02)
    monkeypatch.setattr(pc_agent, "instant", lambda cfg, service, text, front: None)
    window.assist.instant("lauter")
    monkeypatch.setattr(pc_agent, "instant", lambda cfg, service, text, front: time.sleep(0.2))
    window.assist.instant("öffne Word")
    assert said == ["One moment …"]


def test_the_pixels_of_a_scaled_second_screen():
    def screen(x, y, w, h, ratio):
        return types.SimpleNamespace(geometry=lambda: QRect(x, y, w, h), devicePixelRatio=lambda: ratio)
    screens = [screen(0, 0, 1280, 720, 2.0), screen(2560, 0, 1280, 720, 1.5)]
    assert assist_ui.logical_rect((200, 100, 400, 200), screens) == (100, 50, 200, 100)
    assert assist_ui.logical_rect((2860, 150, 3160, 300), screens) == (2760, 100, 2960, 200)


def test_several_that_fit_are_offered_and_the_one_picked_is_done(window, service, monkeypatch):
    window.cfg.update(pc_enabled=True)
    said, did = [], []
    asks = types.SimpleNamespace(ok=False, text="Close it anyway?", ask="Close it anyway?", choices=(),
                                 go=lambda: did.append("closed") or types.SimpleNamespace(ok=True, text="Closed"))
    choices = tuple(types.SimpleNamespace(name=n, detail="<b>C:/x</b>", go=lambda n=n: did.append(n) or asks) for n in ("A & B", "C"))
    monkeypatch.setattr(window.assist, "instant", lambda text, front=None: types.SimpleNamespace(
        ok=False, text="Several things fit", ask="", go=None, choices=choices))
    monkeypatch.setattr(window.assist, "say", lambda text, ok=True, picture=None, tells=False: said.append((text, ok)))
    window._use_words("schließ das", 1.0, ("", ""), pie.assist_entry(window.cfg, pie.PC_ID))
    assert spin(lambda: window.assist._choose is not None and window.assist._choose.isVisible())
    box = window.assist._choose
    assert box.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus
    assert [b.text() for b in box.buttons] == ["A && B · <b>C:/x</b>", "C · <b>C:/x</b>", "None of these"]
    box.buttons[1].click()                              # what was picked asks something itself
    assert spin(lambda: did == ["C"] and box.isVisible() and [b.text() for b in box.buttons] == ["Yes", "No"])
    box.buttons[0].click()
    assert spin(lambda: said == [("Closed", True)]) and did == ["C", "closed"] and not box.isVisible()
    window.assist.done(asks)
    assert spin(lambda: box.isVisible())
    box.buttons[-1].click()
    spin(lambda: False, 0.05)
    assert did == ["C", "closed"] and not box.isVisible() and not window._answers


def test_a_task_opens_a_quiet_window_that_can_be_stopped(window, service, monkeypatch):
    window.cfg.update(pc_enabled=True)
    client = Client([bot.Progress("Öffne den Editor"), "wait"])
    monkeypatch.setattr(window.assist, "instant", lambda text, front=None: None)
    monkeypatch.setattr(window.assist, "client", lambda backend, front=None, win=None: client)
    window._use_words("schreib eine Liste", 1.0, ("", ""), pie.assist_entry(window.cfg, pie.PC_ID))
    assert spin(lambda: window._answers and window._answers[0]._steps == 1)
    win = window._answers[0]
    assert win.quiet and win.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    assert not win.stop_btn.isHidden()
    win.stop_btn.click()
    assert spin(lambda: win._state == "done")
    assert win.text() == "Stopped." and win.stop_btn.isHidden()
    close_answers(window)


def test_a_question_back_is_in_plain_words_and_the_answer_reaches_the_client(window, service, monkeypatch):
    window.cfg.update(pc_enabled=True)
    ask = bot.Approval("Click “Send” in Mail", "It cannot be taken back.", "run", "q1")
    ask.title = "Send this message?"
    client = Client([ask, "wait"])
    monkeypatch.setattr(window.assist, "client", lambda backend, front=None, win=None: client)
    window.on_ask_bot("Schick das ab", "", False, "pc")
    assert spin(lambda: window._answers[0]._actions)
    win = window._answers[0]
    text = win.view.toPlainText()
    assert "Send this message?" in text and "Click “Send” in Mail" in text and "Hermes" not in text
    assert "Hermes" not in win.status.text()
    win._on_link(answer.QUrl("brepper:say/1"))
    assert spin(lambda: client.answers) and client.answers[0][1] == "deny"
    close_answers(window)


def test_a_follow_up_stays_with_its_own_kind(window, service, monkeypatch):
    window.cfg.update(recall_enabled=True, pc_enabled=True)
    seen = []
    monkeypatch.setattr(window.assist, "client", lambda backend, front=None, win=None: Client([backend], seen))
    window.on_ask_bot("Wo stand das?", "", False, "recall")
    first = window._answers[0]
    assert spin(lambda: first._state == "done" and not first.streaming)
    window._answer_target = first
    window.on_ask_bot("Und das andere?", "", False, "recall")
    assert spin(lambda: len(seen) == 2 and not first.streaming)
    assert len(window._answers) == 1 and seen[1][1] == "r1" and len(seen[1][0]) >= 3
    window._answer_target = first
    window.on_ask_bot("Öffne den Rechner", "", False, "pc")
    assert first.gone and [w.backend for w in window._answers] == ["pc"]          # the answered one makes room
    close_answers(window)


def test_answered_windows_make_room_unless_somebody_holds_on_to_them(window, service, monkeypatch):
    window.cfg.update(pc_enabled=True)
    monkeypatch.setattr(window.assist, "client", lambda backend, front=None, win=None: Client([backend], []))

    def say(words):
        window.on_ask_bot(words, "", False, "pc")
        win = window._answers[-1]
        assert spin(lambda: win._state == "done" and not win.streaming)
        return win
    first = say("Wie hoch ist der Eiffelturm?")
    second = say("Wie viele Einwohner hat Lissabon?")
    assert first.gone and window._answers == [second]
    second.kept = True                              # dragged aside
    third = say("Was ist Skonto?")
    third.input.setPlainText("Und auf")              # they are writing there
    fourth = say("Was ist ein Komma?")
    assert window._answers == [second, third, fourth]
    fourth.streaming, fourth._state = True, "streaming"     # still at work
    say("Was ist ein Punkt?")
    assert not fourth.gone and len(window._answers) == 4
    fourth.streaming, fourth._state = False, "done"
    close_answers(window)


def test_the_answer_to_a_question_of_do_it_goes_to_its_window(window, service, monkeypatch):
    """They look at the page and not at the answer: another window has the focus when they say it."""
    window.cfg.update(pc_enabled=True)
    seen, asked = [], []

    def client(backend, front=None, win=None):
        c = Client([backend], seen)
        c.outcome = asked.pop(0)
        return c
    monkeypatch.setattr(window.assist, "client", client)

    def say(words, outcome="done"):
        n = len(seen)
        asked.append(outcome)
        window.on_ask_bot(words, "", False, "pc")
        assert spin(lambda: len(seen) == n + 1 and not any(w.streaming for w in window._answers))
    say("Nimm die vom Spiegel", "asked")
    first = window._answers[0]
    window._press_wid = 4711
    say("Ich mach die erste, bitte")
    assert len(window._answers) == 1 and seen[1][1] == "r1" and first.front == 4711
    say("Öffne den Ordner Bilder")                                  # answered: this is a task of its own
    assert first.gone and len(window._answers) == 1
    second = window._answers[0]
    say("Und jetzt den Ordner Musik")                               # goes on with that one
    assert window._answers == [second] and len(seen[3][0]) >= 3
    window._answers[-1].answered_at -= gui.GOES_ON_S + 1            # long ago
    say("Und jetzt den Ordner Musik")
    assert second.gone and len(window._answers) == 1
    close_answers(window)


def test_do_it_opens_what_recall_just_showed(window, service, monkeypatch):
    import recall_agent
    window.cfg.update(recall_enabled=True, pc_enabled=True)
    seen, backends = [], []
    monkeypatch.setattr(window.assist, "client", lambda backend, front=None, win=None: (backends.append(backend), Client([backend], seen))[1])
    monkeypatch.setattr(recall_agent, "_known", lambda key: SimpleNamespace(shown=[{}, {}, {}]))
    window.on_ask_bot("Wo stand das mit den Bienen?", "", False, "recall")
    assert spin(lambda: len(seen) == 1 and not window._answers[0].streaming)
    window.on_ask_bot("Öffne die zweite", "", False, "pc")
    assert spin(lambda: len(seen) == 2 and not window._answers[0].streaming)
    assert len(window._answers) == 1 and backends == ["recall", "recall"]
    window.on_ask_bot("Schreib Petra eine Mail", "", False, "pc")
    assert spin(lambda: len(seen) == 3 and not window._answers[-1].streaming)
    assert len(window._answers) == 1 and backends[-1] == "pc"
    close_answers(window)


@pytest.mark.parametrize("error, shown", [
    (local_model.NoModel("No local model answers."), "No local model answers."),
    (__import__("requests").ConnectionError("Max retries"), "The local model stopped answering"),
    (KeyError("x"), "That did not work")])
def test_a_failure_is_a_sentence(window, service, monkeypatch, error, shown):
    window.cfg.update(recall_enabled=True)
    monkeypatch.setattr(window.assist, "client", lambda *a, **kw: Client([error]))
    window.on_ask_bot("Wo?", "", False, "recall")
    assert spin(lambda: window._answers[0]._state == "error")
    assert shown in window._answers[0].status.text()
    close_answers(window)


def test_the_log_says_where_a_failure_was_and_nothing_of_its_words(window, service, monkeypatch, caplog):
    class Broken(Client):
        def stream(self, messages, previous="", **kw):
            yield "Einen Moment"
            raise AttributeError("Oliver Falk, Kontonummer 4711")
    window.cfg.update(recall_enabled=True)
    monkeypatch.setattr(window.assist, "client", lambda *a, **kw: Broken([]))
    caplog.set_level("INFO", logger=core.log.name)
    window.on_ask_bot("Wo?", "", False, "recall")
    assert spin(lambda: window._answers[0]._state == "error")
    line = next(r.getMessage() for r in caplog.records if "failed: AttributeError" in r.getMessage())
    assert re.search(r"gui\.py:\d+ > test_assist_ui\.py:\d+$", line) and "Falk" not in caplog.text and "4711" not in caplog.text
    close_answers(window)


def test_switched_off_meanwhile_the_conversation_says_so(window, service):
    with pytest.raises(RuntimeError, match="switched off"):
        window.assist.client("recall")


def test_the_words_of_a_question_are_not_kept_by_the_workstation(window, monkeypatch):
    # stop_and_transcribe_worker passes may_keep on; a place for marked text it is not either.
    window.cfg.update(polish_enabled=True, recall_enabled=True)
    assert window._for_marked(pie.assist_entry(window.cfg, pie.RECALL_ID)) is False


# --- showing the place --------------------------------------------------------------

@pytest.mark.parametrize("how, ok", [("exact", True), ("close", True), ("blocked", True), ("opened", True), ("failed", False)])
def test_what_became_of_it_is_said_in_the_words_of_recall_show(how, ok):
    assert assist_ui.shown_text(types.SimpleNamespace(how=how, url="", text="So it went.")) == ("So it went.", ok)


def test_a_text_that_is_gone_points_to_reading_here_and_a_missing_extension_is_named():
    text, ok = assist_ui.shown_text(types.SimpleNamespace(how="gone", url="", text="…"))
    assert "Read here" in text and ok
    text, ok = assist_ui.shown_text(types.SimpleNamespace(how="opened", url="", text=""), connected=False)
    assert text.startswith("The page is open") and "extension" in text and ok
    text, ok = assist_ui.shown_text(types.SimpleNamespace(how="failed", url="", text=""))
    assert text and not ok


def test_showing_moves_the_window_into_the_corner(window, service, monkeypatch):
    window.cfg.update(recall_enabled=True)
    window.assist.apply(wait=True)
    got = []
    monkeypatch.setitem(__import__("sys").modules, "recall_show", types.SimpleNamespace(
        show=lambda hit, bridge: got.append((hit, bridge)) or types.SimpleNamespace(how="exact", url="", text="It is marked.")))
    win = answer.AnswerWindow()
    win.show_at(QPoint(10, 10), "Wo?")
    window.assist.show_place(win, dict(HIT))
    assert spin(lambda: "is marked" in win.status.text())
    assert got[0][1] is service[0].bridge
    g = win.screen().availableGeometry()
    assert win.geometry().right() >= g.right() - 2 and win.geometry().bottom() >= g.bottom() - 2
    win.close()


def test_the_window_leaves_the_spot_that_must_be_clicked(window):
    win = answer.AnswerWindow()
    win.quiet = True
    win.show_at(QPoint(10, 10), "Klick")
    g = win.geometry()
    window.assist._on_covered(win, (g.left() + 5, g.top() + 5, 45, 25))       # x, y, width, height
    after = win.geometry()
    assert not after.contains(g.left() + 20, g.top() + 15)
    win.close()


def test_the_page_as_it_was_read_marks_the_passage(app):
    w = assist_ui.PageText(types.SimpleNamespace(), Store(), dict(HIT))
    w.show()
    assert spin(lambda: w.view.extraSelections())
    assert w.view.extraSelections()[0].cursor.selectedText() == HIT["quote"]
    w.close()


# --- the card ----------------------------------------------------------------------

def test_the_card_without_a_window_has_no_buttons_and_page_text_cannot_make_links(app):
    md = cards.to_markdown([{"type": "recall_found", "hits": [
        dict(HIT, title="[x](https://evil.example)", quote="**fett** [klick](brepper:say/0) <b>")]}])
    from PyQt6.QtGui import QTextDocument
    doc = QTextDocument()
    doc.setMarkdown(md)
    assert "Show the place" not in md and "brepper:say/0" in doc.toPlainText()
    links, block = [], doc.begin()
    while block.isValid():
        it = block.begin()
        while not it.atEnd():
            links.append(it.fragment().charFormat().anchorHref())
            it += 1
        block = block.next()
    assert not any(x.startswith("brepper:") for x in links)


@pytest.mark.parametrize("ago_days, starts", [(0, "today"), (1, "yesterday")])
def test_when_is_said_as_people_say_it(ago_days, starts):
    import datetime as dt
    now = dt.datetime(2026, 12, 22, 15, 0)
    assert cards.when((now - dt.timedelta(days=ago_days)).timestamp() * 1000, now).startswith(starts)
    assert cards.when(None) == "" and cards.when("x") == ""
    assert cards.when(dt.datetime(2025, 3, 1, 9).timestamp() * 1000, now) == "01.03.2025"


# --- the history's tab --------------------------------------------------------------

def test_the_history_shows_searches_and_deletes(window, service, monkeypatch):
    window.cfg.update(recall_enabled=True)
    window.assist.apply(wait=True)
    window.open_history("recall")
    page = window._history_win.recall_page
    store = service[0].store
    assert spin(lambda: len(page.rows) == 2)
    assert [r.get("day") or r["title"] for r in page.model.items] == ["Today", "Eins", "https://b.example/2"]
    assert page.current()["title"] == "Eins" and spin(lambda: "unten" in page.view.toPlainText())
    page.search.setText("anmeldung")
    assert spin(lambda: len(page.rows) == 1)
    assert "Seit Mai 2024" in page.rows[0]["line"] and "day" not in page.model.items[0]
    assert spin(lambda: page.view.extraSelections())      # the passage is lit up in the text beside it
    page._forget("page")
    assert spin(lambda: store.forgot) and store.forgot[0]["page"] == 3
    monkeypatch.setattr(assist_ui.theme, "ask", lambda *a, **kw: assist_ui.QMessageBox.StandardButton.No)
    page._forget("everything")
    spin(lambda: False, 0.1)
    assert len(store.forgot) == 1                    # asked, and answered No
    monkeypatch.setattr(assist_ui.theme, "ask", lambda *a, **kw: assist_ui.QMessageBox.StandardButton.Yes)
    conversations.save(window.cfg, {"id": "a", "backend": "recall", "updated": "2026-12-22T10:00:00"})
    conversations.save(window.cfg, {"id": "b", "backend": "bot", "updated": "2026-12-22T10:00:00"})
    page._forget("everything")
    assert spin(lambda: len(store.forgot) == 2) and store.forgot[1] == {"everything": True}
    assert spin(lambda: [e["id"] for e in conversations.load(dict(window.cfg, history_days=-1))] == ["b"])
    window._history_win.close()


def test_a_site_among_the_words_a_chip_and_an_empty_list(window, service):
    window.cfg.update(recall_enabled=True)
    window.assist.apply(wait=True)
    window.open_history("recall")
    page, store = window._history_win.recall_page, service[0].store
    assert spin(lambda: len(page.rows) == 2)
    page.search.setText("Anmeldung www.heise.de")
    assert spin(lambda: store.asked and store.asked[-1] == ("Anmeldung", "heise.de"))
    page.search.setText("gibtesnicht")
    assert spin(lambda: page.stack.currentWidget() is page.empty) and page.empty.title.text() == "Nothing found"
    page.search.clear()
    assert spin(lambda: len(page.rows) == 2)
    page.only_site("a.example")
    assert not page.site_chip.isHidden() and page._asked()[1] == "a.example"
    page.site_chip.click()
    assert page.site_chip.isHidden() and page._asked() == ("", "", None)
    page.spans.button(1).click()
    assert page._asked()[2] is not None
    window._history_win.close()


def test_the_searched_words_are_found_in_a_passage():
    import recall_ui
    text = "Vorweg viele Worte, die niemand gesucht hat und die nur Platz brauchen, dann die Dämmung der Wände aus Holz."
    shown = recall_ui.about(text, "Dämmungen Wand")
    assert shown.startswith("… ") and [shown[s:s + n] for s, n in recall_ui.marks(shown, "Dämmungen Wand")] == ["Dämmung"]
    assert recall_ui.about("Kurz und gut.", "nichts") == "Kurz und gut."
    assert recall_ui.how_long(20000) == "" and recall_ui.how_long(12 * 60000) == "12 min" and recall_ui.how_long(3 * 3600000) == "3 h"


def test_a_damaged_copy_goes_only_when_the_person_says_so(window, service, monkeypatch):
    window.cfg.update(recall_enabled=True)
    window.assist.apply(wait=True)
    window.open_history("recall")
    page, store = window._history_win.recall_page, service[0].store
    assert spin(lambda: len(page.rows) == 2)
    monkeypatch.setattr(store, "damaged", lambda: ["C:/x/recall.sqlite.damaged-1"])
    asked = []
    for answered, damaged in ((assist_ui.QMessageBox.StandardButton.No, None), (assist_ui.QMessageBox.StandardButton.Yes, True)):
        monkeypatch.setattr(assist_ui.theme, "ask", lambda *a, answered=answered, **kw: asked.append(a[2]) or answered)
        n = len(store.forgot)
        page._forget("hour")
        assert spin(lambda: len(store.forgot) > n) and store.forgot[-1].get("damaged") is damaged
        assert spin(lambda: page.delete_btn.isEnabled())
    assert "damaged file" in asked[0]
    window._history_win.close()


def test_quitting_stops_the_service(window, service):
    window.cfg.update(pc_enabled=True)
    window.assist.apply(wait=True)
    window.assist.stop()
    assert service[0].stopped and window.assist.service is None


def test_the_newest_settings_win(window, service):
    for on in (True, False, True, False):
        window.cfg.update(recall_enabled=on, pc_enabled=True)
        window.assist.apply()
    assert spin(lambda: service and service[0].applied and service[0].applied[-1]["recall_enabled"] is False)


def test_an_extension_from_elsewhere_is_paired_by_a_code(window, service, no_model, monkeypatch):
    """Not loaded from Brepper's folder (a store): the page offers the code instead of the steps for loading it."""
    said = {"connected": False, "stranger": True, "port": 28791, "pages": 0, "blocks": 0}
    monkeypatch.setattr(Service, "status", lambda self: {"running": True, "browser": "", "bytes": 0, "last_batch_at": None, **said})
    dlg = gui.SettingsDialog(window.cfg, window)
    dlg.assist_switched.connect(window._on_assist_switched)
    page = dlg.assist_page
    page.recall_box.click()
    assert spin(lambda: service)
    page.refresh()
    shown = page.form.isRowVisible
    assert shown(page.code_row) and not shown(page.extension_row)
    monkeypatch.setattr(__import__("sys").modules["assist_service"], "pair_code", lambda port: f"brepper:{port}:" + "ab" * 32, raising=False)
    page.code_btn.click()
    data = QApplication.clipboard().mimeData()
    assert data.text() == "brepper:28791:" + "ab" * 32
    assert any("ExcludeClipboardContentFromMonitorProcessing" in f for f in data.formats())      # not into the clipboard's history
    assert "ab" * 8 not in page.code_note.text() + page.extension_state.text()                    # copied, never shown
    said["stranger"] = False
    page.refresh()
    assert not shown(page.code_row) and shown(page.extension_row)
    said["connected"] = True
    page.refresh()
    assert not shown(page.code_row) and not shown(page.extension_row)


def test_a_service_that_outlives_its_window_reaches_nobody(app, monkeypatch):
    from PyQt6 import sip
    from PyQt6.QtCore import QObject
    import assist_service
    service = Service(None)
    monkeypatch.setattr(assist_service, "AssistService", lambda cfg: service)
    parent, heard = QObject(), []
    a = assist_ui.Assist({**core.DEFAULT_CONFIG, "recall_enabled": True}, parent)
    a.apply(wait=True)
    a.changed.connect(lambda: heard.append(1))
    tell = service.on_change
    tell()
    assert heard
    sip.delete(parent)
    del heard[:]
    tell()                                      # its thread may be a moment behind: no crash, nothing raised
    assert not heard
    a.stop()
    assert service.on_change is None and service.stopped


# --- the short part, the details, and reading aloud ------------------------------------

LEAD, REST = "Das Paket kommt am Freitag.", "Es liegt gerade in Dortmund. Der Bote kommt zwischen 10 und 14 Uhr. Du kannst es umleiten."


class Voice:
    """Stands in for speech_out.Speaker."""

    def __init__(self):
        self.said, self.busy, self.stopped = [], False, 0

    def level(self):
        return .5

    def say(self, text, whole=False, always=False):
        self.said.append((text, whole))
        self.busy = True

    def stop(self):
        self.stopped += 1
        self.busy = False


@pytest.fixture
def voice(window, service, monkeypatch):
    v = Voice()
    monkeypatch.setattr(window.assist, "_speaker", v)
    window.cfg.update(recall_enabled=True, pc_enabled=True, assist_speak=True)
    yield v
    window.assist._speaker = None
    window.cfg.update(assist_speak=False)


def ask(window, monkeypatch, pieces, question="Wann kommt mein Paket?", backend="pc", **more):
    c = Client(pieces)
    for k, x in more.items():
        setattr(c, k, x)
    monkeypatch.setattr(window.assist, "client", lambda backend, front=None, win=None: c)
    window.on_ask_bot(question, "", False, backend)
    win = window._answers[-1]
    assert spin(lambda: win._state in ("done", "error") and not win.streaming)
    return win


def test_the_details_are_folded_until_more_is_clicked(window, service, monkeypatch):
    window.cfg.update(pc_enabled=True)
    win = ask(window, monkeypatch, [LEAD, bot.More(), REST])
    assert "Freitag" in win.view.toPlainText() and "Dortmund" not in win.view.toPlainText()
    assert win.text() == f"{LEAD}\n\n{REST}" and win.lead().strip() == LEAD         # to copy and to go on with: all of it
    win._on_link(answer.QUrl("brepper:more/0"))
    assert "Dortmund" in win.view.toPlainText()
    win._on_link(answer.QUrl("brepper:more/0"))
    assert "Dortmund" not in win.view.toPlainText()
    win.start_follow_up("Und dann?")
    assert "Dortmund" in win.view.toPlainText() and win.lead() == ""
    close_answers(window)


def test_short_details_are_not_folded(window, service, monkeypatch):
    window.cfg.update(pc_enabled=True)
    win = ask(window, monkeypatch, [LEAD, bot.More(), "Es ist unterwegs."])
    assert "unterwegs" in win.view.toPlainText() and "brepper:more" not in win._display()
    close_answers(window)


def test_the_short_part_is_read_aloud(window, voice, monkeypatch):
    ask(window, monkeypatch, [LEAD, bot.More(), REST])
    assert spin(lambda: voice.said) and [(t.strip(), w) for t, w in voice.said] == [(LEAD, False)]
    close_answers(window)
    assert voice.stopped == 1                       # its window is closed: quiet


def test_an_explanation_is_read_in_short_too(window, voice, monkeypatch):
    ask(window, monkeypatch, [LEAD, bot.More(), REST], "Erklär mir bitte, was eine Wärmepumpe ist.")
    assert spin(lambda: voice.said) and [t.strip() for t, _ in voice.said] == [LEAD]
    close_answers(window)


def test_what_was_to_be_read_out_is_read_whole(window, voice, monkeypatch):
    ask(window, monkeypatch, [LEAD, bot.More(), REST], "Lies mir das bitte vor")
    assert spin(lambda: voice.said) and voice.said == [(f"{LEAD}\n\n{REST}", True)]
    close_answers(window)


def test_the_client_knows_a_better_way_to_say_it(window, voice, monkeypatch):
    ask(window, monkeypatch, ["Das war auf heise.de, „Ein sehr langer Titel“."], backend="recall", aloud="Das war gestern auf heise.de.")
    assert spin(lambda: voice.said) and voice.said == [("Das war gestern auf heise.de.", False)]
    close_answers(window)


def test_a_failure_and_a_question_are_read_too(window, voice, monkeypatch):
    ask(window, monkeypatch, [local_model.NoModel("No local model answers.")])
    assert spin(lambda: voice.said) and voice.said == [("No local model answers.", False)]
    close_answers(window)
    voice.said.clear()
    asked = bot.Approval("Click “Send” in Mail", "It cannot be taken back.", "run", "q1")
    asked.title = "Send this message?"
    ask(window, monkeypatch, [asked, "Gesendet."])
    assert spin(lambda: len(voice.said) == 2) and [t for t, _ in voice.said] == ["Send this message?", "Gesendet."]
    close_answers(window)


def test_nothing_is_read_unless_it_is_switched_on(window, voice, monkeypatch):
    window.cfg["assist_speak"] = False
    ask(window, monkeypatch, [LEAD])
    spin(lambda: False, .1)
    assert voice.said == []
    close_answers(window)


def test_the_key_that_records_makes_it_quiet(window, voice, monkeypatch):
    monkeypatch.setattr(window, "start_recording", lambda: False)
    assert window.assist.quiet() is False                       # nothing is said: the key does what it always does
    voice.busy = True
    window.cfg["mode"], mode = "toggle", window.cfg["mode"]
    began = []
    monkeypatch.setattr(window, "start_recording", lambda: began.append(1) or False)
    window.on_press()
    assert voice.stopped == 1 and began == [] and not window.key_held        # there a press alone would begin a recording
    window.cfg["mode"] = "ptt"
    voice.busy = True
    window.on_press()
    assert voice.stopped == 2 and began == [1] and window._stopped_it         # held on, what is said comes next
    window.on_release()
    assert window._tap_end == 0.0                                # and that tap is not the first of two
    window.cfg["mode"] = mode


def test_the_window_shows_that_it_speaks_and_that_nobody_hears_it(window, voice, monkeypatch):
    import pc_windows
    win = ask(window, monkeypatch, [LEAD, bot.More(), REST])
    assert win.face.state in ("happy", "calm") and win.read_btn.isHidden() != win.can_read
    monkeypatch.setattr(pc_windows, "volume", lambda step=0, absolute=False: did.append(step) or -1)
    did = []
    assert spin(lambda: voice.said)                                 # (handed over by the thread of the answer, a moment after it is there)
    window.assist._voice_began()
    assert spin(lambda: win.face.state == "speaking") and win.face.muted
    assert "sound of your computer is off" in win.voice.text() and not win.voice.isHidden()
    win.sound_requested.emit("on")
    assert "unmute" in did and spin(lambda: not win.face.muted) and "read aloud" in win.voice.text()
    window.assist._voice_over()
    assert spin(lambda: win.face.state != "speaking") and win.voice.isHidden()
    voice.said.clear()
    win.can_read = True
    win._update_buttons()
    win.read_btn.click()
    assert voice.said == [(f"{LEAD}\n\n{REST}", True)]               # the button: all of it
    close_answers(window)


@pytest.mark.parametrize("text, ok, aloud", [("Leiser.", True, False), ("Spotify geöffnet.", True, False), ("Es ist 15:30 Uhr.", True, True),
                                             ("Lautstärke 40 Prozent.", True, False), ("Word ist nicht offen.", False, True), ("Heute ist Mittwoch, der 23. Dezember.", True, True)])
def test_short_messages_are_read_when_they_tell_something(text, ok, aloud):
    assert assist_ui.worth_saying(text, ok) is aloud


def test_what_one_sees_on_the_screen_is_not_said(window, voice, monkeypatch):
    """"Geh auf die Seite" and it is there: nobody wants to hear that it is there. An answer, a question back and a failure are said."""
    ask(window, monkeypatch, ["„mydealz“ ist jetzt vorne."], "Öffne mydealz", worth_hearing=False)
    spin(lambda: False, .1)
    assert voice.said == []
    close_answers(window)
    window.cfg["assist_say"] = "all"
    ask(window, monkeypatch, ["„mydealz“ ist jetzt vorne."], "Öffne mydealz", worth_hearing=False)
    assert spin(lambda: len(voice.said) == 1)
    close_answers(window)
    window.cfg["assist_say"] = "needed"
    voice.said.clear()
    window.assist._on_said("„mydealz“ ist jetzt vorne.", True)
    assert voice.said == []
    window.assist._on_said("Die Seite gibt es nicht.", False)
    assert len(voice.said) == 1
    window.assist._flash.hide()


def test_a_mail_an_agent_has_ready_is_asked_about_aloud(window, voice, monkeypatch):
    monkeypatch.setattr(assist_ui, "tr", lambda s, **k: s.format(**k) if k else s)
    win = types.SimpleNamespace(gone=False, live=False, show_voice=lambda *a, **k: None)
    send = [{"id": "send", "label": "Send", "say": "Yes, send it now."}]
    window.assist.speak_card(win, [{"type": "email_ready", "to": "anna.weber@example.org", "actions": send}])
    window.assist.speak_card(win, [{"type": "events_found", "events": []}, {"type": "email_ready", "to": "x@example.org"}])         # nothing to answer there
    assert [t for t, _ in voice.said] == ["The email to anna weber is ready. Shall it be sent?"]


def test_a_picture_that_was_taken_is_shown_with_the_short_message(window, voice):
    import pc_shot
    from PyQt6.QtGui import QImage
    img = QImage(1200, 500, QImage.Format.Format_RGB32)
    img.fill(0xFF3366)
    window.assist.done(types.SimpleNamespace(ok=True, text="Graph: kopiert und gespeichert.", ask="", go=None, choices=(), undo=None, tells=False,
                                             picture=pc_shot.Shot("C:/x.png", "Graph", (1200, 500), pc_shot.png(img))))
    f = window.assist._flash
    assert f.picture is not None and f.height() > 100 and f.width() >= 300 and voice.said == []
    f.grab()                                                # it can be painted
    window.assist.say("Leiser.")
    assert f.picture is None and f.height() == f.HEIGHT
    f.hide()


def test_the_short_message_wears_the_face(window, voice):
    window.assist._on_said("Es ist 15:30 Uhr.", True, None, True)
    f = window.assist._flash
    assert f.face.state == "happy" and voice.said == [("Es ist 15:30 Uhr.", False)] and window.assist._said_for is f
    f.show_voice(True)
    assert spin(lambda: f.face.state == "speaking") and f._timer.remainingTime() > 5000
    f.show_voice(False)
    assert spin(lambda: f.face.state == "happy")
    window.assist._on_said("Das ging nicht.", False)
    assert f.face.state == "sorry"
    f.hide()
