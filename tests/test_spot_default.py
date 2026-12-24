"""Spot on the circle of a new installation:
only settings made new by this version carry it (core.load_config, cfg["circle_spot"]); an installation from before
keeps its circle, arranged or not. Signed out, picking Spot leads to signing in; the page's address is read at each
press only while signed in, else once Spot is picked."""
import json

import pytest

pytest.importorskip("PyQt6")
from PyQt6.QtCore import QPoint  # noqa: E402

import core  # noqa: E402
import gui  # noqa: E402
import pie  # noqa: E402
from test_gui import _real_pointer, app, wait_for, window  # noqa: E402,F401  (fixtures)
from test_spot_on_circle import PAIRED, opened, saved  # noqa: E402,F401  (fixtures)
from test_trail import spot_env  # noqa: E402,F401  (fixture)

NEW = {"circle_spot": True}
BOT = {"bot_url": "http://127.0.0.1:8642/v1"}
PICTURES = {"bot_send_screenshot": True}
SPOT, CLEAN, ASK, NOPIC = pie.SPOT_ID, pie.CLEAN_ID, pie.ASK_ID, pie.ASK_NOPIC_ID


def _modes():
    """The example modes as a new installation has them: English, Email, Short message."""
    return [pie.mode_id(m["name"]) for m in pie.modes_for({})]


# --- where Spot sits -----------------------------------------------------------------------------------------------

def test_a_new_circle_has_spot_on_the_right_and_the_modes_in_their_order():
    english, email, short = _modes()
    assert pie.default_slots(NEW) == [english, SPOT, CLEAN, email]           # Short message has no place
    assert pie.default_slots(dict(NEW, **BOT)) == [english, SPOT, CLEAN, ASK]
    own = [{"name": n, "instructions": n} for n in "ABCD"]
    assert pie.default_slots(dict(NEW, polish_modes=own)) == ["mode:A", SPOT, CLEAN, "mode:B"]
    assert pie.default_slots(dict(NEW, polish_modes=[])) == ["", SPOT, CLEAN, ""]
    assert pie.has_spot(NEW)


@pytest.mark.parametrize("n, alone, bot, pictures", [
    (6, ["m0", "m1", SPOT, CLEAN, "m2", ""], ["m0", "m1", SPOT, CLEAN, "m2", ASK],
     ["m0", "m1", SPOT, CLEAN, NOPIC, ASK]),
    (8, ["m0", "m1", "m2", SPOT, CLEAN, "", "", ""], ["m0", "m1", "m2", SPOT, CLEAN, "", ASK, ""],
     ["m0", "m1", "m2", SPOT, CLEAN, NOPIC, ASK, ""]),
])
def test_with_six_and_eight_places_spot_sits_bottom_right(n, alone, bot, pictures):
    names = dict(zip(("m0", "m1", "m2"), _modes()))
    want = [[names.get(x, x) for x in ids] for ids in (alone, bot, pictures)]
    cfg = dict(NEW, pie_count=n)
    assert pie.default_slots(cfg) == want[0]
    assert pie.default_slots(dict(cfg, **BOT)) == want[1]
    assert pie.default_slots(dict(cfg, **BOT, **PICTURES)) == want[2]
    assert pie.two_ask_places(dict(cfg, **BOT, **PICTURES))


@pytest.mark.parametrize("n", pie.COUNTS)
def test_spot_keeps_its_place_whatever_agent_comes_later(n):
    """Never on written text's place or one of "Ask your bot"'s."""
    places = {pie.default_slots(dict(NEW, pie_count=n, **extra)).index(SPOT)
              for extra in ({}, BOT, dict(BOT, **PICTURES), PICTURES)}
    assert places == {pie.spot_place(n)}
    assert pie.spot_place(n) not in (n // 2, *pie.ask_places(n))


def test_an_installation_from_before_keeps_its_circle():
    english, email, short = _modes()
    assert pie.default_slots({}) == [english, email, CLEAN, short]           # never arranged: as before
    assert pie.default_slots(BOT) == [english, email, CLEAN, ASK]
    assert pie.default_slots({"pie_count": 6}) == [english, email, short, CLEAN, "", ""]
    assert not pie.has_spot({})
    arranged = ["mode:A", "", CLEAN, ""]                                       # arranged, also on new settings
    assert pie.slot_ids(dict(NEW, pie_slots=arranged)) == arranged and not pie.has_spot(dict(NEW, pie_slots=arranged))


def test_the_circle_editor_shows_and_resets_to_the_new_circle(app):
    ring = pie.RingEditor(dict(core.DEFAULT_CONFIG, **NEW))
    assert ring.slots[1] == SPOT and ring.slot_ids() is None                  # shown, nothing to save
    ring.set_count(8)
    assert ring.slots[3] == SPOT
    ring.reset()
    assert ring.slots.index(SPOT) == 3


# --- only new settings ---------------------------------------------------------------------------------------------

@pytest.fixture
def config_file(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(core, "CONFIG_PATH", tmp_path / "config.json")
    return tmp_path / "config.json"


def test_new_settings_carry_the_mark_and_keep_it_through_every_save(config_file):
    cfg = core.load_config()
    assert cfg["circle_spot"] and pie.has_spot(cfg)
    cfg["key"] = "f8"                                                          # another setting changed and saved
    core.save_config(cfg)
    again = core.load_config()
    assert again["circle_spot"] and again["key"] == "f8" and pie.has_spot(again)


def test_settings_from_before_do_not_get_it(config_file):
    english, email, short = _modes()
    config_file.write_text(json.dumps({"provider": "parakeet_local", "key": "f9"}))        # no pie_slots
    cfg = core.load_config()
    assert not cfg["circle_spot"] and pie.slot_ids(cfg) == [english, email, CLEAN, short]
    core.save_config(cfg)
    assert not core.load_config()["circle_spot"]
    config_file.write_text("{not json")                                         # unreadable: not taken for new
    assert not core.load_config()["circle_spot"]


# --- the question after signing in ---------------------------------------------------------------------------------

def test_no_question_after_signing_in_where_the_new_circle_shows_spot(app, window, saved, opened):
    window.cfg = dict(core.DEFAULT_CONFIG, **NEW)
    window._on_trail_paired(PAIRED)
    assert opened == [] and not window.cfg["trail_spot_offered"] and window.cfg["pie_slots"] is None


@pytest.mark.parametrize("cfg", [{}, dict(NEW, pie_slots=["mode:A", "", CLEAN, ""])])
def test_the_question_still_comes_where_the_circle_has_no_spot(app, window, saved, opened, cfg):
    window.cfg = dict(core.DEFAULT_CONFIG, **cfg)
    window._on_trail_paired(PAIRED)
    assert len(opened) == 1 and window.cfg["trail_spot_offered"]
    opened[0].reject()


# --- the press -----------------------------------------------------------------------------------------------------

PAGE = "https://example.org/artikel"
TITLE = "Ein Artikel - Google Chrome"


class Backend:
    """The desktop as the press sees it: the address comes only from a deep read (Windows: UI Automation)."""
    can_grab = False

    def __init__(self, title=TITLE):
        self.deep, self.title = [], title

    def get_info(self, deep=True):
        self.deep.append(deep)
        return gui.wm.WMInfo(app_name="chrome", window_title=self.title, url=PAGE if deep else "")

    def active_window_id(self):
        return None


def test_signed_in_the_page_is_read_at_each_press_signed_out_not(window, monkeypatch):
    backend = Backend()
    monkeypatch.setattr(gui.wm, "get_backend", lambda: backend)
    window.cfg.update(pie_slots=[SPOT, "", "", ""], bot_url="", polish_modes=None, trail_token="")
    window._capture_context()
    window._context_thread.join(2)
    window.cfg["trail_token"] = "tok"
    window._capture_context()
    window._context_thread.join(2)
    assert backend.deep == [False, True]


def test_signed_out_on_windows_the_address_is_read_when_spot_is_picked(window, monkeypatch):
    backend = Backend()
    monkeypatch.setattr(gui.wm, "get_backend", lambda: backend)
    monkeypatch.setattr(core, "IS_WINDOWS", True)
    window.cfg.update(trail_token="")
    window._context_thread = None
    window.context = gui.wm.WMInfo(app_name="chrome", window_title=TITLE)
    window._spot_address()
    assert window.context.url == PAGE and backend.deep == [True]
    backend.title = "Something else - Google Chrome"                           # another window in front by now
    window.context = gui.wm.WMInfo(app_name="chrome", window_title=TITLE)
    window._spot_address()
    assert window.context.url == ""
    window.cfg["trail_token"] = "tok"                                          # signed in: read at the press already
    window._spot_address()
    monkeypatch.setattr(core, "IS_WINDOWS", False)                             # elsewhere: as before
    window.cfg["trail_token"] = ""
    window._spot_address()
    assert backend.deep == [True, True] and window.context.url == ""


def test_a_new_installation_signed_out_picks_spot_and_gets_the_sign_in(spot_env, window, app, monkeypatch):
    """Fresh settings, no written text, not signed in: the circle shows Spot on the right; letting go on it
    opens the Spot window with the words and the page, which asks to sign in before posting. The notice
    about written text still comes, once."""
    backend = Backend()
    monkeypatch.setattr(gui.wm, "get_backend", lambda: backend)
    monkeypatch.setattr(core, "IS_WINDOWS", True)
    notes = []
    monkeypatch.setattr(core, "notify", lambda text, **kw: notes.append(text))
    where = _real_pointer(monkeypatch, (500, 400))
    monkeypatch.setattr(window, "_active_wid", lambda: "w1")
    window.cfg.update(NEW, mode="ptt", pie_slots=None, polish_enabled=False, trail_token="", circle_hint_shown=False)
    window.on_press()
    assert [m and m["id"] for m in window._pie_modes] == [None, SPOT, None, None]
    assert len(notes) == 1 and "written text" in notes[0] and "Short message" not in notes[0]
    c = QPoint(window._pie.centre)
    where["pos"] = QPoint(c.x() + 110, c.y())                                 # onto Spot at 3 o'clock
    window._pie_tick()
    window.press_time -= 2
    window.on_release()
    spot = window._spot
    assert spot is not None and wait_for(lambda: not spot.live, app)
    assert spot.text.toPlainText() == "Hallo Welt, das ist ein Test." and spot.page["url"] == PAGE
    assert spot.banner.isVisibleTo(spot) and not spot.post_btn.isEnabled()      # posting waits for the sign-in
    assert backend.deep == [False, True]                                       # the press read no address, the pick did
    assert window.typed == [] and spot_env["client"].calls == []               # nothing typed, nothing sent
    window.on_press()                                                          # the notice came once
    window._pie_stop()
    assert len(notes) == 1
    spot.hide()


def test_settings_from_before_without_written_text_show_the_centre_and_the_notice(window, monkeypatch):
    notes = []
    monkeypatch.setattr(core, "notify", lambda text, **kw: notes.append(text))
    monkeypatch.setattr(window, "_active_wid", lambda: "w1")
    window.cfg.update(mode="ptt", pie_slots=None, polish_enabled=False, circle_hint_shown=False, circle_spot=False)
    window.on_press()
    assert window._pie_modes == [] and len(notes) == 1
    window._pie_stop()

