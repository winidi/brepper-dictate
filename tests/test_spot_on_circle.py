"""Spot onto the circle, offered and decided by the person: the chooser
(which place), Settings > General > Trail (the line while Spot has no
place), and the question once right after signing in to Trail."""
import math

import pytest

pytest.importorskip("PyQt6")
from PyQt6.QtCore import QCoreApplication, QEvent, QPoint, Qt  # noqa: E402
from PyQt6.QtGui import QKeySequence  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402

import core  # noqa: E402
import gui  # noqa: E402
import pie  # noqa: E402
import spot_window  # noqa: E402
import theme  # noqa: E402
from test_gui import app, window  # noqa: E402,F401  (fixtures)

TWO = [{"name": "A", "instructions": "a"}, {"name": "B", "instructions": "b"}]
SIGNED_IN = {"trail_token": "dev-token-1", "trail_handle": "lena"}
PAIRED = {"device_token": "dev-token-1", "me": {"handle": "lena"}}


def _rows(dlg):
    return [b.text() for b in dlg.group.buttons()]


def _open_choosers():
    return [w for w in gui.QApplication.topLevelWidgets()
            if isinstance(w, gui.SpotPlaceDialog) and w.isVisible()]


def _chooser():
    """The chooser open now (there is never more than one)."""
    found = _open_choosers()
    assert len(found) <= 1
    return found[0] if found else None


def _pick(dlg, text):
    dlg.group.buttons()[_rows(dlg).index(text)].click()
    dlg.put_btn.click()


def _later(dlg):
    next(b for b in dlg.findChildren(gui.QPushButton) if b.text() == "Later").click()


def _gone():
    """Let Qt delete what was closed (WA_DeleteOnClose)."""
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)


def _editor_drop(cfg, entry_id, place):
    """What the circle editor saves after entry_id is dragged onto place with the mouse."""
    ed = pie.RingEditor(dict(cfg))
    ed.resize(1000, 700)
    chip = next(r for r, e in ed.chips if e["id"] == entry_id)
    step = 2 * math.pi / len(ed.slots)
    r = (ed.DEAD + ed.R) / 2
    c = ed._centre()
    to = QPoint(round(c.x() + math.sin(place * step) * r), round(c.y() - math.cos(place * step) * r))
    QTest.mousePress(ed, Qt.MouseButton.LeftButton, pos=chip.center().toPoint())
    QTest.mouseRelease(ed, Qt.MouseButton.LeftButton, pos=to)
    return ed.slot_ids()


def _changed(before, after):
    return {k for k in set(before) | set(after) if before.get(k) != after.get(k)}


@pytest.fixture
def saved(monkeypatch):
    out = []
    monkeypatch.setattr(core, "save_config", lambda c: out.append(dict(c)))
    return out


@pytest.fixture
def opened(monkeypatch):
    """Every chooser opened."""
    out = []
    real = gui.SpotPlaceDialog.open

    def spy(self):
        out.append(self)
        real(self)
    monkeypatch.setattr(gui.SpotPlaceDialog, "open", spy)
    return out


@pytest.fixture
def fake_pairing(monkeypatch):
    class FakePairing(spot_window.Pairing):
        def start(self, url, **kw):
            self.running = True
    monkeypatch.setattr(spot_window, "Pairing", FakePairing)


@pytest.fixture
def settings(window, monkeypatch):
    """Settings opened the way the app opens them (open_settings): run(dlg)
    is what the person does in them; its return value is Save (True) or
    Cancel (False)."""
    def open_with(run):
        def modal(dlg):
            dlg.show()
            accepted = run(dlg)
            (dlg.accept if accepted else dlg.reject)()
            return gui.QDialog.DialogCode.Accepted if accepted else gui.QDialog.DialogCode.Rejected
        monkeypatch.setattr(theme, "run_modal", modal)
        window.open_settings()
    return open_with


def _sign_in(dlg):
    dlg.trail_btn.click()
    dlg._trail_pairing.running = False
    dlg._trail_pairing.done.emit(PAIRED)


@pytest.fixture(autouse=True)
def _no_chooser_left(app):
    yield
    for dlg in _open_choosers():
        dlg.reject()
    _gone()


# --- the chooser -------------------------------------------------------------------------------

@pytest.mark.parametrize("n, rows", [
    (4, ["Left: empty", "Top: A", "Right: B", "Bottom: Written text"]),
    (6, ["Bottom right: empty", "Bottom left: empty", "Top left: empty",
         "Top: A", "Top right: B", "Bottom: Written text"]),
    (8, ["Right: empty", "Bottom right: empty", "Bottom left: empty", "Left: empty", "Top left: empty",
         "Top: A", "Top right: B", "Bottom: Written text"]),
])
def test_the_chooser_names_each_place_by_where_it_sits_the_empty_ones_first(app, n, rows):
    cfg = dict(core.DEFAULT_CONFIG, polish_modes=TWO, pie_count=n)
    dlg = gui.SpotPlaceDialog(pie.circle_places(cfg, pie.slot_ids(cfg)))
    assert _rows(dlg) == rows
    assert dlg.group.buttons()[0].isChecked() and dlg.place() == pie.slot_ids(cfg).index("")   # an empty one
    assert dlg.put_btn.isEnabled()


def test_a_full_circle_waits_for_a_choice(app):
    cfg = dict(core.DEFAULT_CONFIG, polish_modes=TWO, pie_slots=["mode:A", "mode:B", pie.CLEAN_ID, pie.VERBATIM_ID])
    dlg = gui.SpotPlaceDialog(pie.circle_places(cfg, pie.slot_ids(cfg)))
    assert _rows(dlg) == ["Top: A", "Right: B", "Bottom: Written text", "Left: Verbatim"]
    assert dlg.place() is None and not dlg.put_btn.isEnabled()
    dlg.group.buttons()[1].click()
    assert dlg.place() == 1 and dlg.put_btn.isEnabled()


def test_a_customised_circle_shows_what_the_editor_shows(app):
    """A tile by its name, a translation, an entry that is gone as an empty place."""
    cfg = dict(core.DEFAULT_CONFIG, polish_modes=TWO,
               pie_slots=["builtin:lang:es", "mode:Gone", "mode:A", "tile:Tools"],
               pie_tiles=[{"name": "Tools", "count": 4, "slots": ["mode:B", "", "", ""]}])
    dlg = gui.SpotPlaceDialog(pie.circle_places(cfg, pie.slot_ids(cfg)))
    assert _rows(dlg) == ["Right: empty", "Top: Spanish", "Bottom: A", "Left: Tools"]


def test_a_name_with_an_ampersand_shows_whole(app):
    """ "R&D" in a button would show as "RD", the "&" taken for a shortcut."""
    modes = [{"name": "R&D", "instructions": "x"}, {"name": "B", "instructions": "b"}]
    cfg = dict(core.DEFAULT_CONFIG, polish_modes=modes, pie_slots=["mode:R&D", "tile:Q&A", "", ""],
               pie_tiles=[{"name": "Q&A", "count": 4, "slots": ["mode:B", "", "", ""]}])
    dlg = gui.SpotPlaceDialog(pie.circle_places(cfg, pie.slot_ids(cfg)))
    shown = {b.text().replace("&&", "&"): b.text() for b in dlg.group.buttons()}
    assert set(shown) == {"Bottom: empty", "Left: empty", "Top: R&D", "Right: Q&A"}
    for text in shown.values():
        assert QKeySequence.mnemonic(text).isEmpty()                              # no letter taken away


def test_the_menu_path_stays_in_one_piece(app, monkeypatch):
    import i18n
    for lang, path in (("en", "Settings\u00a0>\u00a0Circle."), ("de", "Einstellungen\u00a0>\u00a0Kreis.")):
        monkeypatch.setattr(i18n, "_lang", lang)
        dlg = gui.SpotPlaceDialog([None] * 4)
        assert any(lbl.text().endswith(path) for lbl in dlg.findChildren(gui.QLabel))


def test_every_place_is_offered_as_the_editor_lets_each_be_replaced(app):
    """The editor keeps no entry on the circle: written text, "Ask your bot"
    (also while it waits for an agent) and a tile can all give their place."""
    cfg = dict(core.DEFAULT_CONFIG, polish_modes=TWO, pie_slots=[pie.CLEAN_ID, pie.ASK_ID, "mode:A", "tile:T"],
               pie_tiles=[{"name": "T", "count": 4, "slots": ["mode:B", "", "", ""]}])
    dlg = gui.SpotPlaceDialog(pie.circle_places(cfg, pie.slot_ids(cfg)))
    assert _rows(dlg) == ["Top: Written text", "Right: Ask your bot", "Bottom: A", "Left: T"]
    for place in range(4):
        assert _editor_drop(cfg, pie.SPOT_ID, place)[place] == pie.SPOT_ID


def test_the_chooser_speaks_german(app, monkeypatch):
    import i18n
    monkeypatch.setattr(i18n, "_lang", "de")
    cfg = dict(core.DEFAULT_CONFIG, polish_modes=TWO, pie_count=8)
    dlg = gui.SpotPlaceDialog(pie.circle_places(cfg, pie.slot_ids(cfg)), True)
    assert dlg.windowTitle() == "Spot in den Kreis legen"
    assert _rows(dlg)[:2] == ["Rechts: leer", "Unten rechts: leer"] and "Oben links: leer" in _rows(dlg)
    assert dlg.put_btn.text() == "Spot hierhin legen"
    texts = [lbl.text() for lbl in dlg.findChildren(gui.QLabel)]
    assert "Du bist bei Trail angemeldet." in texts


# --- the keyboard ------------------------------------------------------------------------------

def _shown(app, places):
    dlg = gui.SpotPlaceDialog(places, True)
    dlg.show()
    dlg.activateWindow()
    app.processEvents()
    return dlg


def test_with_an_empty_place_chosen_the_focus_is_on_it_and_enter_puts_spot_there(app):
    cfg = dict(core.DEFAULT_CONFIG, polish_modes=TWO)
    dlg = _shown(app, pie.circle_places(cfg, pie.slot_ids(cfg)))
    assert app.focusWidget() is dlg.group.buttons()[0] and dlg.place() == 3
    QTest.keyClick(app.focusWidget(), Qt.Key.Key_Return)
    assert dlg.result() == gui.QDialog.DialogCode.Accepted and not dlg.isVisible()


def test_with_a_full_circle_the_focus_is_on_later(app):
    """No place looks chosen, and Enter does not choose one."""
    cfg = dict(core.DEFAULT_CONFIG, polish_modes=TWO, pie_slots=["mode:A", "mode:B", pie.CLEAN_ID, pie.VERBATIM_ID])
    dlg = _shown(app, pie.circle_places(cfg, pie.slot_ids(cfg)))
    assert app.focusWidget().text() == "Later"
    QTest.keyClick(app.focusWidget(), Qt.Key.Key_Return)
    assert dlg.result() == gui.QDialog.DialogCode.Rejected and not dlg.isVisible()
    dlg = _shown(app, pie.circle_places(cfg, pie.slot_ids(cfg)))
    QTest.mouseClick(dlg.group.buttons()[2], Qt.MouseButton.LeftButton)          # a place, then Enter
    assert app.focusWidget() is dlg.group.buttons()[2]
    QTest.keyClick(app.focusWidget(), Qt.Key.Key_Return)
    assert dlg.result() == gui.QDialog.DialogCode.Accepted and dlg.place() == 2


def test_esc_is_later(app):
    cfg = dict(core.DEFAULT_CONFIG, polish_modes=TWO)
    dlg = _shown(app, pie.circle_places(cfg, pie.slot_ids(cfg)))
    QTest.keyClick(app.focusWidget(), Qt.Key.Key_Escape)
    assert dlg.result() == gui.QDialog.DialogCode.Rejected and not dlg.isVisible()


# --- what choosing writes ----------------------------------------------------------------------

@pytest.mark.parametrize("cfg", [
    dict(core.DEFAULT_CONFIG),                                                      # never customised
    dict(core.DEFAULT_CONFIG, polish_modes=TWO, pie_count=6),
    dict(core.DEFAULT_CONFIG, polish_modes=TWO, pie_slots=["mode:B", "", "builtin:lang:fr", "mode:A"]),
])
@pytest.mark.parametrize("place", [0, 3])
def test_choosing_writes_what_the_editor_saves_after_a_drop(app, window, saved, settings, cfg, place):
    expected = _editor_drop(cfg, pie.SPOT_ID, place)
    window.cfg = dict(cfg)
    window._put_spot(place)
    assert window.cfg["pie_slots"] == expected and saved[-1]["pie_slots"] == expected
    assert _changed(cfg, saved[-1]) == {"pie_slots"}                               # nothing else written
    assert pie.ring(window.cfg)[place]["id"] == pie.SPOT_ID                         # the circle has it at once
    # The same from Settings > Trail, through the editor there, written by Save.
    window.cfg = dict(cfg, **SIGNED_IN)
    saved.clear()

    def choose(dlg):
        dlg.spot_offer_btn.click()
        _chooser().group.button(place).click()
        _chooser().put_btn.click()
        assert saved == []                                                        # not before Save
        return True
    settings(choose)
    assert saved[-1]["pie_slots"] == expected


def test_a_circle_nobody_changed_is_written_out_with_one_place_changed(app, window, saved):
    window.cfg = dict(core.DEFAULT_CONFIG)
    before = pie.slot_ids(window.cfg)
    assert window.cfg["pie_slots"] is None and pie.SPOT_ID not in before
    window._put_spot(1)
    after = window.cfg["pie_slots"]
    assert isinstance(after, list) and len(after) == len(before)
    assert [i for i in range(len(before)) if before[i] != after[i]] == [1] and after[1] == pie.SPOT_ID


# --- right after signing in from the Spot window -------------------------------------------------

def test_signed_in_from_the_spot_window_the_question_comes_once_and_later_changes_nothing(
        app, window, saved, opened):
    window.cfg = dict(core.DEFAULT_CONFIG)
    window._on_trail_paired(PAIRED)
    chooser = _chooser()
    assert opened == [chooser] and chooser.parent() is window                     # the Spot window is not open
    assert "You are signed in to Trail." in [lbl.text() for lbl in chooser.findChildren(gui.QLabel)]
    assert window.cfg["trail_spot_offered"] is True and saved[-1]["trail_spot_offered"] is True
    _later(chooser)
    assert window.cfg["pie_slots"] is None and not pie.has_spot(window.cfg)
    window._on_trail_ready({"trail_token": "", "trail_handle": ""})              # out and in again
    window._on_trail_paired({"device_token": "dev-token-2", "me": {"handle": "lena"}})
    assert len(opened) == 1 and _chooser() is None


def test_signed_in_from_the_spot_window_a_choice_puts_spot_there_and_changes_nothing_else(app, window, saved):
    window.cfg = dict(core.DEFAULT_CONFIG, polish_modes=TWO)
    before = dict(window.cfg)
    window._on_trail_paired(PAIRED)
    _pick(_chooser(), "Left: empty")
    assert window.cfg["pie_slots"] == ["mode:A", "mode:B", pie.CLEAN_ID, pie.SPOT_ID]
    assert saved[-1]["pie_slots"] == window.cfg["pie_slots"]
    assert _changed(before, saved[-1]) == {"pie_slots", "trail_spot_offered", *SIGNED_IN}


def test_no_question_when_spot_has_a_place_already(app, window, saved, opened):
    window.cfg = dict(core.DEFAULT_CONFIG, polish_modes=TWO, pie_slots=["mode:A", "", "", ""],
                      pie_tiles=[{"name": "T", "count": 4, "slots": [pie.SPOT_ID, "", "", ""]}])
    window._on_trail_paired(PAIRED)
    assert opened == [] and not window.cfg["trail_spot_offered"]


def test_the_waiting_chooser_comes_forward_instead_of_the_settings(app, window, saved, monkeypatch):
    """Their Save would write their own circle over the place chosen here."""
    window.cfg = dict(core.DEFAULT_CONFIG, polish_modes=TWO)
    window._on_trail_paired(PAIRED)
    chooser = _chooser()
    raised = []
    monkeypatch.setattr(chooser, "raise_", lambda: raised.append(chooser))
    shown = []
    monkeypatch.setattr(theme, "run_modal", lambda dlg: shown.append(dlg) or gui.QDialog.DialogCode.Rejected)
    window.settings_btn.click()                                                   # or the tray's Settings
    assert raised == [chooser] and shown == []
    _pick(chooser, "Left: empty")
    assert window._front_dialog() is False                                        # gone: the settings open again


def test_a_place_chosen_while_the_settings_are_open_anyway_is_kept_by_their_save(
        app, window, saved, settings, monkeypatch):
    """Should anything open the settings past the waiting chooser, the
    choice goes into their editor, and their Save writes it."""
    window.cfg = dict(core.DEFAULT_CONFIG, polish_modes=TWO)
    window._on_trail_paired(PAIRED)
    chooser = _chooser()
    monkeypatch.setattr(gui.MainWindow, "_front_dialog", lambda self: False)

    def save(dlg):
        _pick(chooser, "Left: empty")
        assert dlg.pl_ring.slot_ids()[3] == pie.SPOT_ID
        return True
    settings(save)
    assert saved[-1]["pie_slots"] == ["mode:A", "mode:B", pie.CLEAN_ID, pie.SPOT_ID]


def test_over_the_spot_window_the_chooser_belongs_to_it_and_goes_with_it(
        app, window, saved, monkeypatch, tmp_path):
    monkeypatch.setattr(spot_window, "DRAFT_PATH", tmp_path / "spot-draft.json")
    monkeypatch.setattr(spot_window.Runner, "sync", True)
    window.cfg = dict(core.DEFAULT_CONFIG, polish_modes=TWO)
    spot = window._spot_window()
    spot.begin("https://example.org/a", "Ein Artikel", live=False)
    app.processEvents()
    window._on_trail_paired(PAIRED)
    chooser = _chooser()
    assert chooser.parent() is spot and chooser.isVisible()
    spot.hide()                                                                   # closed, or faded out after posting
    assert not chooser.isVisible() and window._spot_chooser is None
    assert window.cfg["pie_slots"] is None                                        # as "Later"
    _gone()
    assert spot.findChildren(gui.SpotPlaceDialog) == []


def test_five_choosers_leave_none_behind(app, window, saved):
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG, polish_modes=TWO, **SIGNED_IN), window)
    for _ in range(5):
        dlg.spot_offer_btn.click()
        _later(_chooser())
    _gone()
    assert dlg.findChildren(gui.SpotPlaceDialog) == []
    dlg.reject()


# --- signed in within the settings -------------------------------------------------------------

def test_signed_in_in_the_settings_the_question_comes_once(app, window, saved, settings, opened, fake_pairing):
    window.cfg = dict(core.DEFAULT_CONFIG, polish_modes=TWO)

    def run(dlg):
        _sign_in(dlg)
        assert len(opened) == 1 and _chooser().parent() is dlg
        assert saved[-1]["trail_spot_offered"] is True                            # at once, with the sign-in
        _later(_chooser())
        assert not dlg.pl_ring.placed(pie.SPOT_ID)
        dlg.trail_btn.click()                                                     # out
        _sign_in(dlg)                                                             # and in again
        assert len(opened) == 1
        return False
    settings(run)
    assert window.cfg["trail_spot_offered"] is True and window.cfg["trail_token"] == "dev-token-1"


def test_signed_in_from_the_spot_window_while_the_settings_are_open_they_ask(app, window, saved, settings, opened):
    """They show the sign-in, and the place goes into their editor."""
    window.cfg = dict(core.DEFAULT_CONFIG, polish_modes=TWO)

    def run(dlg):
        window._on_trail_paired(PAIRED)
        assert len(opened) == 1 and _chooser().parent() is dlg
        assert dlg.trail_status.text() == "Signed in as @lena"
        _pick(_chooser(), "Left: empty")
        assert dlg.pl_ring.slot_ids()[3] == pie.SPOT_ID
        assert saved[-1].get("pie_slots") is None                                 # not before Save
        return True
    settings(run)
    assert window.cfg["trail_spot_offered"] is True and window.cfg["pie_slots"][3] == pie.SPOT_ID


def test_cancel_drops_the_place_with_the_other_pending_edits(app, window, saved, settings, fake_pairing):
    """The editor's places go with the entries and the centre only Save
    writes: a renamed entry, a deleted one, a new one, another number of
    places and centre. Cancel leaves all as it was but the sign-in and that
    the question came; Save writes a circle that fits its entries."""
    window.cfg = dict(core.DEFAULT_CONFIG, polish_modes=[dict(m) for m in TWO + [{"name": "C", "instructions": "c"}]])
    before = dict(window.cfg)
    chosen = []

    def edit(dlg):
        dlg._show_entry("mode:A")
        dlg.entry_name.setText("Alpha")
        dlg._entry_renamed()
        dlg._show_entry("mode:B")
        dlg._delete_mode()
        dlg._new_mode()
        dlg.pie_count_box.setCurrentIndex(dlg.pie_count_box.findData(8))
        dlg.pie_centre_box.setCurrentIndex(dlg.pie_centre_box.findData(pie.CENTRE_CLEAN))
        _sign_in(dlg)
        chooser = _chooser()
        chosen.append(chooser.place())                                            # an empty place
        chooser.put_btn.click()
        return False

    settings(edit)
    assert _changed(before, saved[-1]) == {"trail_spot_offered", *SIGNED_IN}
    assert _changed(before, window.cfg) == {"trail_spot_offered", *SIGNED_IN}

    window.cfg = dict(before)
    settings(lambda dlg: (edit(dlg), True)[1])
    got = saved[-1]
    names = [m["name"] for m in got["polish_modes"]]
    assert names == ["Alpha", "C", "My entry"] and got["pie_count"] == 8
    assert got["pie_centre"] == pie.CENTRE_CLEAN
    on_circle = [x for x in got["pie_slots"] if x]
    assert got["pie_slots"][chosen[-1]] == pie.SPOT_ID and len(on_circle) == len(set(on_circle))
    assert all(pie.ring(got)[i] is not None for i, x in enumerate(got["pie_slots"]) if x)   # nothing dangling
    assert {"mode:Alpha", "mode:My entry"} <= set(on_circle) and "mode:A" not in on_circle and "mode:B" not in on_circle


# --- Settings > General > Trail ------------------------------------------------------------------

def test_the_settings_line_follows_the_sign_in_and_the_circle(app, window, saved, fake_pairing, monkeypatch):
    import trail_client
    monkeypatch.setattr(trail_client.TrailClient, "sign_out", lambda self: None)
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG, polish_modes=TWO, trail_spot_offered=True), window)
    shown = lambda: dlg.trail_form.isRowVisible(dlg.spot_offer_row)              # noqa: E731
    assert not shown()                                                            # not signed in
    _sign_in(dlg)
    assert shown() and _chooser() is None                                         # asked before: only the line
    dlg.pl_ring.put(pie.SPOT_ID, 3)                                               # dragged onto the circle
    assert not shown()
    dlg.pl_ring.put("", 3)                                                        # and off again
    assert shown()
    dlg.trail_btn.click()                                                         # signed out
    assert not shown()
    dlg.reject()


def test_the_settings_line_is_an_offer_and_says_when_the_place_comes(app, window, saved, monkeypatch):
    import i18n
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG, polish_modes=TWO, **SIGNED_IN), window)
    assert dlg.trail_form.isRowVisible(dlg.spot_offer_row)
    assert dlg.spot_offer_note.text() == "Spot is not on your circle yet."
    assert theme.WARN not in dlg.spot_offer_note.styleSheet()                    # no warning
    assert theme.TEXT_MUTED in dlg.spot_offer_note.styleSheet()
    dlg.spot_offer_btn.click()
    assert "You are signed in to Trail." not in [lbl.text() for lbl in _chooser().findChildren(gui.QLabel)]
    _later(_chooser())
    assert saved == [] and dlg.trail_form.isRowVisible(dlg.spot_offer_row)       # Later: nothing changed
    assert dlg.spot_offer_note.text() == "Spot is not on your circle yet."
    dlg.spot_offer_btn.click()
    _pick(_chooser(), "Left: empty")
    assert saved == [] and dlg.values()["pie_slots"] == ["mode:A", "mode:B", pie.CLEAN_ID, pie.SPOT_ID]
    assert dlg.trail_form.isRowVisible(dlg.spot_offer_row) and dlg.spot_offer_btn.isHidden()
    assert dlg.spot_offer_note.text() == "Spot gets its place when you save."
    assert dlg.buttons.button(gui.QDialogButtonBox.StandardButton.Save).text() == "Save"
    monkeypatch.setattr(i18n, "_lang", "de")
    assert i18n.tr("Spot gets its place when you save.") == "Spot bekommt seinen Platz, sobald du speicherst."
    assert i18n.tr("Save") == "Speichern"
    dlg.reject()


def test_the_settings_line_counts_spot_in_a_tile(app, window):
    cfg = dict(core.DEFAULT_CONFIG, polish_modes=TWO, pie_slots=["mode:A", "tile:T", "", ""],
               pie_tiles=[{"name": "T", "count": 4, "slots": [pie.SPOT_ID, "", "", ""]}], **SIGNED_IN)
    dlg = gui.SettingsDialog(cfg, window)
    assert not dlg.trail_form.isRowVisible(dlg.spot_offer_row)
    dlg.reject()


def test_the_settings_chooser_closes_with_the_settings(app, window, saved):
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG, polish_modes=TWO, **SIGNED_IN), window)
    dlg.show()
    dlg.spot_offer_btn.click()
    chooser = _chooser()
    dlg.reject()
    assert not chooser.isVisible()
    _gone()
    assert dlg.findChildren(gui.SpotPlaceDialog) == []


def test_the_trail_description_puts_spot_in_the_circle_as_everywhere_else(app, monkeypatch):
    import i18n
    monkeypatch.setattr(i18n, "_lang", "de")
    text = i18n.tr("Post web pages with what you say about them into Trails on brepper.com: put \"Spot\" on the "
                   "circle.")
    assert "Leg „Spot“ in den Kreis." in text


def test_the_tests_are_offline():
    """A window signed in to Trail asks the server (tests/conftest.py)."""
    import socket
    with pytest.raises(OSError):
        socket.create_connection(("brepper.com", 443), timeout=1)
    with pytest.raises(OSError):
        socket.create_connection(("192.0.2.1", 443), timeout=1)
