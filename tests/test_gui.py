"""Esc cancel, the last dictation and the history window, offscreen."""
import sys
import threading
import time
import types

import numpy as np
import pytest

pytest.importorskip("PyQt6")
from PyQt6.QtWidgets import QApplication  # noqa: E402

import core  # noqa: E402
import gui  # noqa: E402
import history  # noqa: E402
import pc_place  # noqa: E402
import pie  # noqa: E402
import wm  # noqa: E402
from pynput import keyboard  # noqa: E402

# The tests run on pynput's dummy backend, where every Key compares equal.
# Plain strings stand in for the configured keys; gui.ESC is the real one.
DISTINCT_KEYS = keyboard.Key.up != keyboard.Key.shift
F9 = {"f9"}


# --- which key does what ---------------------------------------------------------

def test_route_key():
    route = gui.route_key
    assert route("f9", F9, recording=False) == "hotkey"
    assert route(gui.ESC, F9, recording=True) == "cancel"
    assert route("f9", F9, recording=True) == "hotkey"
    paste, copy = {"f10"}, {"pause"}
    assert route("f10", F9, False, paste_keys=paste, copy_keys=copy) == "paste_last"
    assert route("pause", F9, False, paste_keys=paste, copy_keys=copy) == "copy_last"
    assert route("f10", F9, True, paste_keys=paste) == "other"       # not while recording
    assert route("a", F9, recording=True) == "other"
    if DISTINCT_KEYS:
        assert route(gui.ESC, F9, recording=False) == "other"        # Esc is just Esc then
        assert route(keyboard.Key.shift, F9, recording=True) == "tolerated"
        assert route(keyboard.Key.up, F9, recording=True, pie_active=True) == "arrow"
    # While the circle is open the left button changes the window and the middle one
    # brings one more window to the question; otherwise a click cancels as before.
    assert route(("mouse", "left"), F9, recording=True, pie_active=True) == "click"
    assert route(("mouse", "left"), F9, recording=True, pie_active=False) == "other"
    assert route(("mouse", "middle"), F9, recording=True, pie_active=True) == "add_window"
    assert route(("mouse", "middle"), F9, recording=True, pie_active=False) == "other"
    assert route(("mouse", "middle"), F9, recording=False, pie_active=True) == "other"
    assert route(("mouse", "right"), F9, recording=True, pie_active=True) == "other"

    class EvdevKey:
        code = gui.BTN_LEFT
    assert route(EvdevKey(), F9, recording=True, pie_active=True) == "click"

    class EvdevMiddle:
        code = gui.BTN_MIDDLE
    assert route(EvdevMiddle(), F9, recording=True, pie_active=True) == "add_window"


def test_windows_hook_swallows_esc_only_while_recording():
    pressed, released, suppressed = [], [], []
    recording = [True]
    listener = gui.PynputListener(pressed.append, released.append, swallow_esc=lambda: recording[0])
    listener._suppress = lambda: suppressed.append(True)
    esc = types.SimpleNamespace(vkCode=gui.VK_ESCAPE, flags=0)
    other = types.SimpleNamespace(vkCode=0x41, flags=0)
    f = listener._win32_filter
    assert f(gui.WM_KEYDOWN, other) is True and not suppressed
    assert f(gui.WM_KEYDOWN, esc) is False                 # cancels: ours alone
    recording[0] = False                                    # the cancel stopped the recording
    assert f(gui.WM_KEYDOWN, esc) is False                 # its auto-repeat stays with us too
    assert f(0x0101, esc) is False                          # and its release
    assert pressed == [gui.ESC] and released == [gui.ESC] and len(suppressed) == 3
    assert f(gui.WM_KEYDOWN, esc) is True                   # no recording: Esc goes to the program
    assert f(gui.WM_KEYDOWN, types.SimpleNamespace(vkCode=gui.VK_ESCAPE, flags=gui.LLKHF_INJECTED)) is True


# --- the main window, offscreen ----------------------------------------------------

class FakeStream:
    def stop(self):
        pass

    def close(self):
        pass


class FakeRecorder(core.Recorder):
    opened, bluetooth = 0, False

    def by_bluetooth(self):
        return self.bluetooth

    def _open(self):
        self.opened += 1
        return FakeStream(), [(np.sin(np.linspace(0, 400 * np.pi, 16000)) * 8000).astype(np.int16).reshape(-1, 1)]


class FakeListener:
    track_motion = False

    def stop(self):
        pass


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(app, monkeypatch, tmp_path):
    monkeypatch.setattr(history, "HISTORY_PATH", tmp_path / "history.jsonl")
    monkeypatch.setattr(gui.conversations, "PATH", tmp_path / "conversations.json")
    monkeypatch.setattr(gui.star_ask, "PATH", tmp_path / "star_ask.json")
    cfg = dict(core.DEFAULT_CONFIG, mode="toggle", threshold=0.0, provider="groq", api_key="gsk_x")
    monkeypatch.setattr(core, "load_config", lambda: dict(cfg))
    monkeypatch.setattr(core, "save_config", lambda c: None)
    monkeypatch.setattr(gui, "_make_listener", lambda *a, **kw: FakeListener())
    # The watch of the page in front would ask the real Trail server (tests/test_page_watch.py has its own).
    monkeypatch.setattr(gui.MainWindow, "_start_page_watch", lambda self: None)
    # The tests move the pointer by mouse counts; the real pointer is a test of its own.
    monkeypatch.setattr(gui.pie, "follows_pointer", lambda: False)
    # The tests press and let go in no time: no press counts as a tap here,
    # the taps that pause Brepper are a test of their own.
    monkeypatch.setattr(gui, "TAP_S", -1.0)
    monkeypatch.setattr(gui.polish, "active_window", lambda: ("notepad", "Untitled"))
    typed = []
    monkeypatch.setattr(core, "type_text", lambda text, app="", method="paste": typed.append(text))
    transcribed = []

    def fake_transcribe(audio, c, **kw):
        transcribed.append(len(audio))
        return "Hallo Welt, das ist ein Test."
    monkeypatch.setattr(core, "transcribe", fake_transcribe)
    win = gui.MainWindow()
    win.recorder = FakeRecorder()
    win.typed, win.transcribed = typed, transcribed
    yield win
    win.hide()


def wait_for(cond, app, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_esc_cancels_a_toggle_recording(window, app):
    window.on_press()                 # tap: recording starts
    window.on_release()
    assert window.recorder.recording and window.recording_active
    window._target_keys = F9
    assert gui.route_key(gui.ESC, window._target_keys, window.recorder.recording) == "cancel"
    window.bridge.cancel.emit()
    app.processEvents()
    assert not window.recorder.recording and not window.recording_active
    assert window.status_label.text() == "Cancelled (Esc)"
    time.sleep(0.4)
    app.processEvents()
    assert window.transcribed == [] and window.typed == []
    assert not history.HISTORY_PATH.exists()
    # Esc again does nothing; the next tap starts a fresh recording
    window.cancel_recording()
    window.on_press()
    window.on_release()
    assert window.recorder.recording


def test_two_taps_on_the_hotkey_pause_brepper_and_two_more_go_on(window, app, monkeypatch):
    monkeypatch.setattr(gui, "TAP_S", 0.3)
    monkeypatch.setattr(gui.pie, "use_overlay", lambda: True)
    errors = []
    window.bridge.error.connect(errors.append)
    before = len(window.transcribed)
    window.cfg["mode"] = "ptt"
    # One tap: no dictation, and no message about it.
    window.on_press()
    window.on_release()
    window._tap_end = 0.0
    app.processEvents()
    assert not window.paused and not window.recording_active and errors == []
    # Two taps: paused, the tray icon and a sign beside the pointer say so.
    for _ in range(2):
        window.on_press()
        window.on_release()
    assert window.paused and not window.recorder.recording
    assert window._pause_sign.sign == "paused" and window._pause_sign.isVisible()
    assert window.status_label._full == "Paused. Tap the hotkey twice to go on."
    # Paused, a long press records nothing.
    window.on_press()
    assert not window.recorder.recording
    window.press_time -= 3.0
    window.on_release()
    # Ctrl+C and Ctrl+V are shortcuts, not taps: still paused.
    for _ in range(2):
        window.on_press()
        window.on_other_press()
        window.on_release()
    assert window.paused
    # A second tap too late pairs with nothing.
    window.on_press()
    window.on_release()
    window._tap_end -= 1.0
    window.on_press()
    window.on_release()
    assert window.paused
    # One tap more pairs with that last one: on again, and the hotkey records.
    window.on_press()
    window.on_release()
    assert not window.paused and window._pause_sign.sign == "on"
    window.on_press()
    assert window.recorder.recording and window.recording_active
    window.cancel_recording()
    app.processEvents()
    assert len(window.transcribed) == before and errors == []
    # Toggle: the first tap starts a recording, the second throws it away and pauses.
    window.cfg["mode"] = "toggle"
    window.key_held = False
    window._tap_end = 0.0
    window.on_press()
    window.on_release()
    assert window.recording_active
    window.on_press()
    window.on_release()
    assert window.paused and not window.recording_active
    app.processEvents()
    assert len(window.transcribed) == before
    window.set_paused(False)


def test_dictation_lands_in_history_and_can_be_inserted_again(window, app):
    window.on_press()
    window.on_release()
    window.on_press()                 # second tap: stop and transcribe
    window.on_release()
    assert wait_for(lambda: window.typed and history.HISTORY_PATH.exists(), app)
    assert window.typed == ["Hallo Welt, das ist ein Test. "]
    (e,) = history.load(window.cfg)
    assert (e["text"], e["raw"], e["app"], e["title"], e["provider"], e["words"]) == \
        ("Hallo Welt, das ist ein Test.", "Hallo Welt, das ist ein Test.", "notepad", "Untitled", "groq", 6)
    assert abs(e["seconds"] - 1.0) < 0.01
    window.paste_last()
    assert wait_for(lambda: len(window.typed) == 2, app)
    window.copy_last()
    assert QApplication.clipboard().text() == "Hallo Welt, das ist ein Test."


def test_standard_types_as_spoken_on_one_line_and_modes_polish(window, app, monkeypatch):
    window.cfg["polish_enabled"] = True
    polished = []

    def fake_polish(cfg, raw, *ctx, mode="", **kw):
        polished.append(mode)
        return "Erstens Brot.\n\nZweitens Milch."
    monkeypatch.setattr(gui.polish, "polish", fake_polish)
    monkeypatch.setattr(core, "transcribe", lambda audio, c: "Erstens Brot,\nzweitens Milch.")
    take = lambda: (FakeStream(), [np.full((16000, 1), 8000, np.int16)])  # noqa: E731
    # Standard (no mode): no language model, no line break (an Enter in a console).
    window._stop_and_transcribe_worker(take(), ("WindowsTerminal.exe", "Terminal"), None)
    assert wait_for(lambda: window.typed, app)
    assert window.typed == ["Erstens Brot, zweitens Milch. "] and polished == []
    # A mode from the pie menu still writes.
    window._stop_and_transcribe_worker(take(), ("notepad", "x"), {"name": "Formatiert", "instructions": "Struktur."})
    assert wait_for(lambda: len(window.typed) == 2, app)
    assert window.typed[1] == "Erstens Brot.\n\nZweitens Milch. " and polished == ["Struktur."]


def test_the_centre_can_give_written_text_and_verbatim_gets_a_place(window, app, monkeypatch):
    """#27: Settings > Circle > Centre "Written text": letting go without a
    move polishes (on one line in a console); "Verbatim" on a place of its
    own types as spoken."""
    window.cfg.update(polish_enabled=True, pie_centre=pie.CENTRE_CLEAN)
    polished = []

    def fake_polish(cfg, raw, *ctx, mode="", **kw):
        polished.append(mode)
        return "Erstens Brot.\n\nZweitens Milch."
    monkeypatch.setattr(gui.polish, "polish", fake_polish)
    monkeypatch.setattr(core, "transcribe", lambda audio, c: "erstens brot zweitens milch")
    take = lambda: (FakeStream(), [np.full((16000, 1), 8000, np.int16)])  # noqa: E731
    assert pie.centre_label(window.cfg) == gui.tr("Written text")
    window._stop_and_transcribe_worker(take(), ("notepad", "x"), None)
    assert wait_for(lambda: window.typed, app)
    assert window.typed == ["Erstens Brot.\n\nZweitens Milch. "] and polished == [""]
    window._stop_and_transcribe_worker(take(), ("WindowsTerminal.exe", "Terminal"), None)
    assert wait_for(lambda: len(window.typed) == 2, app)
    assert window.typed[1] == "Erstens Brot. Zweitens Milch. "                 # a console: one line
    verbatim = next(e for e in pie.catalog(window.cfg) if e["id"] == pie.VERBATIM_ID)
    assert window._usable(verbatim) is verbatim
    window._stop_and_transcribe_worker(take(), ("notepad", "x"), verbatim)
    assert wait_for(lambda: len(window.typed) == 3, app)
    assert window.typed[2] == "erstens brot zweitens milch " and len(polished) == 2
    # Written text off: the centre is as spoken whatever it is set to.
    window.cfg["polish_enabled"] = False
    assert pie.centre_label(window.cfg) == gui.tr("Verbatim")
    window._stop_and_transcribe_worker(take(), ("notepad", "x"), None)
    assert wait_for(lambda: len(window.typed) == 4, app)
    assert window.typed[3] == "erstens brot zweitens milch " and len(polished) == 2


def test_turning_the_centre_to_written_text_puts_verbatim_in_its_place(app):
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG, polish_enabled=True))
    assert dlg.pl_ring.slot_ids() is None and pie.CLEAN_ID in dlg.pl_ring.slots
    bottom = dlg.pl_ring.slots.index(pie.CLEAN_ID)
    dlg.pie_centre_box.setCurrentIndex(dlg.pie_centre_box.findData(pie.CENTRE_CLEAN))
    v = dlg.values()
    assert v["pie_centre"] == pie.CENTRE_CLEAN and v["pie_slots"][bottom] == pie.VERBATIM_ID
    assert pie.CLEAN_ID not in v["pie_slots"] and dlg.pl_ring.centre_name == gui.tr("Written text")
    dlg.pie_centre_box.setCurrentIndex(dlg.pie_centre_box.findData(pie.CENTRE_VERBATIM))
    assert dlg.values()["pie_slots"][bottom] == pie.CLEAN_ID and dlg.pl_ring.centre_name == gui.tr("Verbatim")
    dlg.close()


def test_marked_text_goes_through_a_place_without_a_word(window, app, monkeypatch):
    """#25: text marked, a translation chosen, nothing said: the marked text
    is translated and typed over the marking, its line break kept, no space
    added, nothing in the history. The centre leaves it alone."""
    window.cfg["polish_enabled"] = True
    asked, errors = [], []
    window.bridge.error.connect(errors.append)

    def fake_polish(cfg, raw, *ctx, mode="", selection="", **kw):
        asked.append((raw, mode, selection))
        return "Guten Morgen, alle zusammen."
    monkeypatch.setattr(gui.polish, "polish", fake_polish)
    heard = []
    monkeypatch.setattr(core, "transcribe", lambda audio, c: heard.append(1) or "")
    window.context = gui.wm.WMInfo(app_name="gedit", selection="Good morning, everyone.\n")
    silent = lambda: (FakeStream(), [np.zeros((16000, 1), np.int16)])  # noqa: E731
    german = {"id": "mode:Deutsch", "name": "Deutsch", "instructions": "Translate the text into natural German."}
    window._stop_and_transcribe_worker(silent(), ("notepad", "x"), german)
    assert wait_for(lambda: window.typed, app)
    assert window.typed == ["Guten Morgen, alle zusammen.\n"]
    assert asked == [("", "Translate the text into natural German.", "Good morning, everyone.\n")]
    assert heard == []                                                     # silence is not sent to be heard
    assert not history.HISTORY_PATH.exists()
    # "Written text" on marked text: tidied.
    window._stop_and_transcribe_worker(silent(), ("notepad", "x"), pie.clean_entry(window.cfg))
    assert wait_for(lambda: len(window.typed) == 2, app)
    assert asked[1][1] == gui.polish.MARKED_CLEAN
    # The centre: nothing said is nothing transcribed, the marking stays.
    window._stop_and_transcribe_worker(silent(), ("notepad", "x"), None)
    assert wait_for(lambda: errors, app) and len(asked) == 2 and len(window.typed) == 2
    # The model fails: the marked text stays as it was, nothing typed.
    monkeypatch.setattr(gui.polish, "polish", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("down")))
    window._stop_and_transcribe_worker(silent(), ("notepad", "x"), german)
    assert wait_for(lambda: len(errors) == 2, app) and "down" in errors[1] and len(window.typed) == 2


def test_a_marking_that_cannot_be_written_over_gets_the_result_in_a_window(window, app, monkeypatch):
    """#25 on a web page, a PDF or in a terminal: the result cannot go over
    the marking, so it shows in a window at the pointer (the place's name,
    the marked text, the result) with Copy and Insert; nothing is typed."""
    window.cfg["polish_enabled"] = True
    monkeypatch.setattr(gui.polish, "polish", lambda *a, **kw: "Guten Morgen, alle zusammen.")
    monkeypatch.setattr(core, "transcribe", lambda audio, c: "")
    silent = lambda: (FakeStream(), [np.zeros((16000, 1), np.int16)])  # noqa: E731
    german = {"id": "mode:Deutsch", "name": "Deutsch", "instructions": "Translate the text into natural German."}
    window.context = gui.wm.WMInfo(app_name="brave", window_title="News", selection=" Good morning, everyone.\n")
    window._stop_and_transcribe_worker(silent(), ("brave", "News"), german)
    assert wait_for(lambda: window._results, app)
    win = window._results[0]
    assert window.typed == [] and not history.HISTORY_PATH.exists()
    assert win.view.toPlainText() == "Guten Morgen, alle zusammen."
    assert win.question.text() == "Good morning, everyone." and win.head_app.text() == "Deutsch"
    assert win.input.isHidden() and win.send_btn.isHidden() and win.insert_btn.isEnabled()
    win.copy_btn.click()
    assert QApplication.clipboard().text() == "Guten Morgen, alle zusammen."
    # Insert: where the text cursor was last. On the page itself nothing
    # arrives, so the text stays on the clipboard as well.
    assert "clipboard" in win.insert_btn.toolTip()
    QApplication.clipboard().setText("copied before")
    win.insert_btn.click()
    assert wait_for(lambda: window.typed and QApplication.clipboard().text() != "copied before", app)
    assert window.typed == ["Guten Morgen, alle zusammen."] and window._results == []
    assert QApplication.clipboard().text() == "Guten Morgen, alle zusammen."


def test_where_the_result_of_marked_text_goes():
    """Over the marking where the desktop says it can be written (Windows),
    else in a program known for written text; never in a terminal."""
    info = gui.wm.WMInfo
    assert gui.can_write_over(info(app_name="chrome.exe", editable=True))          # a field on a page
    assert not gui.can_write_over(info(app_name="chrome.exe", editable=False))     # the page itself
    assert not gui.can_write_over(info(app_name="WINWORD.EXE", editable=False))    # a document opened read-only
    assert gui.can_write_over(info(app_name="soffice.bin"))                       # X11 cannot tell: known writer
    assert not gui.can_write_over(info(app_name="brave"))                         # nor here: a browser
    assert not gui.can_write_over(info(app_name="evince"))
    assert not gui.can_write_over(info(app_name="gnome-terminal-server", editable=True))
    assert not gui.can_write_over(info(app_name="WindowsTerminal.exe", editable=True))
    assert not gui.can_write_over(info())


def test_history_window_lists_searches_and_counts(window, app):
    for text, raw, app_name in (("Erster Text.", "äh erster text", "word"),
                                ("Zweiter Text hier.", "zweiter text hier", "firefox")):
        history.add(window.cfg, history.make_entry(text, raw, 3.0, app=app_name))
    window.open_history()
    hw = window._history_win
    assert hw.table.rowCount() == 2 and hw.table.item(0, 4).text() == "Zweiter Text hier."
    hw.search.setText("ÄH")
    assert hw.table.rowCount() == 1 and hw.spoken.toPlainText() == "äh erster text"
    hw.copy_raw_btn.click()
    assert QApplication.clipboard().text() == "äh erster text"
    assert hw.stat_labels["words"].text() == "5" and hw.stat_labels["dictations"].text() == "2"
    assert hw.stat_labels["wpm"].text() == "50"          # 5 words in 6 s
    hw.close()


def test_history_window_marks_and_filters_where_a_dictation_came_from(window, app):
    from i18n import tr
    history.add(window.cfg, history.make_entry("Am PC.", "am pc", 2.0, app="word"))
    history.add(window.cfg, history.make_entry("Vom Handy.", "vom handy", 4.0, app="com.whatsapp",
                                               source="phone", device="Anna"))
    history.add(window.cfg, history.make_entry("Vom Laptop.", "vom laptop", 3.0, app="notepad",
                                               source="pc", device="Ben"))
    window.open_history()
    hw = window._history_win
    rows = {hw.table.item(r, 4).text(): hw.table.item(r, 1).text() for r in range(hw.table.rowCount())}
    assert rows == {"Am PC.": tr("This PC"), "Vom Handy.": "Anna", "Vom Laptop.": "Ben"}
    assert not hw.table.item(0, 1).icon().isNull()
    for which, texts in ((history.FILTER_HERE, ["Am PC."]), (history.FILTER_PHONES, ["Vom Handy."]),
                         (history.FILTER_COMPUTERS, ["Vom Laptop."]),
                         (history.FILTER_ALL, ["Vom Laptop.", "Vom Handy.", "Am PC."])):
        hw.origin.setCurrentIndex(hw.origin.findData(which))
        assert [hw.table.item(r, 4).text() for r in range(hw.table.rowCount())] == texts
    by_device = hw.stat_labels["by_device"].text()
    assert "Anna" in by_device and "Ben" in by_device and tr("This PC") in by_device
    computers, phones = hw.stat_labels["by_source"].text().splitlines()
    assert ": 4 " in computers and ": 2 " in phones          # words: "Am PC." + "Vom Laptop." / "Vom Handy."
    hw.close()


def test_settings_offer_history_and_last_dictation_keys(app):
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG, key="f9", paste_last_key="f10", history_days=7))
    v = dlg.values()
    assert (v["paste_last_key"], v["copy_last_key"], v["history_days"]) == ("f10", "", 7)
    keys = [dlg.paste_key_box.itemData(i) for i in range(dlg.paste_key_box.count())]
    assert keys[0] == "" and "f10" in keys and "ctrl" not in keys and "shift" not in keys
    dlg.paste_key_box.setCurrentIndex(dlg.paste_key_box.findData("f9"))     # same as the hotkey
    dlg.history_box.setCurrentIndex(dlg.history_box.findData(0))
    v = dlg.values()
    assert v["paste_last_key"] == "" and v["history_days"] == 0


def test_setting_up_a_model_source_switches_written_text_on(app, monkeypatch):
    # A new server URL, saved without a test: written text comes on.
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG))
    assert not dlg.pl_enabled.isChecked()
    dlg.pl_backend_box.setCurrentIndex(dlg.pl_backend_box.findData("external"))
    dlg.pl_ext_url.setText("http://127.0.0.1:8080/v1")
    assert dlg.values()["polish_enabled"] is True

    # A successful connection test switches it on, a failed one does not.
    monkeypatch.setattr(gui.theme, "inform", lambda *a: None)
    monkeypatch.setattr(gui.theme, "warn", lambda *a: None)
    cfg = dict(core.DEFAULT_CONFIG, polish_backend="external", polish_external_url="http://127.0.0.1:8080/v1")
    dlg = gui.SettingsDialog(cfg)
    saved = []
    dlg.polish_source_ready.connect(saved.append)
    monkeypatch.setattr(gui.polish, "test_external", lambda *a: (False, "down"))
    dlg.on_test_external()
    assert not dlg.pl_enabled.isChecked() and saved == []
    monkeypatch.setattr(gui.polish, "test_external", lambda *a: (True, "up"))
    dlg.on_test_external()
    assert dlg.pl_enabled.isChecked()
    # ... and is saved at once, without pressing Save.
    assert saved == [{"polish_enabled": True, "polish_backend": "external",
                      "polish_external_url": "http://127.0.0.1:8080/v1", "polish_external_model": "",
                      "polish_external_key": "", "polish_model": core.DEFAULT_CONFIG["polish_model"],
                      "polish_device": core.DEFAULT_CONFIG["polish_device"]}]

    # Turned off by hand in this dialog: it stays off.
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG, polish_enabled=True))
    dlg.pl_enabled.setChecked(False)
    dlg.pl_backend_box.setCurrentIndex(dlg.pl_backend_box.findData("external"))
    dlg.pl_ext_url.setText("http://127.0.0.1:8080/v1")
    dlg.on_test_external()
    assert dlg.values()["polish_enabled"] is False


def test_main_window_saves_a_ready_model_source_at_once(window, monkeypatch):
    saved = []
    monkeypatch.setattr(core, "save_config", lambda c: saved.append(dict(c)))
    monkeypatch.setattr(window, "_start_polish_if_needed", lambda: None)
    window._on_polish_source_ready({"polish_enabled": True, "polish_backend": "external",
                                    "polish_external_url": "http://127.0.0.1:8080/v1"})
    assert window.cfg["polish_enabled"] is True
    assert saved and saved[-1]["polish_external_url"] == "http://127.0.0.1:8080/v1"
    if hasattr(window, "a_polish"):
        assert window.a_polish.isChecked()


def test_every_ui_string_has_a_german_translation():
    import ast
    import i18n
    from pathlib import Path
    root = Path(gui.__file__).parent
    missing = []
    for name in ("gui.py", "core.py", "polish.py", "history.py", "pie.py", "bot.py", "answer.py", "updater.py",
                 "spot_window.py", "trail_client.py",
                 "claude_code.py", "person_bot.py", "store_consent.py", "phone_dialog.py", "welcome.py",
                 "skills.py", "skills_dialog.py", "webhook.py", "webhook_import.py", "webhook_dialog.py",
                 "mail_draft.py", "mail_ways.py", "mail_card.py", "claude_mail.py",
                 "fetch.py", "loads.py", "this_pc.py"):
        for n in ast.walk(ast.parse((root / name).read_text(encoding="utf-8"))):
            if (isinstance(n, ast.Call) and getattr(n.func, "id", "") == "tr" and n.args
                    and isinstance(n.args[0], ast.Constant) and n.args[0].value not in i18n.DE):
                missing.append(f"{name}:{n.lineno}")
    assert missing == []


# --- the circle: what sits where -------------------------------------------------

def test_pie_ring_defaults_follow_the_modes_and_slots_win():
    import pie
    cfg = {"polish_modes": [{"name": "A", "instructions": "a"}, {"name": "B", "instructions": "b"}]}
    # written text sits at the bottom, the modes around it
    assert [m and m["id"] for m in pie.ring(cfg)] == ["mode:A", "mode:B", pie.CLEAN_ID, None]
    assert pie.default_slots({"polish_modes": []}) == ["", "", pie.CLEAN_ID, ""]
    three = [{"name": n, "instructions": n} for n in "ABC"]
    assert pie.default_slots({"polish_modes": three}) == ["mode:A", "mode:B", pie.CLEAN_ID, "mode:C"]
    four = [{"name": n, "instructions": n} for n in "ABCD"]
    assert pie.default_slots({"polish_modes": four}) == ["mode:A", "mode:B", pie.CLEAN_ID, "mode:D"]
    # saved places win; an id that no longer exists (a removed mode, the old
    # "as spoken" entry) leaves the place empty
    cfg["pie_slots"] = ["builtin:raw", "mode:B", "builtin:lang:es", "mode:Gone"]
    ring = pie.ring(cfg)
    assert ring[0] is None and ring[1]["instructions"] == "b" and ring[3] is None
    assert ring[2]["instructions"] == "Translate the text into natural Spanish."


def test_pie_drop_swaps_and_empties():
    import pie
    start = ["mode:A", "mode:B", pie.CLEAN_ID, ""]
    assert pie.drop(start, pie.CLEAN_ID, 0) == [pie.CLEAN_ID, "mode:B", "mode:A", ""]
    assert pie.drop(start, "builtin:lang:fr", 3)[3] == "builtin:lang:fr"
    assert pie.drop(start, "", 1) == ["mode:A", "", pie.CLEAN_ID, ""]
    assert pie.drop(start, pie.CLEAN_ID, 9) == start


class FakeBackend:
    def __init__(self, title):
        self.title = title
        self.calls = 0

    def get_info(self, deep=True):
        self.calls += 1
        return wm.WMInfo("thunderbird", self.title, 10, 20, "markiert")


def test_hotkey_press_reads_the_window_context(window, app, monkeypatch):
    backend = FakeBackend("Angebot Müller - Mozilla Thunderbird")
    monkeypatch.setattr(wm, "get_backend", lambda: backend)
    window.on_press()                 # tap: recording starts, context is read
    window._context_thread.join(2)
    window.on_release()
    assert window.context == wm.WMInfo("thunderbird", "Angebot Müller - Mozilla Thunderbird", 10, 20, "markiert")
    backend.title = "Other window"
    window.on_press()                 # second tap only stops: the context stays
    window.on_release()
    assert backend.calls == 1 and window.context.window_title.startswith("Angebot")
    assert wait_for(lambda: window.typed, app)


def test_settings_keep_the_bot_and_save_it_after_a_passed_test(app, monkeypatch):
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG))
    assert dlg.values()["bot_url"] == ""              # no bot unless one is set up
    dlg.bot_url.setText(" http://127.0.0.1:8642/v1 ")
    dlg.bot_key.setText("geheim")
    v = dlg.values()
    assert (v["bot_url"], v["bot_key"], v["bot_model"]) == ("http://127.0.0.1:8642/v1", "geheim", "")
    saved = []
    dlg.bot_ready.connect(saved.append)
    monkeypatch.setattr(gui.theme, "inform", lambda *a: None)
    monkeypatch.setattr(gui.theme, "warn", lambda *a: None)
    monkeypatch.setattr(gui.bot, "test_connection", lambda *a: (False, "down"))
    dlg.on_test_bot()
    assert saved == []
    monkeypatch.setattr(gui.bot, "test_connection", lambda *a: (True, "up"))
    dlg.on_test_bot()
    assert saved == [{"bot_url": "http://127.0.0.1:8642/v1", "bot_key": "geheim", "bot_model": "",
                      "bot_send_context": True, "bot_send_screenshot": False, "bot_reasoning": "none",
                      "claude_code_enabled": False, "claude_code_own_setup": False,
                      "pi_enabled": False, "pi_own_setup": False, "pi_model": "",
                      "claude_code_effort": "", "pi_thinking": ""}]


def test_tools_allowed_on_a_card_count_for_the_conversation_or_for_good(window, monkeypatch):
    import claude_code
    monkeypatch.setattr(claude_code, "program", lambda: "/usr/bin/claude")
    saved = []
    monkeypatch.setattr(core, "save_config", lambda c: saved.append(dict(c)))
    once, always = types.SimpleNamespace(), types.SimpleNamespace()
    window._allow_claude_tools(once, ["mcp__claude_ai_Gmail__create_draft", "Bash"], False)
    assert once.allow_once == ["mcp__claude_ai_Gmail__create_draft"] and saved == []
    window._allow_claude_tools(always, ["mcp__claude_ai_Gmail__search"], True)
    assert window.cfg["claude_code_allowed_tools"] == ["mcp__claude_ai_Gmail__search"] and len(saved) == 1

    # The settings switch it on and can forget what was allowed for good.
    dlg = gui.SettingsDialog(dict(window.cfg))
    assert not dlg.values()["claude_code_own_setup"] and "claude_code_allowed_tools" not in dlg.values()
    dlg.claude_own.setChecked(True)
    dlg.claude_forget_btn.click()
    assert dlg.values()["claude_code_own_setup"] and dlg.values()["claude_code_allowed_tools"] == []


def test_ask_your_bot_streams_the_answer_with_the_window_context(window, app, monkeypatch):
    sent = []

    class FakeClient:
        def __init__(self, url, key, model, reasoning=""):
            sent.append((url, key, model))

        response_id = ""

        def stream(self, messages, previous=""):
            sent.append(messages)
            yield "Der Kunde wollte "
            yield "1.200 € zahlen."
    monkeypatch.setattr(gui.bot, "BotClient", FakeClient)
    window.cfg.update(bot_url="http://127.0.0.1:8642/v1", bot_key="k", bot_send_context=True)
    window.context = wm.WMInfo("thunderbird", "Angebot Müller - Mozilla Thunderbird")
    window.on_ask_bot("Was wollte der Kunde zahlen?")
    window._ask_thread.join(2)
    assert wait_for(lambda: window._answers[-1].text() == "Der Kunde wollte 1.200 € zahlen.", app)
    assert sent[0] == ("http://127.0.0.1:8642/v1", "k", "")
    assert "Angebot Müller" in sent[1][0]["content"] and sent[1][1]["content"] == "Was wollte der Kunde zahlen?"
    # Insert pastes the answer into the window that was active before.
    pasted = []
    monkeypatch.setattr(window, "paste_last", lambda refocus=False, text=None: pasted.append((refocus, text)))
    window._answers[-1].insert_btn.click()
    assert pasted == [(True, "Der Kunde wollte 1.200 € zahlen.")]
    # Context switched off: only the question goes out.
    window.cfg["bot_send_context"] = False
    window.on_ask_bot("Noch eine Frage")
    window._ask_thread.join(2)
    assert "Angebot" not in sent[-1][0]["content"]
    for w in list(window._answers):
        w.close()


def test_an_unreachable_bot_shows_a_sentence(window, app, monkeypatch):
    import requests

    class DeadClient:
        def __init__(self, *a):
            pass

        response_id = ""

        def stream(self, messages, previous=""):
            raise requests.ConnectionError("refused")
            yield
    monkeypatch.setattr(gui.bot, "BotClient", DeadClient)
    window.cfg.update(bot_url="http://127.0.0.1:9/v1")
    window.on_ask_bot("Hallo?")
    window._ask_thread.join(2)
    assert wait_for(lambda: "127.0.0.1:9" in window._answers[-1].status.text(), app)
    for w in list(window._answers):
        w.close()


def test_the_ask_entry_turns_a_dictation_into_a_question(window, app, monkeypatch):
    asked = []
    window.bridge.ask_bot.disconnect()
    window.bridge.ask_bot.connect(lambda q, r: asked.append(q if not r else (q, r)))
    window.on_press()                 # tap: recording starts
    window.on_release()
    window.stop_and_transcribe({"id": gui.pie.ASK_ID, "name": "Ask your bot"})
    window.recording_active = False
    assert wait_for(lambda: asked, app)
    assert asked == ["Hallo Welt, das ist ein Test."] and not window.typed


def test_the_ask_entry_sends_its_own_instructions_along(window, app):
    asked = []
    window.bridge.ask_bot.disconnect()
    window.bridge.ask_bot.connect(lambda q, r, pic, backend, model, task: asked.append((q, task)))
    window.on_press()
    window.on_release()
    window.stop_and_transcribe({"id": gui.pie.ASK_ID, "name": "Ask your bot", "instructions": "Antworte kurz."})
    window.recording_active = False
    assert wait_for(lambda: asked, app)
    assert asked == [("Hallo Welt, das ist ein Test.", "Antworte kurz.")]


class _Windows:
    """A desktop whose windows the tests move: which is in front, which minimized."""
    can_grab = True

    def __init__(self):
        self.active, self.states = "browser", {"browser": "normal"}
        self.titles = {}                 # the page each window shows; none: no title

    def active_window_id(self):
        return self.active

    def active_title(self):
        return self.titles.get(self.active, "")

    def window_state(self, wid):
        return self.states.get(wid, "gone")


def _tied_answer(window, monkeypatch, pinned=False):
    """An answer window asked in "browser", a window known by its id only;
    the pin off unless pinned."""
    desk = _Windows()
    monkeypatch.setattr(gui.wm, "get_backend", lambda: desk)
    win = window._new_answer_window()
    window._tie_answer(win, "browser")
    win.pin_btn.setChecked(pinned)
    win.show()
    return desk, win


def _look(window, app):
    window._watch_answers()
    assert wait_for(lambda: not window._watching_answers, app)


def test_an_answer_window_is_minimized_and_restored_with_its_window(window, app, monkeypatch):
    desk, win = _tied_answer(window, monkeypatch)
    try:
        assert window._answer_watch.isActive() and not win.minimize_btn.isHidden()
        desk.active, desk.states["browser"] = "editor", "minimized"
        _look(window, app)
        assert not win.isVisible() and win.parked == "follow"
        _look(window, app)                                           # still minimized: stays away
        assert not win.isVisible()
        desk.active, desk.states["browser"] = "browser", "normal"    # restored
        _look(window, app)
        assert win.isVisible() and not win.parked
    finally:
        win.close()
    _look(window, app) if window._answer_watch.isActive() else None
    assert not window._answer_watch.isActive()                       # nothing left to look after


def test_minimize_sends_the_answer_window_away_until_its_window_is_in_front_again(window, app, monkeypatch):
    desk, win = _tied_answer(window, monkeypatch)
    try:
        win._state = "done"
        win.minimize_btn.click()
        assert not win.isVisible() and win.parked == "manual"
        _look(window, app)                                           # the focus fell back on the browser
        assert not win.isVisible()
        desk.active = "terminal"                                     # working elsewhere
        _look(window, app)
        assert not win.isVisible()
        desk.active = "browser"                                      # back in the window asked in
        _look(window, app)
        assert not win.isVisible()                                   # a moment: maybe only passing through
        _look(window, app)
        assert win.isVisible() and not win.parked
    finally:
        win.close()


def test_two_answers_from_two_pages_of_one_window_come_back_each_on_its_own_page(window, app, monkeypatch):
    """Two questions on two pages (tabs) of one browser window, both sent
    away with Minimize. Minimize on the second does not bring the first
    back (the answer window in front then is Brepper's own, nobody left the
    page), and only on its own page an answer comes back; it goes again
    when its page goes, unless pinned. On a page where none was asked none
    comes, and a title not read changes nothing."""
    desk = _Windows()
    monkeypatch.setattr(gui.wm, "get_backend", lambda: desk)
    desk.titles["browser"] = "Seite eins - Brave"
    a = window._new_answer_window()
    window._tie_answer(a, "browser", "Seite eins - Brave", "brave-browser")
    assert not a.pinned and not a.pin_btn.isHidden()                     # a browser: it goes with its tab
    a.show()
    b = None

    def on(title, active="browser", looks=gui.ANSWER_BACK_LOOKS):
        desk.active, desk.titles["browser"] = active, title
        for _ in range(looks):
            _look(window, app)
        return a.isVisible(), b is not None and b.isVisible()
    try:
        a._state = "done"
        a.minimize_btn.click()
        assert on("Seite zwei - Brave") == (False, False)              # on to the second page
        b = window._new_answer_window()
        window._tie_answer(b, "browser", "Seite zwei - Brave", "brave-browser")
        b.show()
        b._state = "done"
        assert on("Seite zwei - Brave", active=int(b.winId())) == (False, True)   # Minimize clicked
        b.minimize_btn.click()
        assert on("Seite zwei - Brave") == (False, False)              # the focus falls back on the browser
        assert on("(2) Seite eins - Brave", looks=1) == (False, False)  # passing over it: nothing yet
        assert on("Seite zwei - Brave", looks=1) == (False, False)
        assert on("(2) Seite eins - Brave") == (True, False)           # resting on its page, with news: that one
        assert on("Seite zwei - Brave") == (False, True)               # each goes and comes with its page
        assert on("Seite eins - Brave") == (True, False)
        assert on("") == (True, False)                                 # no title read: nothing changes
        assert on("Seite drei - Brave") == (False, False)              # where none was asked: none
        assert on("Seite drei - Brave", active="terminal") == (False, False)
        assert on("Seite drei - Brave") == (False, False)              # back from elsewhere: still none
        assert on("Seite eins - Brave") == (True, False)
        a.pin_btn.click()                                                # pinned: it stays on every tab
        assert a.pinned and on("Seite zwei - Brave") == (True, True)
        assert on("Seite zwei - Brave", active="terminal") == (True, False)   # and in other programs
        a.pin_btn.click()                                                # loose again: it goes with its page
        assert on("Seite zwei - Brave") == (False, True)
    finally:
        a.close()
        if b is not None:
            b.close()


def test_a_minimized_answer_window_comes_back_when_the_answer_arrives_in_its_window(window, app, monkeypatch):
    desk, win = _tied_answer(window, monkeypatch)
    try:
        win._state = "streaming"
        win.minimize_btn.click()
        _look(window, app)                                           # still in the browser, answer coming
        assert not win.isVisible()
        win._state = "done"
        _look(window, app)
        assert win.isVisible()
    finally:
        win.close()


def test_an_answer_asked_in_a_program_stays_pinned_and_loose_goes_with_its_window(window, app, monkeypatch):
    """Asked in a program (no browser): pinned from the start, it stays when
    another program is in front and when its window is minimized. With
    the pin off it goes and comes with its window."""
    desk = _Windows()
    monkeypatch.setattr(gui.wm, "get_backend", lambda: desk)
    desk.titles["browser"] = "Mail - Thunderbird"
    win = window._new_answer_window()
    window._tie_answer(win, "browser", "Mail - Thunderbird", "thunderbird")
    win.show()
    try:
        assert win.pinned and not win.pin_btn.isHidden() and "Click and it goes with its window" in win.pin_btn.toolTip()
        desk.active = "terminal"
        _look(window, app)
        assert win.isVisible()
        desk.states["browser"] = "minimized"
        _look(window, app)
        assert win.isVisible()                                          # pinned: stays until closed or minimized
        desk.states["browser"] = "normal"
        win.pin_btn.click()
        assert not win.pinned and "Goes with its window" in win.pin_btn.toolTip()
        _look(window, app)
        assert not win.isVisible()                                      # loose: away, another program in front
        desk.active, desk.titles["browser"] = "browser", "Andere Mail - Thunderbird"
        for _ in range(gui.ANSWER_BACK_LOOKS):
            _look(window, app)
        assert win.isVisible()                                          # its window, whatever its title now
    finally:
        win.close()


def test_an_answer_window_whose_window_was_closed_comes_back_and_stays(window, app, monkeypatch):
    desk, win = _tied_answer(window, monkeypatch)
    try:
        desk.active, desk.states["browser"] = "editor", "minimized"
        _look(window, app)
        assert not win.isVisible()
        del desk.states["browser"]                                   # closed while minimized
        _look(window, app)
        assert win.isVisible() and win.origin is None and win.minimize_btn.isHidden() and win.pin_btn.isHidden()
    finally:
        win.close()


def test_without_window_ids_an_answer_window_is_not_tied(window, app, monkeypatch):
    class Wayland:
        can_grab = False
    monkeypatch.setattr(gui.wm, "get_backend", lambda: Wayland())
    win = window._new_answer_window()
    try:
        window._tie_answer(win, None)
        assert win.origin is None and win.minimize_btn.isHidden()
    finally:
        win.close()


def test_without_written_text_the_circle_offers_only_the_bot(window, app):
    window.cfg.update(polish_enabled=False, bot_url="http://127.0.0.1:8642/v1", pie_slots=None)
    window._pie_start()
    assert [m["id"] if m else None for m in window._pie_modes] == [None, None, None, gui.pie.ASK_ID]
    window._pie_stop()
    window.cfg.update(bot_url="")
    window._pie_modes = []
    window._pie_start()
    assert window._pie_modes == []          # no bot, no written text: no circle


def test_an_update_shows_in_the_tray_and_installs_with_one_click(window, app, monkeypatch):
    import updater
    u = updater.Update("0.9.4", "", "dictate_0.9.4_amd64.deb", "file:///feed/")
    notes = []
    monkeypatch.setattr(window, "_tell", lambda msg, urgency="normal", timeout_ms=0: notes.append(msg))
    window._on_update_checked(u, "", False)
    assert window.a_update.isVisible() and "0.9.4" in window.a_update.text() and len(notes) == 1
    assert not window.update_btn.isHidden() and "0.9.4" in window.update_btn.text()
    window._on_update_checked(u, "", False)          # the next daily check: no second notification
    assert len(notes) == 1
    steps, started, quit_called = [], [], []
    monkeypatch.setattr(gui.updater, "check", lambda cfg: u)
    monkeypatch.setattr(gui.updater, "download", lambda upd: steps.append("download") or "/tmp/folder")
    monkeypatch.setattr(gui.updater, "install", lambda folder, upd: steps.append(("install", folder)) or ["/usr/bin/dictate"])
    monkeypatch.setattr(gui.subprocess, "Popen", lambda cmd, **kw: started.append(cmd))
    monkeypatch.setattr(gui.QApplication, "quit", lambda: quit_called.append(True))
    window.install_update()
    assert wait_for(lambda: quit_called, app)
    assert steps == ["download", ("install", "/tmp/folder")]
    assert started and started[0][-1] == "/usr/bin/dictate"


def test_a_failed_update_says_why_and_keeps_running(window, app, monkeypatch):
    import updater
    window._update = updater.Update("0.9.4", "", "x.deb", "file:///feed/")
    notes, quit_called = [], []
    monkeypatch.setattr(window, "_tell", lambda msg, urgency="normal", timeout_ms=0: notes.append(msg))
    monkeypatch.setattr(gui.QApplication, "quit", lambda: quit_called.append(True))

    def bad(upd):
        raise updater.UpdateError("Der Download passt nicht zur Signatur.")
    monkeypatch.setattr(gui.updater, "check", lambda cfg: None)
    monkeypatch.setattr(gui.updater, "download", bad)
    window.install_update()
    assert wait_for(lambda: notes, app)
    assert "Signatur" in notes[0] and not quit_called and not window._updating


def test_an_update_replaced_in_the_feed_since_the_check_installs_the_newer_one(window, app, monkeypatch):
    import updater
    window._update = updater.Update("0.9.4+dev51", "", "dictate_0.9.4+dev51_amd64.deb", "file:///feed/")
    newer = updater.Update("0.9.4+dev52", "", "dictate_0.9.4+dev52_amd64.deb", "file:///feed/")
    got, quit_called = [], []
    monkeypatch.setattr(gui.updater, "check", lambda cfg: newer)
    monkeypatch.setattr(gui.updater, "download", lambda upd: got.append(upd.file) or "/tmp/folder")
    monkeypatch.setattr(gui.updater, "install", lambda folder, upd: ["/usr/bin/dictate"])
    monkeypatch.setattr(gui.subprocess, "Popen", lambda cmd, **kw: None)
    monkeypatch.setattr(gui.QApplication, "quit", lambda: quit_called.append(True))
    window.install_update()
    assert wait_for(lambda: quit_called, app)
    assert got == ["dictate_0.9.4+dev52_amd64.deb"]


def test_checking_by_hand_asks_before_installing(window, app, monkeypatch):
    import updater
    u = updater.Update("0.9.4", "", "x.deb", "file:///feed/")
    installs, infos, notes = [], [], []
    monkeypatch.setattr(window, "install_update", lambda: installs.append(True))
    monkeypatch.setattr(window, "_tell", lambda *a, **kw: notes.append(a))
    monkeypatch.setattr(gui.theme, "inform", lambda *a: infos.append(a[2]))
    monkeypatch.setattr(window, "_ask_update", lambda upd: False)         # Cancel
    window._on_update_checked(u, "", True)
    assert installs == [] and notes == [] and window.a_update.isVisible()   # still offered in the menu
    monkeypatch.setattr(window, "_ask_update", lambda upd: True)          # Install
    window._on_update_checked(u, "", True)
    assert installs == [True]
    window._on_update_checked(None, "", True)                              # nothing new
    assert infos == [gui.tr("Brepper Dictate is up to date ({version}).", version=updater.current_version())]


def test_the_window_picture_is_taken_only_when_the_bot_may_get_it(window, app, monkeypatch):
    from PyQt6.QtGui import QImage
    grabbed = []

    class Backend:
        can_grab = True

        def active_window_id(self):
            return 4242

        def get_info(self, deep=True):
            return wm.WMInfo()

    class Screen:
        def grabWindow(self, wid):
            grabbed.append(wid)
            img = QImage(3000, 1500, QImage.Format.Format_RGB32)
            img.fill(0x336699)
            from PyQt6.QtGui import QPixmap
            return QPixmap.fromImage(img)
    monkeypatch.setattr(wm, "get_backend", lambda: Backend())
    monkeypatch.setattr(gui.QGuiApplication, "primaryScreen", lambda: Screen())
    window.cfg.update(bot_url="http://127.0.0.1:8642/v1", bot_send_screenshot=False)
    window._grab_window()
    assert grabbed == [] and window.context_image is None          # switched off: no picture at all
    window.cfg.update(bot_send_screenshot=True)
    window._grab_window()
    assert grabbed == [4242] and window.context_image.width() == 3000
    jpeg = gui.jpeg_of(window.context_image)
    from PyQt6.QtGui import QImage as Q
    small = Q.fromData(jpeg, "JPEG")
    assert jpeg[:2] == b"\xff\xd8" and (small.width(), small.height()) == (1600, 800)
    window.cfg.update(bot_url="")
    window._grab_window()
    assert window.context_image is None                               # no bot: nothing taken


def test_the_picture_and_the_thinking_level_go_to_the_bot(window, app, monkeypatch):
    from PyQt6.QtGui import QImage
    seen = []

    class FakeClient:
        def __init__(self, url, key, model, reasoning=""):
            seen.append(reasoning)

        response_id = ""

        def stream(self, messages, previous=""):
            seen.append(messages)
            yield "ok"
    monkeypatch.setattr(gui.bot, "BotClient", FakeClient)
    img = QImage(100, 50, QImage.Format.Format_RGB32)
    img.fill(0xffffff)
    window.context_image = img
    window.cfg.update(bot_url="http://x/v1", bot_send_screenshot=True, bot_reasoning="none")
    window.on_ask_bot("Was steht da?")
    window._ask_thread.join(2)
    assert seen[0] == "none"
    user = seen[1][1]["content"]
    assert user[0] == {"type": "text", "text": "Was steht da?"}
    assert user[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    for w in list(window._answers):
        w.close()


def test_a_mode_brings_its_style_and_signature_to_the_written_text_model(window, app, monkeypatch):
    from PyQt6.QtCore import QPoint
    where = _real_pointer(monkeypatch, (500, 400))
    asked = []
    monkeypatch.setattr(gui.polish, "polish", lambda cfg, raw, *ctx, mode="", **kw: asked.append((mode, kw)) or raw)
    window.cfg.update(mode="ptt", polish_enabled=True, pie_count=4, pie_slots=["mode:Email", "", "", ""],
                      polish_modes=[{"name": "Email", "instructions": "mail", "style": "Hallo du,",
                                     "signature": "Gruß"}])
    window.last_raw = ""
    window.on_press()
    where["pos"] = window._pie.centre + QPoint(0, -120)        # up: Email
    window._pie_tick()
    window.on_release()
    assert wait_for(lambda: len(window.typed) == 1, app)
    assert asked == [("mail", {"style": "Hallo du,", "signature": "Gruß"})]


def test_the_last_dictation_goes_again_through_the_place_chosen_in_its_circle(window, app, monkeypatch):
    """The corner bottom right of the circle: resting on it a second opens a
    circle of the same entries; let go on one, the last dictation goes
    again through it, without new words. Let go on the corner before it
    opened (a move out past the rim): the place chosen before counts."""
    from PyQt6.QtCore import QPoint
    import pie
    where = _real_pointer(monkeypatch, (500, 400))
    polished = []
    monkeypatch.setattr(gui.polish, "polish", lambda cfg, raw, *ctx, mode="", **kw: polished.append(mode) or f"EN: {raw}")
    window.cfg.update(mode="ptt", polish_enabled=True, pie_count=4, pie_slots=["mode:Englisch", "", "builtin:clean", ""],
                      polish_modes=[{"name": "Englisch", "instructions": "Translate into English."}])
    # Nothing dictated yet: no corner.
    window.last_raw = ""
    window.on_press()
    assert not window._pie.redo
    window.cancel_recording()
    window.on_release()
    # English chosen, then on past the rim onto the button and let go there: English, new words.
    window.last_raw = "das ist der alte text"
    window.on_press()
    assert window._pie.redo
    where["pos"] = window._pie.centre + QPoint(0, -120)       # up: English
    window._pie_tick()
    assert window._pie.segment == 0
    where["pos"] = pie.redo_spot(window._pie.centre)
    window._pie_tick()
    assert window._pie.redo_progress is not None and window._tile is None and window._pie.segment == 0
    window.on_release()
    assert wait_for(lambda: window.typed == ["EN: Hallo Welt, das ist ein Test. "], app)
    assert polished == ["Translate into English."] and window.last_raw == "Hallo Welt, das ist ein Test."
    # Rest on it a second: the circle of the last dictation, with the entries but no tiles.
    monkeypatch.setattr(core, "transcribe", lambda audio, c: pytest.fail("the last dictation needs no new words"))
    where["pos"] = QPoint(500, 400)
    window.on_press()
    where["pos"] = pie.redo_spot(window._pie.centre)
    window._pie_tick()
    window._redo_since -= pie.REDO_DWELL + 0.1
    window._pie_tick()
    assert window._tile["redo"] and window._pie.title == "Last dictation" and not window._pie.redo
    assert [m and m["name"] for m in window._pie_modes] == ["Englisch", None, "Written text", None]
    window.tracker.set_segment(0)
    window.on_release()
    assert wait_for(lambda: len(window.typed) == 2, app)
    assert window.typed[1] == "EN: Hallo Welt, das ist ein Test. " and len(polished) == 2


def test_with_pie_confirm_a_place_counts_only_after_a_short_rest_on_it(window, app, monkeypatch):
    """pie_confirm: a place fills while the pointer rests on it and counts
    after pie.CONFIRM_S; one only passed over when letting go does not, the
    place before counts. An arrow key counts at once. Off (the default):
    the place the pointer is on, as ever."""
    from PyQt6.QtCore import QPoint
    import pie
    where = _real_pointer(monkeypatch, (500, 400))
    polished = []
    monkeypatch.setattr(gui.polish, "polish", lambda cfg, raw, *ctx, mode="", **kw: polished.append(mode) or f"[{mode}] {raw}")
    window.cfg.update(mode="ptt", polish_enabled=True, pie_count=4, pie_confirm=True,
                      pie_slots=["mode:Englisch", "", "mode:Kurz", ""],
                      polish_modes=[{"name": "Englisch", "instructions": "EN"}, {"name": "Kurz", "instructions": "SHORT"}])

    def press():
        where["pos"] = QPoint(500, 400)
        window.on_press()
        return window._pie.centre

    def rest():
        seg, since = window._pending
        window._pending = (seg, since - pie.CONFIRM_S - 0.01)
        window._pie_tick()

    # Up onto English and let go at once: not yet counting, as spoken.
    c = press()
    where["pos"] = c + QPoint(0, -120)
    window._pie_tick()
    assert window._pie.pending == 0 and window._pie.segment is None
    window.on_release()
    assert wait_for(lambda: len(window.typed) == 1, app)
    assert window.typed[0] == "Hallo Welt, das ist ein Test. " and polished == []
    # Rest on English, then slip down onto "Kurz" when letting go: English.
    c = press()
    where["pos"] = c + QPoint(0, -120)
    window._pie_tick()
    rest()
    assert window._pie.segment == 0 and window._pie.pending is None
    where["pos"] = c + QPoint(0, 120)
    window._pie_tick()
    assert window._pie.segment == 0 and window._pie.pending == 2
    window.on_release()
    assert wait_for(lambda: len(window.typed) == 2, app)
    assert polished == ["EN"]
    # An arrow key counts at once, before the circle shows it too.
    press()
    window._pie_follows_pointer = False
    window.tracker.set_segment(2)
    window.on_release()
    assert wait_for(lambda: len(window.typed) == 3, app)
    assert polished == ["EN", "SHORT"]
    # Off: the place the pointer is on counts at once, as before.
    window.cfg["pie_confirm"] = False
    c = press()
    where["pos"] = c + QPoint(0, 120)
    window._pie_tick()
    assert window._pie.segment == 2 and window._pie.pending is None
    window.on_release()
    assert wait_for(lambda: len(window.typed) == 4, app)
    assert polished == ["EN", "SHORT", "SHORT"]


def test_the_bot_place_has_a_half_with_and_one_without_the_picture(window, app, monkeypatch):
    window.cfg.update(polish_enabled=False, bot_url="http://127.0.0.1:8642/v1", pie_slots=None,
                      bot_send_screenshot=True, bot_reasoning="none")
    left = gui.pie.LEFT

    def pick(*moves):
        window._pie_start()
        for dx, dy in moves:
            window.tracker.rel_move(dx, dy)
        return window._pie_stop()
    # The left place: the upper half sends the picture, the lower one not.
    assert gui.pie.upper_half(left, 4) == 1
    assert pick((-100, -30))["picture"] is True
    assert pick((-100, 30))["picture"] is False
    # Out on the arc the half stays the one the pointer left through, even
    # when the arc's piece lies in the other half.
    lower_then_up = pick((-100, 30), (-60, -150))         # ends on the arc above the upper half
    assert lower_then_up["picture"] is False and lower_then_up.get("choice")
    upper_then_down = pick((-100, -30), (-60, 150))
    assert upper_then_down["picture"] is True and upper_then_down.get("choice")
    # Back inside the circle the half follows the pointer again.
    assert pick((-100, -30), (-100, 0), (100, 60))["picture"] is False
    # An arrow key: the picture, as before.
    window._pie_start()
    window.tracker.set_segment(left)
    assert window._pie_stop()["picture"] is True
    # Without the picture setting the place is not split.
    window.cfg["bot_send_screenshot"] = False
    assert "picture" not in pick((-100, 30))

    # "Without picture" keeps the picture taken at the hotkey press out of the question.
    from PyQt6.QtGui import QImage
    seen = []

    class FakeClient:
        def __init__(self, url, key, model, reasoning=""):
            pass

        response_id = ""

        def stream(self, messages, previous=""):
            seen.append(messages)
            yield "ok"
    monkeypatch.setattr(gui.bot, "BotClient", FakeClient)
    window.cfg["bot_send_screenshot"] = True
    img = QImage(100, 50, QImage.Format.Format_RGB32)
    img.fill(0xffffff)
    window.context_image = img
    window.on_ask_bot("Setz Milch auf die Liste", "", False)
    window._ask_thread.join(2)
    assert isinstance(seen[0][-1]["content"], str)          # text only, no picture
    for w in list(window._answers):
        w.close()


def test_the_outer_arc_picks_how_long_the_bot_thinks(window, app, monkeypatch):
    window.cfg.update(polish_enabled=False, bot_url="http://127.0.0.1:8642/v1", pie_slots=None, bot_reasoning="none")
    window._pie_start()
    ask = window._pie_modes.index(next(m for m in window._pie_modes if m))     # the place on the left
    assert ask == gui.pie.LEFT
    window.tracker.rel_move(-100, 0)                       # into "Ask your bot", inside the circle
    assert window.tracker.segment == ask and window.tracker.sub is None
    window.tracker.rel_move(-150, -60)                     # further out, upper part of the left side
    assert window.tracker.sub is not None
    chosen = window._pie_stop()
    levels = [c[0] for c in gui.bot.REASONING_CHOICES]
    assert chosen["id"] == gui.pie.ASK_ID and chosen["choice"] in levels
    # The level from the arc goes to the bot instead of the setting.
    seen = []

    class FakeClient:
        def __init__(self, url, key, model, reasoning=""):
            seen.append(reasoning)

        response_id = ""

        def stream(self, messages, previous=""):
            yield "ok"
    monkeypatch.setattr(gui.bot, "BotClient", FakeClient)
    window.on_ask_bot("Frage", "medium")
    window._ask_thread.join(2)
    window.on_ask_bot("Frage")
    window._ask_thread.join(2)
    assert seen == ["medium", "none"]
    for w in list(window._answers):
        w.close()


def test_settings_have_six_pages_with_the_rare_knobs_under_advanced(app):
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG))
    assert [dlg.tabs.tabText(i) for i in range(dlg.tabs.count())] == [
        gui.tr("General"), gui.tr("Circle"), gui.tr("Written text"), gui.tr("Bot"),
        "Recall && Do it", gui.tr("Advanced")]
    advanced = dlg.tabs.widget(dlg.TAB_ADVANCED).widget()
    for w in (dlg.threshold_box, dlg.paste_key_box, dlg.local_threads_box, dlg.pl_timeout_box,
              dlg.pl_profiles_edit):
        assert advanced.isAncestorOf(w)
    general = dlg.tabs.widget(dlg.TAB_GENERAL).widget()
    for w in (dlg.key_box, dlg.provider_box, dlg.vocab_edit, dlg.history_box):
        assert general.isAncestorOf(w)
    assert dlg.tabs.widget(dlg.TAB_CIRCLE).widget().isAncestorOf(dlg.pl_ring)


def test_example_modes_show_in_the_interface_language_but_reach_the_model_as_tested(app, monkeypatch):
    import i18n
    import pie
    monkeypatch.setattr(i18n, "_lang", "de")
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG))
    dlg._show_entry(pie.mode_id("Englisch"))                 # a click on the entry
    assert dlg.entry_instr.toPlainText() == "Übersetze den Text in natürliches Englisch."
    assert dlg.values()["polish_modes"] is None              # untouched: keeps following the examples
    dlg._new_mode()
    dlg.entry_name.setText("Pirat")
    dlg._entry_renamed()
    dlg.entry_instr.setPlainText("Schreib wie ein Pirat.")
    modes = dlg.values()["polish_modes"]
    assert modes[0] == {"name": "Englisch", "instructions": pie.DEFAULT_MODES[0]["instructions"]}
    assert modes[-1] == {"name": "Pirat", "instructions": "Schreib wie ein Pirat."}
    assert pie.mode_id("Pirat") in dlg.values()["pie_slots"]  # placed on the first empty place


def test_an_own_entry_goes_to_an_agent_and_can_be_removed(app, monkeypatch):
    import pie
    cfg = dict(core.DEFAULT_CONFIG, bot_url="http://127.0.0.1:8642/v1")
    dlg = gui.SettingsDialog(cfg)
    dlg._new_mode()
    dlg.entry_name.setText("To-do")
    dlg._entry_renamed()
    dlg.entry_instr.setPlainText("Put this on my to-do list.")
    assert dlg.entry_output.isHidden() or not dlg.entry_form.isRowVisible(dlg.entry_output)
    dlg.entry_target.setCurrentIndex(dlg.entry_target.findData("bot"))
    assert dlg.entry_form.isRowVisible(dlg.entry_output)
    dlg.entry_output.setCurrentIndex(dlg.entry_output.findData(pie.OUT_TYPE))
    todo = dlg.values()["polish_modes"][-1]
    assert todo == {"name": "To-do", "instructions": "Put this on my to-do list.", "target": "bot",
                    "output": pie.OUT_TYPE}
    entry = next(e for e in pie.catalog({**cfg, "polish_modes": [todo]}) if e["name"] == "To-do")
    assert entry["backend"] == "bot" and pie.is_agent_mode(entry) and not entry.get("setup")
    # Claude not set up: the entry waits, its place stays empty while dictating.
    waiting = next(e for e in pie.catalog({**cfg, "polish_modes": [dict(todo, target="claude")]}) if e["name"] == "To-do")
    assert waiting.get("setup")
    dlg._delete_mode()
    assert all(m["name"] != "To-do" for m in dlg.values()["polish_modes"] or [])
    assert pie.mode_id("To-do") not in (dlg.values()["pie_slots"] or [])


def test_builtin_entries_say_what_they_do_and_take_own_instructions(app, monkeypatch):
    import i18n
    import pie
    monkeypatch.setattr(i18n, "_lang", "de")
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG))
    dlg._show_entry(pie.CLEAN_ID)
    assert dlg.entry_info.text() and dlg.entry_form.isRowVisible(dlg.entry_instr)
    assert not dlg.entry_form.isRowVisible(dlg.entry_name)         # a built-in keeps its name
    assert dlg.entry_instr.toPlainText() == "" and "Füllwörter" in dlg.entry_instr.placeholderText()
    dlg.entry_instr.setPlainText("Immer duzen.")
    dlg._show_entry("builtin:lang:fr")
    assert "Französisch" in dlg.entry_info.text()
    assert dlg.entry_instr.toPlainText() == "Übersetze den Text in natürliches Französisch."
    dlg.entry_instr.setPlainText(dlg.entry_instr.toPlainText() + " ")   # still the default: nothing kept
    dlg._show_entry(pie.ASK_ID)
    dlg.entry_instr.setPlainText("Antworte in zwei Sätzen.")
    saved = dlg.values()["pie_instructions"]
    assert saved == {pie.CLEAN_ID: "Immer duzen.", pie.ASK_ID: "Antworte in zwei Sätzen."}
    dlg._show_entry(pie.CLEAN_ID)                                    # shown again as written
    assert dlg.entry_instr.toPlainText() == "Immer duzen."
    dlg._new_mode()                                                  # an own entry: its usual hint
    assert dlg.entry_instr.placeholderText() == i18n.tr(gui.SettingsDialog._OWN_PLACEHOLDER)
    assert dlg.entry_form.isRowVisible(dlg.entry_name)
    cfg = dict(core.DEFAULT_CONFIG, pie_instructions=saved, bot_url="http://127.0.0.1:8642/v1")
    entries = {e["id"]: e for e in pie.catalog(cfg)}
    assert entries[pie.CLEAN_ID]["instructions"] == "Immer duzen."
    assert entries[pie.ASK_ID]["instructions"] == "Antworte in zwei Sätzen."
    assert entries["builtin:lang:fr"]["instructions"] == "Translate the text into natural French."  # as tested


def test_a_mode_for_an_agent_opens_the_answer_window_with_its_instructions(window, app, monkeypatch):
    import pie
    sent = []

    class FakeClient:
        def __init__(self, *a, **kw):
            pass

        response_id = ""

        def stream(self, messages, previous=""):
            sent.append(messages)
            yield "Erledigt."
    monkeypatch.setattr(gui.bot, "BotClient", FakeClient)
    monkeypatch.setattr(gui, "QCursor", types.SimpleNamespace(pos=lambda: gui.QPoint(300, 300)))
    window.cfg.update(bot_url="http://x/v1")
    window.on_ask_bot("Milch kaufen", backend="bot", task="Put this on my to-do list.")
    win = window._answers[-1]
    try:
        assert wait_for(lambda: win.text() == "Erledigt.", app)
        user = [m for m in sent[0] if m["role"] == "user"][0]
        text = user["content"] if isinstance(user["content"], str) else user["content"][0]["text"]
        assert text.startswith("Put this on my to-do list.") and "Milch kaufen" in text
    finally:
        win.close()


def test_a_mode_for_an_agent_can_type_its_answer_in(window, app, monkeypatch):
    class FakeClient:
        def __init__(self, *a, **kw):
            pass

        def stream(self, messages, previous=""):
            yield gui.bot.Progress("searching")
            yield "Sehr geehrte Damen und Herren"
    monkeypatch.setattr(gui.bot, "BotClient", FakeClient)
    window.cfg.update(bot_url="http://x/v1")
    assert window._agent_text("bot", "", "", "Formal.", "hallo") == "Sehr geehrte Damen und Herren"
    assert gui.task_question("", "hallo") == "hallo"


def test_a_typed_entry_says_no_at_once_when_hermes_asks(window, app, monkeypatch):
    """No window to ask in: Hermes gets a no at once, instead of the typing
    waiting until Hermes gives up on its question, and the user hears why."""
    answers, notes = [], []

    class FakeClient:
        def __init__(self, *a, **kw):
            pass

        def stream(self, messages, previous=""):
            yield gui.bot.Approval("rm -rf ~/x", "recursive delete", "r1", "q1", 1)
            yield "Das wurde abgelehnt."

        def answer_approval(self, fields, choice):
            answers.append((fields["request_id"], choice))
            return True
    monkeypatch.setattr(gui.bot, "BotClient", FakeClient)
    monkeypatch.setattr(gui.core, "notify", lambda text, **kw: notes.append(text))
    window.cfg.update(bot_url="http://x/v1")
    assert window._agent_text("bot", "", "", "", "lösch das") == "Das wurde abgelehnt."
    assert answers == [("q1", "deny")] and len(notes) == 1


def test_first_start_walks_through_the_pages(app):
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG))
    dlg.start_guided()
    assert dlg.tabs.tabBar().isHidden() and dlg.tabs.currentIndex() == dlg.TAB_GENERAL
    assert not dlg.back_btn.isEnabled()
    dlg.next_btn.click()
    assert dlg.tabs.currentIndex() == dlg.TAB_POLISH and dlg.next_btn.text() == gui.tr("Next")
    dlg.next_btn.click()
    assert dlg.tabs.currentIndex() == dlg.TAB_BOT
    dlg.bot_url.setText("http://127.0.0.1:8642/v1")
    dlg.next_btn.click()
    assert dlg.tabs.currentIndex() == dlg.TAB_CIRCLE and dlg.next_btn.text() == gui.tr("Finish")
    import pie
    assert pie.ASK_ID in dlg.pl_ring.slots                  # the bot from the step before is on the circle
    dlg.back_btn.click()
    assert dlg.tabs.currentIndex() == dlg.TAB_BOT
    dlg._go(3)
    dlg.next_btn.click()
    assert dlg.result() == gui.QDialog.DialogCode.Accepted
    assert dlg.values()["bot_url"] == "http://127.0.0.1:8642/v1"


def test_main_window_welcomes_when_nothing_can_recognise_speech(window, monkeypatch):
    """First start: the set-up (welcome.py); "I'd rather set everything up
    myself" leads to the whole set-up as before."""
    import welcome
    calls = []
    monkeypatch.setattr(window, "open_settings", lambda **kw: calls.append(kw))

    def chose(way):
        def run(dlg):
            calls.append(dlg.page())
            dlg.choice = way
            return gui.QDialog.DialogCode.Accepted
        return run
    monkeypatch.setattr(core, "provider_key", lambda cfg: "")
    monkeypatch.setattr(welcome.WelcomeDialog, "exec", chose(""))
    window.first_run()
    assert calls == ["hello"]
    monkeypatch.setattr(welcome.WelcomeDialog, "exec", chose(welcome.USE_ADVANCED))
    window.first_run()
    assert calls == ["hello", "hello", {"guided": True}]


def test_every_question_gets_its_own_window_headed_with_where_it_was_asked(window, app, monkeypatch):
    release = threading.Event()

    class SlowClient:
        def __init__(self, *a, **kw):
            pass

        response_id = ""

        def stream(self, messages, previous=""):
            yield "Erste "
            release.wait(2)
            yield "Antwort"
    monkeypatch.setattr(gui.bot, "BotClient", SlowClient)
    monkeypatch.setattr(gui, "QCursor", types.SimpleNamespace(pos=lambda: gui.QPoint(300, 300)))
    window.cfg.update(bot_url="http://x/v1")
    window.context = wm.WMInfo("brave", "Paid YouTube Collaboration | Proton Mail - Brave")
    try:
        window.on_ask_bot("Was antworte ich?")
        first = window._answers[-1]
        window.context = wm.WMInfo("thunderbird", "Angebot Müller - Mozilla Thunderbird")
        window.on_ask_bot("Und hier?")
        second = window._answers[-1]
        assert first is not second and len(window._answers) == 2
        assert (first.head_app.text(), first.head_title.full_text()) == (
            "Brave", "Paid YouTube Collaboration — Proton Mail")
        assert second.head_app.text() == "Thunderbird"
        assert second.anchor() != first.anchor()               # not stacked exactly on top of the first
        release.set()
        assert wait_for(lambda: first.text() == "Erste Antwort" and second.text() == "Erste Antwort", app)
        first.close()
        assert window._answers == [second]
    finally:
        release.set()
        for w in list(window._answers):
            w.close()


def test_a_follow_up_sends_the_whole_conversation(window, app, monkeypatch):
    sent = []
    previous_ids = []

    class FakeClient:
        def __init__(self, url, key, model, reasoning=""):
            sent.append(reasoning)

        response_id = ""

        def stream(self, messages, previous=""):
            sent.append(messages)
            previous_ids.append(previous)
            self.response_id = f"resp_{len(sent) // 2}"
            yield f"Antwort {len(sent) // 2}"
    monkeypatch.setattr(gui.bot, "BotClient", FakeClient)
    window.cfg.update(bot_url="http://x/v1", bot_send_context=True)
    window.context = wm.WMInfo("thunderbird", "Angebot Müller - Mozilla Thunderbird")
    window.on_ask_bot("Schreib eine Antwort", "low")
    win = window._answers[-1]
    try:
        assert wait_for(lambda: win.text() == "Antwort 1" and not win.busy(), app)
        win.input.setPlainText("Kürzer bitte")
        win._submit()
        assert wait_for(lambda: win.text() == "Antwort 2" and not win.busy(), app)
        second = sent[3]
        assert sent[2] == "low"                                  # the thinking level stays for the conversation
        assert "Angebot Müller" in second[0]["content"]           # the window context is still there
        assert [m["role"] for m in second[1:]] == ["user", "assistant", "user"]
        assert second[2]["content"] == "Antwort 1" and second[3]["content"] == "Kürzer bitte"
        # Dictated while this window had the focus: into its field, nothing typed elsewhere.
        window._answer_target = win
        window.on_transcribed("und freundlicher")
        assert win.input.toPlainText() == "und freundlicher" and not window.typed
        # "Ask your bot" while it had the focus: sent there as the next turn.
        window._answer_target = win
        window.on_ask_bot("Noch eine Frage")
        assert len(window._answers) == 1
        assert wait_for(lambda: win.text() == "Antwort 3", app)
        assert sent[5][-1] == {"role": "user", "content": "Noch eine Frage"}
        # Each follow-up names the answer before it, so the service carries on with what its tools found.
        assert previous_ids == ["", "resp_1", "resp_2"]
    finally:
        for w in list(window._answers):
            w.close()


def test_a_workstation_code_pasted_as_key_or_address_opens_the_link(app):
    code = "dictate://setup?server=http%3A%2F%2Fws.example.ts.net%3A8001&token=dk_abc&name=Workstation"
    for field in ("api_key_edit", "server_url_edit"):
        dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG, provider="dictate_server"))
        getattr(dlg, field).setText(code)
        assert wait_for(lambda: dlg.result() == gui.QDialog.DialogCode.Accepted, app)
        assert dlg.want_link and dlg.link_code == code
        v = dlg.values()
        assert "dictate://" not in v["server_token"] and "dictate://" not in v["server_url"]
    # The section sits at the top of General, before the speech recognition.
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG))
    page = dlg.tabs.widget(dlg.TAB_GENERAL).widget()
    assert dlg.link_btn.mapTo(page, gui.QPoint(0, 0)).y() < dlg.provider_box.mapTo(page, gui.QPoint(0, 0)).y()


def test_in_toggle_mode_the_circle_stays_until_the_second_press(window, app, monkeypatch):
    window.cfg.update(polish_enabled=True, pie_slots=None, polish_modes=[{"name": "E-Mail", "instructions": "mail"}])
    chosen = []
    monkeypatch.setattr(window, "stop_and_transcribe", lambda mode=None: chosen.append(mode))
    window.on_press()                 # first tap: recording and circle
    window.on_release()
    assert window.recording_active and window.tracker.active          # still open after letting go
    window.tracker.set_segment(0)     # the pointer went to the first place
    window.on_press()                 # second tap: written with that place
    window.on_release()
    assert not window.tracker.active and not window.recording_active
    assert chosen and chosen[0] and chosen[0]["name"] == "E-Mail"


@pytest.mark.skipif(not sys.platform.startswith("win"), reason="PrintWindow is Windows")
def test_windows_photographs_another_programs_window_as_it_is_drawn(app, caplog):
    # A real window in another process (the tests themselves run Qt offscreen,
    # whose windows have no Windows handle), as with the window you dictate into.
    import logging
    import os
    import subprocess
    caplog.set_level(logging.DEBUG, logger=core.log.name)
    script = (
        "import time\n"
        "from PyQt6.QtGui import QColor, QPalette\n"
        "from PyQt6.QtWidgets import QApplication, QWidget\n"
        "a = QApplication([])\n"
        "w = QWidget()\n"
        "p = w.palette(); p.setColor(QPalette.ColorRole.Window, QColor(200, 30, 30)); w.setPalette(p)\n"
        "w.setAutoFillBackground(True)\n"
        "w.resize(240, 160); w.show()\n"
        "for _ in range(20): a.processEvents(); time.sleep(0.05)\n"
        "print(int(w.winId()), flush=True)\n"
        "for _ in range(200): a.processEvents(); time.sleep(0.05)\n")
    proc = subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, text=True,
                            env={**os.environ, "QT_QPA_PLATFORM": "windows"})
    try:
        hwnd = int(proc.stdout.readline())
        image = gui.grab_hwnd(hwnd)
    finally:
        proc.kill()
    assert image is not None and image.width() >= 200, caplog.text
    c = image.pixelColor(image.width() // 2, image.height() // 2)
    assert c.red() > 150 and c.green() < 90           # the window's own colour, not black


def test_ask_claude_in_the_circle_asks_claude_code_and_keeps_to_it(window, app, monkeypatch):
    """"Ask Claude" opens an answer window that asks the user's Claude Code,
    its follow-ups too; "Ask your bot" stays with the bot service."""
    import claude_code
    used, models = [], []

    class FakeClaude:
        def __init__(self, cfg, reasoning="", model="", allow_once=()):
            used.append("claude")
            models.append((model, reasoning))

        response_id = ""

        def stream(self, messages, previous=""):
            self.response_id = "sess-1"
            yield "Von Claude."

    class FakeBot:
        def __init__(self, url, key, model, reasoning=""):
            used.append("bot")

        response_id = ""

        def stream(self, messages, previous=""):
            yield "Vom Bot."
    monkeypatch.setattr(claude_code, "ClaudeCodeClient", FakeClaude)
    monkeypatch.setattr(gui.bot, "BotClient", FakeBot)
    window.cfg.update(bot_url="http://x/v1")
    window.on_ask_bot("Frage", "max", True, "claude", "opus")
    win = window._answers[-1]
    try:
        assert wait_for(lambda: win.text() == "Von Claude." and not win.busy(), app)
        win.input.setPlainText("Und weiter?")
        win._submit()
        assert wait_for(lambda: len(used) == 2 and not win.busy(), app)
        window.on_ask_bot("Andere Frage")
        assert wait_for(lambda: window._answers[-1].text() == "Vom Bot.", app)
        assert used == ["claude", "claude", "bot"]
        assert models == [("opus", "max"), ("opus", "max")]              # the circle's model and level, follow-up too
    finally:
        for w in list(window._answers):
            w.close()


def test_claude_and_pi_think_as_long_as_their_setting_unless_the_circle_says(window, app, monkeypatch):
    import claude_code
    import pi_agent
    levels = []

    class Fake:
        def __init__(self, cfg, reasoning="", model="", allow_once=()):
            levels.append(reasoning)

        response_id = ""

        def stream(self, messages, previous=""):
            yield "ok"
    monkeypatch.setattr(claude_code, "ClaudeCodeClient", Fake)
    monkeypatch.setattr(pi_agent, "PiClient", Fake)
    window.cfg.update(bot_url="http://x/v1", claude_code_effort="low", pi_thinking="medium")
    try:
        for args in (("claude",), ("pi",), ("claude", "high")):
            window.on_ask_bot("Frage", args[1] if len(args) > 1 else "", True, args[0])
            assert wait_for(lambda: not window._answers[-1].busy(), app)
        assert levels == ["low", "medium", "high"]                       # the setting, the setting, the circle
        window.cfg.update(claude_code_effort="")
        window.on_ask_bot("Frage", "", True, "claude")
        assert wait_for(lambda: len(levels) == 4 and not window._answers[-1].busy(), app)
        assert levels[3] == ""                                           # Claude Code's own
    finally:
        for w in list(window._answers):
            w.close()


def test_a_conversation_goes_on_in_a_terminal_here_or_as_a_command_to_copy(window, app, monkeypatch):
    """Claude Code's session opens in a terminal on this PC; Hermes' too when
    it runs here, else its command is copied for the computer it runs on."""
    import claude_code
    import terminal
    opened = []
    monkeypatch.setattr(terminal, "open_terminal", lambda argv, cwd: opened.append((argv, cwd)) or True)
    monkeypatch.setattr(terminal, "hermes_program", lambda: "/home/u/.local/bin/hermes")
    monkeypatch.setattr(claude_code, "program", lambda: "/usr/bin/claude")

    class FakeClaude:
        response_id = ""

        def __init__(self, *a, **kw):
            pass

        def stream(self, messages, previous=""):
            self.response_id = "c-1"
            yield "Von Claude."

    class FakeBot:
        response_id = session_id = session_profile = ""

        def __init__(self, url, *a, **kw):
            pass

        def stream(self, messages, previous=""):
            self.session_id, self.session_profile = "h-1", "ben"
            yield "Vom Bot."
    monkeypatch.setattr(claude_code, "ClaudeCodeClient", FakeClaude)
    monkeypatch.setattr(gui.bot, "BotClient", FakeBot)
    try:
        window.on_ask_bot("Frage", "", True, "claude", "")
        win = window._answers[-1]
        assert wait_for(lambda: win.text() == "Von Claude." and not win.busy(), app)
        assert win.terminal_btn.isVisibleTo(win)
        win.terminal_btn.click()
        assert opened[-1] == (["/usr/bin/claude", "--resume", "c-1"], str(claude_code.WORK_DIR))

        window.cfg.update(bot_url="http://127.0.0.1:8642/p/ben/v1")          # Hermes on this computer
        window.on_ask_bot("Frage")
        win = window._answers[-1]
        assert wait_for(lambda: win.text() == "Vom Bot." and not win.busy(), app)
        win.terminal_btn.click()
        assert opened[-1][0] == ["/home/u/.local/bin/hermes", "-p", "ben", "--resume", "h-1"]

        window.cfg.update(bot_url="http://100.64.0.2:8765/v1")                 # the workstation answers
        window.on_ask_bot("Frage")
        win = window._answers[-1]
        assert wait_for(lambda: win.text() == "Vom Bot." and not win.busy(), app)
        n = len(opened)
        win.terminal_btn.click()
        assert len(opened) == n and QApplication.clipboard().text() == "hermes -p ben --resume h-1"
        assert "hermes -p ben --resume h-1" in win.status.text()
    finally:
        for w in list(window._answers):
            w.close()


def test_the_circle_sits_on_the_real_pointer(window, app, monkeypatch):
    """The dot is the pointer: its real position is read on each tick, the
    mouse counts (evdev, without the pointer's acceleration) do not count,
    and near the edge of the screen the pointer goes to the circle's centre."""
    from PyQt6.QtCore import QPoint
    monkeypatch.setattr(gui.pie, "follows_pointer", lambda: True)
    monkeypatch.setattr(gui.pie, "use_overlay", lambda: True)
    monkeypatch.setattr(gui.sys, "platform", "linux")
    where = {"pos": QPoint(5, 5)}                           # the top left corner: the circle must move in
    moved_to = []
    monkeypatch.setattr(gui.QCursor, "pos", staticmethod(lambda: QPoint(where["pos"])))
    monkeypatch.setattr(gui.QCursor, "setPos", staticmethod(lambda p: moved_to.append(QPoint(p)) or where.update(pos=QPoint(p))))
    window.cfg.update(polish_enabled=False, bot_url="http://127.0.0.1:8642/v1", pie_slots=None)
    window._pie_start()
    try:
        centre = window._pie.geometry().center()
        assert moved_to and abs(moved_to[0].x() - centre.x()) <= 1 and abs(moved_to[0].y() - centre.y()) <= 1
        window.tracker.rel_move(400, 0)                     # mouse counts: ignored
        window._pie_tick()
        assert window.tracker.segment is None
        where["pos"] = QPoint(moved_to[0].x() - 120, moved_to[0].y())     # the real pointer, 120 px to the left
        window._pie_tick()
        assert window.tracker.segment == gui.pie.LEFT and window.tracker.vector() == (-120.0, 0.0)
    finally:
        window._pie_stop()


def _real_pointer(monkeypatch, start):
    """The circle on the real pointer (X11, Windows), the pointer at start."""
    from PyQt6.QtCore import QPoint
    monkeypatch.setattr(gui.pie, "follows_pointer", lambda: True)
    monkeypatch.setattr(gui.pie, "use_overlay", lambda: True)
    monkeypatch.setattr(gui.sys, "platform", "linux")
    where = {"pos": QPoint(*start)}
    monkeypatch.setattr(gui.QCursor, "pos", staticmethod(lambda: QPoint(where["pos"])))
    monkeypatch.setattr(gui.QCursor, "setPos", staticmethod(lambda p: where.update(pos=QPoint(p))))
    return where


def test_a_click_on_a_place_picks_it_and_the_release_takes_it_after_switching_windows(window, app, monkeypatch):
    """Hold, click "Ask your bot" on the circle: the circle folds into the
    pill and the click does not reach the window under the circle. Clicks
    into other windows keep the mode; the release takes it."""
    from PyQt6.QtCore import QPoint
    where = _real_pointer(monkeypatch, (400, 300))
    done = []
    monkeypatch.setattr(window, "stop_and_transcribe", lambda mode=None: done.append(mode))
    monkeypatch.setattr(window, "_active_wid", lambda: "w")
    window.cfg.update(mode="ptt", polish_enabled=False, bot_url="http://127.0.0.1:8642/v1", pie_slots=None)
    window.on_press()
    assert window._pie.isVisible() and not window._pie._catching     # the centre lets a Ctrl+click through
    c = QPoint(window._pie.centre)
    where["pos"] = QPoint(c.x() - 120, c.y())                        # onto the place at 9 o'clock
    window._pie_tick()
    assert window.tracker.segment == gui.pie.LEFT and window._pie._catching
    window.on_click()
    assert not window._pie.isVisible() and window._pill.isVisible()
    assert window._clicks == 0                                       # a pick, not a Ctrl+click on a window
    ask = window._pie_modes[gui.pie.LEFT]
    assert window._pill.label.startswith(ask["name"])
    where["pos"] = QPoint(c.x() + 300, c.y() + 150)                  # into another window
    window.on_click()
    window.on_click_release()
    # (A bot that reads pictures: a double click there could mark an area, so the pill waits it out.)
    assert wait_for(lambda: window._pill.isVisible(), app)
    assert window._pill.anchor == where["pos"] and not window._pie.isVisible()
    assert window._pill.label.startswith(ask["name"])                # the mode stays
    window._pie_tick()
    window.press_time -= 2                                           # a real hold
    window.on_release()
    assert done and done[0]["id"] == ask["id"]
    assert not window._pill.isVisible()


def test_in_toggle_mode_the_pick_and_the_pill_work_the_same(window, app, monkeypatch):
    """Press once, click a place, click into another window, press again:
    the same as holding the key."""
    from PyQt6.QtCore import QPoint
    where = _real_pointer(monkeypatch, (400, 300))
    done = []
    monkeypatch.setattr(window, "stop_and_transcribe", lambda mode=None: done.append(mode))
    monkeypatch.setattr(window, "_active_wid", lambda: "w")
    window.cfg.update(mode="toggle", polish_enabled=False, bot_url="http://127.0.0.1:8642/v1", pie_slots=None)
    window.on_press()
    window.on_release()                                              # the key is let go: still recording
    assert window.recording_active and window._pie.isVisible()
    c = QPoint(window._pie.centre)
    where["pos"] = QPoint(c.x() - 120, c.y())
    window._pie_tick()
    window.on_click()
    assert window._pill.isVisible() and not window._pie.isVisible()
    where["pos"] = QPoint(c.x() + 300, c.y() + 150)
    window.on_click()
    window.on_press()                                                # the second press ends it
    assert done and done[0]["id"] == window._pie_modes[gui.pie.LEFT]["id"]
    assert not window._pill.isVisible() and not window.recording_active


def test_a_window_added_while_folded_flashes_the_strip_beside_the_pill(window, app, monkeypatch):
    """A double click into a window with the circle folded: the strip with
    its picture shows beside the pill for a moment, then fades away."""
    from PyQt6.QtCore import QPoint
    from PyQt6.QtGui import QImage
    where = _real_pointer(monkeypatch, (400, 300))
    wids = iter(["w-press"])
    monkeypatch.setattr(window, "_active_wid", lambda: next(wids, "w-click"))
    monkeypatch.setattr(window, "_window_picture", lambda **kw: QImage(4, 4, QImage.Format.Format_RGB32))

    class Backend:
        def get_info(self, deep=True):
            return gui.wm.WMInfo(app_name="thunderbird", window_title="Rechnung")
    monkeypatch.setattr(gui.wm, "get_backend", lambda: Backend())
    window.cfg.update(mode="ptt", polish_enabled=False, bot_url="http://127.0.0.1:8642/v1", pie_slots=None,
                      bot_send_screenshot=True)
    window.on_press()
    try:
        c = QPoint(window._pie.centre)
        where["pos"] = QPoint(c.x() + 300, c.y())
        window.on_add_window()
        assert wait_for(lambda: len(window.sources) == 1, app)
        assert window._pill.isVisible() and window._strip.isVisible() and window._strip.flashing
        assert len(window._strip.tiles) == 1 and window._strip.tiles[0][0] is not None
        window._strip._start_fade()                                  # the moment is over
        assert wait_for(lambda: not window._strip.isVisible(), app)
        assert window._pill.isVisible()
    finally:
        window._pie_stop()


def test_windows_gathered_in_a_terminal_go_in_as_picture_paths_after_the_text(window, app, monkeypatch, tmp_path):
    """Hotkey in a terminal (Claude Code there), a double click into the
    browser: no bot. The release types the dictation and, on the same line,
    the path of the browser's picture, saved as a PNG."""
    from PyQt6.QtCore import QPoint
    from PyQt6.QtGui import QImage
    where = _real_pointer(monkeypatch, (400, 300))
    monkeypatch.setattr(gui.core, "SHOTS_DIR", tmp_path / "shots")
    wids = iter(["w-term"])
    monkeypatch.setattr(window, "_active_wid", lambda: next(wids, "w-browser"))
    forced = []

    def picture(force=False):
        forced.append(force)
        image = QImage(8, 6, QImage.Format.Format_RGB32)
        image.fill(0x3366cc)
        return image
    monkeypatch.setattr(window, "_window_picture", picture)
    apps = iter(["gnome-terminal-server"])

    class Backend:
        def get_info(self, deep=True):
            return gui.wm.WMInfo(app_name=next(apps, "brave-browser"), window_title="claude")
    monkeypatch.setattr(gui.wm, "get_backend", lambda: Backend())
    monkeypatch.setattr(gui.polish, "active_window", lambda: ("gnome-terminal-server", "claude"))
    window.cfg.update(mode="ptt", polish_enabled=False, bot_url="http://127.0.0.1:8642/v1", pie_slots=None,
                      bot_send_screenshot=False)
    window.on_press()
    assert window._press_in_terminal()
    c = QPoint(window._pie.centre)
    where["pos"] = QPoint(c.x() + 300, c.y())
    window.on_click()
    window.on_click()                                                # double click into the browser
    assert wait_for(lambda: len(window.sources) == 1, app)
    assert forced[-1] is True                                        # its picture, though the bot gets none
    assert window._pie_lock is None and window._pill.label == gui.tr("Verbatim")     # no bot here
    pasted = []
    monkeypatch.setattr(gui.core, "paste_alone", lambda text, app="": pasted.append(text))
    window.press_time -= 2
    window.on_release()
    assert wait_for(lambda: pasted, app)
    shots = sorted((tmp_path / "shots").glob("window-*.png"))
    assert len(shots) == 1 and QImage(str(shots[0])).width() == 8
    # The text, a space, then the path pasted alone: Claude Code takes it as a dragged-in picture.
    assert window.typed == ["Hallo Welt, das ist ein Test. "] and pasted == [str(shots[0])]


def test_resting_on_the_pill_opens_the_circle_and_leaving_folds_it(window, app, monkeypatch):
    """A click into a window without a pick: the pill says Verbatim. The
    pointer resting on the pill opens the circle there; moving far away
    folds it again, and the release types as spoken."""
    from PyQt6.QtCore import QPoint
    where = _real_pointer(monkeypatch, (400, 300))
    done = []
    monkeypatch.setattr(window, "stop_and_transcribe", lambda mode=None: done.append(mode))
    monkeypatch.setattr(window, "_active_wid", lambda: "w")
    window.cfg.update(mode="ptt", polish_enabled=False, bot_url="http://127.0.0.1:8642/v1", pie_slots=None)
    window.on_press()
    c = QPoint(window._pie.centre)
    where["pos"] = QPoint(c.x() + 260, c.y())                        # beside the circle: a window
    window._pie_tick()
    assert not window._pie._catching
    window.on_click()
    window.on_click_release()
    assert wait_for(lambda: window._pill.isVisible(), app)            # after the double click time
    assert window._pill.label == gui.tr("Verbatim")
    where["pos"] = window._pill.geometry().center()
    window._pie_tick()                                               # resting starts
    assert not window._pie.isVisible()
    window._pill_hover_since -= 1                                    # ... and lasts
    window._pie_tick()
    assert window._pie.isVisible() and window._pie_reopened and not window._pill.isVisible()
    p = QPoint(window._pie.centre)
    where["pos"] = QPoint(p.x(), p.y() + 600)                        # far away
    window._pie_tick()
    assert not window._pie.isVisible() and window._pill.isVisible()
    where["pos"] = window._pill.geometry().center()                  # once more onto the pill, with a pick
    window._pie_lock = (gui.pie.LEFT, [], None)
    window._pill_hover_since = 0.0
    window._pie_tick()
    window._pill_hover_since -= 1
    window._pie_tick()
    assert window._pie.isVisible()
    where["pos"] = QPoint(window._pie.centre)                        # the centre now catches the click
    window._pie_tick()
    assert window._pie._catching
    window.on_click()                                                # and picks Verbatim
    assert window._pie_lock is None and window._pill.label == gui.tr("Verbatim")
    window.press_time -= 2
    window.on_release()
    assert done == [None]


def test_a_double_click_while_the_circle_is_open_brings_the_window_too(window, app, monkeypatch):
    """Two left clicks in quick succession do what the middle button does;
    one left click, or two slow ones, only switch the window."""
    from PyQt6.QtGui import QImage
    wids = iter(["w-press"])
    monkeypatch.setattr(window, "_active_wid", lambda: next(wids, "w-click"))
    monkeypatch.setattr(window, "_window_picture", lambda **kw: QImage(4, 4, QImage.Format.Format_RGB32))

    class Backend:
        def get_info(self, deep=True):
            return gui.wm.WMInfo(app_name="thunderbird", window_title="Rechnung")
    monkeypatch.setattr(gui.wm, "get_backend", lambda: Backend())
    window.cfg.update(mode="ptt", bot_url="http://x/v1", threshold=0.0, pie_slots=None)
    window.on_press()
    assert window.recording_active and window.tracker.active
    slow = QApplication.styleHints().mouseDoubleClickInterval() / 1000 + 0.1
    window.on_click()
    time.sleep(slow)
    window.on_click()                                                # too slow: no double click
    time.sleep(0.4)
    app.processEvents()
    assert window.recording_active and window.sources == []
    time.sleep(slow)
    window.on_click()
    window.on_click()                                                # double click: the window comes along
    assert wait_for(lambda: len(window.sources) == 1, app)
    assert window.recording_active
    assert window._pie_lock is None                                  # no mode is picked for the user


def test_a_drag_while_the_hotkey_is_held_brings_that_area_of_the_screen(window, app, monkeypatch):
    """A double click whose second press is held, dragged and let go: the
    area comes along as a source, with the window it lies in but not the
    text the drag marked there, and the whole window does not come too. A
    single press that drags only marks text in the window; a second press
    that wobbles is a plain double click."""
    from PyQt6.QtCore import QPoint, QRect
    from PyQt6.QtGui import QImage
    where = _real_pointer(monkeypatch, (400, 300))
    monkeypatch.setattr(window, "_active_wid", lambda: "w")
    monkeypatch.setattr(window, "_window_picture", lambda **kw: QImage(4, 4, QImage.Format.Format_RGB32))
    taken = []

    def shot(area, frozen=None):
        taken.append(QRect(area))
        return QImage(area.width(), area.height(), QImage.Format.Format_RGB32)
    monkeypatch.setattr(window, "_screen_area", shot)

    class Backend:
        can_grab = True

        def get_info(self, deep=True):
            return gui.wm.WMInfo(app_name="brave-browser", window_title="Docs", selection="dragged over",
                                 url="https://example.org/")
    monkeypatch.setattr(gui.wm, "get_backend", lambda: Backend())
    window.cfg.update(mode="ptt", bot_url="http://x/v1", bot_send_screenshot=True, threshold=0.0, pie_slots=None)
    window.on_press()
    c = QPoint(window._pie.centre)
    start = QPoint(c.x() + 300, c.y() + 50)
    slow = QApplication.styleHints().mouseDoubleClickInterval() / 1000 + 0.1
    where["pos"] = start
    window.on_click()                                                # one press, dragged: text in the window
    where["pos"] = start + QPoint(200, 120)
    window._pie_tick()
    assert window._area_band is None or not window._area_band.isVisible()
    window.on_click_release()
    window.on_click()                                                # quick, but far from the first: no double
    window.on_click_release()
    time.sleep(0.4)
    app.processEvents()
    assert window.sources == [] and window._area_pending is None and taken == []
    time.sleep(slow)
    where["pos"] = start
    window.on_click()
    window.on_click_release()
    window.on_click()                                                # second press: a double click ...
    where["pos"] = start + QPoint(200, 120)
    window._pie_tick()
    assert window._area_band is not None and window._area_band.isVisible()   # the frame shows the area
    time.sleep(0.3)
    app.processEvents()                                              # ... held: no whole window
    window.on_click_release()
    assert not window._area_band.isVisible()                         # never in its own picture
    assert wait_for(lambda: len(window.sources) == 1 and window.sources[0]["thread"] is not None
                    and not window.sources[0]["thread"].is_alive(), app)
    time.sleep(0.3)
    app.processEvents()
    assert len(window.sources) == 1
    area = window.sources[0]
    assert taken == [QRect(start.x(), start.y(), 200, 120)]
    assert area["area"] and area["image"].width() == taken[0].width()
    assert area["info"].area and area["info"].url == "https://example.org/" and area["info"].selection == ""
    assert gui.source_heading(area)[1] == gui.tr("Area") + " · Docs"
    assert window.recording_active and window._pill.isVisible()     # back beside the click
    assert "only the area" in gui.bot.context_text(area["info"])
    time.sleep(slow)
    where["pos"] = start + QPoint(250, 250)                         # beside the strip, not on it
    window.on_click()
    window.on_click_release()
    window.on_click()                                                # a double click that wobbles ...
    where["pos"] = start + QPoint(253, 252)
    window.on_click_release()
    assert wait_for(lambda: len(window.sources) == 2, app)           # ... brings the whole window
    assert window.sources[1]["wid"] == "w" and not window.sources[1].get("area")
    assert len(taken) == 1


def test_an_area_goes_to_the_bot_even_from_the_place_without_picture():
    area, win = {"image": "img", "area": True}, {"image": "img"}
    assert gui.source_picture(area, {"bot_send_screenshot": True}, picture=False) == "img"
    assert gui.source_picture(win, {"bot_send_screenshot": True}, picture=False) is None
    assert gui.source_picture(win, {"bot_send_screenshot": True}) == "img"
    assert gui.source_picture(area, {"bot_send_screenshot": False}) is None    # the bot reads no pictures


def test_the_area_in_the_pixels_of_a_scaled_screen():
    import sources
    from PyQt6.QtCore import QPoint, QRect
    assert sources.area_rect(QPoint(10, 10), QPoint(18, 40)) is None        # too narrow to be meant
    assert sources.area_rect(QPoint(50, 60), QPoint(10, 20)) == QRect(10, 20, 40, 40)
    screen = QRect(1920, 0, 1280, 720)                                      # second screen, 150 %
    assert sources.area_pixels(QRect(2020, 100, 200, 100), screen, 1920, 1080) == QRect(150, 150, 300, 150)
    assert sources.area_pixels(QRect(3100, 600, 400, 400), screen, 1920, 1080) == QRect(1770, 900, 150, 180)


def test_a_middle_click_while_the_circle_is_open_brings_one_more_window(window, app, monkeypatch):
    """Key held, a left click on another window: no cancel, nothing sent along;
    a middle click: that window's title and picture go with the question,
    the window at the press stays out."""
    from PyQt6.QtGui import QImage
    seen = []

    class FakeClient:
        def __init__(self, url, key, model, reasoning=""):
            pass

        response_id = ""

        def stream(self, messages, previous=""):
            seen.append(messages)
            yield "ok"
    monkeypatch.setattr(gui.bot, "BotClient", FakeClient)
    wids = iter(["w-press", "w-click", "w-click"])
    monkeypatch.setattr(window, "_active_wid", lambda: next(wids, "w-click"))
    pic = QImage(40, 20, QImage.Format.Format_RGB32)
    pic.fill(0x00ff00)
    monkeypatch.setattr(window, "_window_picture", lambda **kw: QImage(pic))

    class Backend:
        def get_info(self, deep=True):
            return gui.wm.WMInfo(app_name="thunderbird", window_title="Rechnung März")
    monkeypatch.setattr(gui.wm, "get_backend", lambda: Backend())
    window.cfg.update(mode="ptt", bot_url="http://x/v1", bot_send_screenshot=True, polish_enabled=True,
                      threshold=0.0, pie_slots=None)
    window.on_press()
    assert window.recording_active and window.tracker.active
    window.bridge.click.emit()                                       # left: another window, nothing more
    app.processEvents()
    time.sleep(0.3)
    app.processEvents()
    assert window.recording_active and window.sources == []          # not cancelled, not sent along
    window.bridge.add_window.emit()                                  # middle: this window comes along
    app.processEvents()
    assert window.recording_active                                   # not cancelled
    assert wait_for(lambda: len(window.sources) == 1, app)
    window.bridge.add_window.emit()                                  # the same window again: once
    app.processEvents()
    time.sleep(0.3)
    app.processEvents()
    assert len(window.sources) == 1 and window._pie.badge == 1
    assert not window._pie.isVisible() and window._pill.isVisible()  # folded into the pill beside the click
    assert window._pill.windows == 1 and "1 window" in window._pill.text()
    window._pie_reopen(window._pill.anchor)                          # the pointer rests on the pill: the circle again
    window._show_strip()                                             # the strip above the circle shows it
    assert window._strip.isVisible() and len(window._strip.tiles) == 1 and window._strip.tiles[0][1] == "Thunderbird"
    assert window._strip.tiles[0][0] is not None                     # with its picture
    window.press_time -= 2                                           # a real hold, not a Ctrl+click
    window.context = gui.wm.WMInfo(app_name="firefox", window_title="Shop")
    window.on_ask_bot("Passt die Rechnung zur Bestellung?")
    window._ask_thread.join(3)
    system, user = seen[0][0]["content"], seen[0][1]["content"]
    assert "1 window" in system and "thunderbird" in system and "firefox" not in system
    assert [p["type"] for p in user] == ["text", "image_url"]
    assert window.sources == []                                      # the next question starts afresh
    import sources
    answer_win = window._answers[-1]
    thumbs = answer_win.sources_box.findChildren(sources._Thumb)
    assert answer_win.sources_box.isVisibleTo(answer_win) and [t.number for t in thumbs] == [1]
    big = sources.show_picture(thumbs[0].tile, 1)                    # a click opens it large
    assert big is not None and "Thunderbird" in big.windowTitle()
    big.close()
    window._pie_stop()
    assert not window._strip.isVisible()
    for w in list(window._answers):
        w.close()
    window.cancel_recording()


def test_a_quick_ctrl_click_is_the_program_s_shortcut_not_a_dictation(window, app, monkeypatch):
    monkeypatch.setattr(window, "_active_wid", lambda: None)
    window.cfg.update(mode="ptt", threshold=0.0, pie_slots=None, polish_enabled=True)
    window.on_press()
    window.bridge.click.emit()
    app.processEvents()
    window.on_release()
    time.sleep(0.4)
    app.processEvents()
    assert not window.recording_active and window.transcribed == [] and window.typed == []


def test_a_click_goes_through_the_circle_to_the_window_below(app):
    o = gui.pie.PieOverlay()
    assert o.windowFlags() & gui.Qt.WindowType.WindowTransparentForInput


def test_the_corner_of_the_last_dictation_stays_in_the_square_around_the_circle(app):
    """Drawn: bottom right in the square whose sides touch the circle, one
    seam away from the circle, nothing past the square. Counted: on it, and
    a little past the square in its direction, never beside the circle."""
    from PyQt6.QtCore import QPoint
    pie = gui.pie
    e = pie.REDO_EDGE
    o = pie.PieOverlay()
    modes = [{"id": f"mode:{n}", "name": n} for n in ("A", "B", "C", "D")]
    o.show_at(modes, QPoint(700, 500), redo=True)
    img = o.grab().toImage()
    cx, cy = img.width() // 2, img.height() // 2

    def seen(dx, dy):
        return img.pixelColor(int(cx + dx), int(cy + dy)).alpha() > 0
    assert seen(e - 3, e - 3) and seen(e - 3, e * 0.5) and seen(e * 0.5, e - 3)    # the corner, to its sides
    for k in (0.3, 0.5, 0.7, 0.9, 1.0):
        assert not seen(e + 1, e * k) and not seen(e * k, e + 1)                    # nothing past the square
    assert not seen(e + 1, e + 1)
    gap = pie.REDO_EDGE + pie.SEAM / 2                                             # between circle and corner
    assert not seen(gap / 2 ** 0.5, gap / 2 ** 0.5)
    o.hide()
    c = QPoint(0, 0)
    assert pie.on_redo_spot(c, pie.redo_spot(c)) and pie.on_redo_spot(c, QPoint(int(e), int(e)))
    assert pie.on_redo_spot(c, QPoint(int(e) + 30, int(e) + 30))                    # a little past it
    assert not pie.on_redo_spot(c, QPoint(int(e) + 60, int(e) + 60))
    assert not pie.on_redo_spot(c, QPoint(int(e * 0.7), int(e * 0.7)))              # on the circle
    assert not pie.on_redo_spot(c, QPoint(int(e) + 20, 20))                         # beside it at 3 o'clock
    assert not pie.on_redo_spot(c, QPoint(20, int(e) + 20))                         # and at 6


# --- closing hides into the tray, starting again shows the window ---------------------

class _Close:
    """A QCloseEvent as the window manager sends it (spontaneous) or as Quit,
    an update or the session end send it."""
    def __init__(self, spontaneous):
        self._spontaneous, self.ignored = spontaneous, False

    def spontaneous(self):
        return self._spontaneous

    def ignore(self):
        self.ignored = True


class _Tray:
    def __init__(self, visible=True):
        self.visible = visible

    def isVisible(self):
        return self.visible


def test_closing_by_hand_hides_into_the_tray_and_says_so_once(window, monkeypatch):
    quits, notes, saved = [], [], []
    monkeypatch.setattr(gui.QApplication, "quit", lambda: quits.append(True))
    monkeypatch.setattr(core, "notify", lambda msg, urgency="normal", timeout_ms=1500: notes.append(msg))
    monkeypatch.setattr(core, "save_config", lambda c: saved.append(dict(c)))
    window.tray = _Tray()
    window.show()
    first = _Close(spontaneous=True)
    window.closeEvent(first)
    assert first.ignored and not window.isVisible() and not quits
    assert len(notes) == 1 and "background" in notes[0]
    assert saved[-1]["tray_hint_shown"] is True
    window.show()
    window.closeEvent(_Close(spontaneous=True))
    assert len(notes) == 1 and not quits                      # the notice comes once


def test_quit_from_the_menu_or_without_a_tray_quits(window, monkeypatch):
    quits = []
    monkeypatch.setattr(gui.QApplication, "quit", lambda: quits.append(True))
    monkeypatch.setattr(core, "notify", lambda *a, **kw: None)
    window.tray = _Tray()
    asked = _Close(spontaneous=False)                         # Quit, an update, the session end
    window.closeEvent(asked)
    assert not asked.ignored and quits == [True]
    window.tray = None                                        # no tray: nothing would bring it back
    window.closeEvent(_Close(spontaneous=True))
    assert quits == [True, True]
    window.tray = _Tray(visible=False)
    window.closeEvent(_Close(spontaneous=True))
    assert quits == [True, True, True]


def test_starting_again_shows_the_running_window(window, app, monkeypatch):
    monkeypatch.setattr(gui, "SHOW_SERVER", f"brepper-test-{time.monotonic_ns()}")
    shown = []
    monkeypatch.setattr(window, "show_window", lambda: shown.append(True))
    assert gui.ask_running_to_show() is False                 # nobody listens yet
    server = gui.listen_for_show(window)
    assert server.isListening()
    assert gui.ask_running_to_show() is True
    assert wait_for(lambda: shown, app)
    server.close()


# --- the workstation asks to keep this PC's dictations (store_consent.py) --------------------

def test_the_workstation_asks_to_keep_dictations_and_stops(window, app, monkeypatch):
    import store_consent
    window.cfg.update(provider="dictate_server", server_url="http://ws:8000", server_token="dk_a",
                      link={"name": "Office PC", "token": "dk_a"})
    reports, notes, questions = [], [], []
    monkeypatch.setattr(store_consent, "report", lambda cfg, yes: reports.append(yes))
    monkeypatch.setattr(window, "on_notify", lambda msg, urgency, ms: notes.append(msg))

    def ask(parent, name, answered):
        questions.append(name)
        answered(True)
    monkeypatch.setattr(store_consent, "ask", ask)
    window._on_store_request(store_consent.ASKED, window.cfg, {"store_dictations": "ask"})
    assert questions == ["Office PC"] and store_consent.wants_store(window.cfg)
    assert wait_for(lambda: reports == [True], app)
    # The workstation stops asking: a short note, and no store=1 any more.
    window._on_store_request(store_consent.STOPPED, window.cfg, {"store_dictations": "off"})
    assert not store_consent.wants_store(window.cfg) and store_consent.known(window.cfg) == {"store": "off"}
    assert len(notes) == 1 and "Office PC" in notes[0]
    # A stale "ask" that /api/privacy no longer confirms asks nothing.
    window._on_store_request(store_consent.ASKED, window.cfg, {"store_dictations": "off"})
    assert questions == ["Office PC"] and len(notes) == 1


def test_the_keep_question_counts_closing_as_no(app):
    import store_consent
    from i18n import tr
    got = []
    box = store_consent.ask(None, "Office PC", got.append)
    assert "Office PC" in box.text()
    box.reject()                      # closed without a choice
    assert got == [False]
    box = store_consent.ask(None, "Office PC", got.append)
    next(b for b in box.buttons() if b.text() == tr("Allow")).click()
    assert got == [False, True]


def test_tabs_of_one_browser_window_come_along_one_by_one(window, monkeypatch):
    front = {"wid": 7, "title": "Docs - Brave"}
    monkeypatch.setattr(window, "_active_wid", lambda: front["wid"])
    monkeypatch.setattr(window, "_active_title", lambda: front["title"])
    monkeypatch.setattr(window, "_window_picture", lambda force=False: None)
    monkeypatch.setattr(gui.wm, "get_backend", lambda: gui.wm.Backend())
    window.recording_active = True
    window.sources, window._pie_lock = [], (0, [], None)
    window._press_wid, window._press_title = 7, "Docs - Brave"
    front["title"] = "Mail - Brave"
    window._add_clicked_source()
    front["title"] = "Wiki - Brave"
    window._add_clicked_source()
    window._add_clicked_source()                           # the same tab again
    assert [s["title"] for s in window.sources] == ["Mail - Brave", "Wiki - Brave"]


def test_windows_clicked_while_dictating_a_follow_up_go_with_it(window, app, monkeypatch):
    """Dictated into an answer window's field with another window clicked
    meanwhile, then sent with Enter: that window's context and picture go
    with the follow-up. The answer window itself is no picture of its own."""
    from PyQt6.QtGui import QImage
    sent = []

    class FakeClient:
        def __init__(self, url, key, model, reasoning=""):
            pass

        response_id = ""

        def stream(self, messages, previous=""):
            sent.append(messages)
            yield "ok"
    monkeypatch.setattr(gui.bot, "BotClient", FakeClient)
    window.cfg.update(bot_url="http://x/v1", bot_send_screenshot=True, bot_send_context=True)
    window.context = wm.WMInfo("brave", "Festplatte A - Brave")
    window.on_ask_bot("Ist das eine gute Festplatte?")
    win = window._answers[-1]
    try:
        assert wait_for(lambda: win.text() == "ok" and not win.busy(), app)
        # The key goes down in the answer window: no picture of Brepper's own window.
        monkeypatch.setattr(window, "_focused_answer", lambda: win)
        monkeypatch.setattr(window, "_window_picture", lambda force=False: pytest.fail("no picture of the answer window"))
        window._answer_target = window._focused_answer()
        window._grab_window()
        assert window.context_image is None and window._source_tiles() == []
        img = QImage(100, 50, QImage.Format.Format_RGB32)
        img.fill(0xffffff)
        window.sources = [{"info": wm.WMInfo("brave", "Festplatte B - Brave"), "image": img}]
        window.on_transcribed("Und wie ist diese hier?")
        assert window.sources == [] and len(win.pending_sources) == 1
        # Named above the field while the question is still being written.
        assert win.pending.isVisibleTo(win) and "1 picture" in win.pending.text()
        assert "Festplatte B" in win.pending.text()
        win._submit()
        assert wait_for(lambda: len(sent) == 2 and not win.busy(), app)
        # Under the question in the conversation: the picture and "1 picture attached".
        assert not win.pending.isVisibleTo(win) and "thumb/asked0" in win.view.images
        assert "1 picture attached" in win.view.toPlainText()
        assert "brepper:picture/0" in win.view.toHtml()       # the picture shows, a click opens it large
        last = sent[1][-1]["content"]
        assert last[0]["text"].startswith("Und wie ist diese hier?") and "Festplatte B" in last[0]["text"]
        assert last[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
        assert win.pending_sources == []
    finally:
        for w in list(window._answers):
            w.close()


def test_the_window_at_the_press_comes_along_only_when_double_clicked(window, monkeypatch):
    """Double-clicked windows are what the question is about: the one at the
    press is one of them only when double-clicked too; an answer window of
    Brepper's never."""
    front = {"wid": 7, "title": "Shop - Brave"}
    monkeypatch.setattr(window, "_active_wid", lambda: front["wid"])
    monkeypatch.setattr(window, "_active_title", lambda: front["title"])
    monkeypatch.setattr(window, "_window_picture", lambda force=False: None)
    monkeypatch.setattr(gui.wm, "get_backend", lambda: gui.wm.Backend())
    window.recording_active = True
    window.sources, window._answer_target = [], None
    window._press_wid, window._press_title = 7, "Shop - Brave"
    window._add_clicked_source()
    assert [s["title"] for s in window.sources] == ["Shop - Brave"]
    window.sources, window._answer_target = [], object()            # pressed in an answer window
    window._add_clicked_source()
    assert window.sources == []


def test_the_circle_stays_open_while_the_pointer_goes_to_the_strip(window, app, monkeypatch):
    """Opened again from the pill, the circle folds once the pointer leaves
    it, but not on the way to the strip of windows nor on it: a tile far
    out to the side can still be clicked away."""
    import math
    from PyQt6.QtCore import QPoint
    from PyQt6.QtGui import QImage
    where = _real_pointer(monkeypatch, (700, 500))
    monkeypatch.setattr(gui.wm, "get_backend", lambda: gui.wm.Backend())
    window.cfg.update(mode="ptt", polish_enabled=False, bot_url="http://127.0.0.1:8642/v1", pie_slots=None,
                      bot_send_screenshot=True)
    window.on_press()
    try:
        pic = QImage(4, 4, QImage.Format.Format_RGB32)
        window.sources = [{"wid": n, "title": f"W{n} - Brave", "info": gui.wm.WMInfo(app_name="brave", window_title=f"W{n}"),
                           "image": pic, "thread": None} for n in range(1, 6)]
        window._pie_fold(QPoint(700, 500))
        window._pie_reopen(QPoint(700, 500))
        window._sources_changed()
        strip, c = window._strip, window._pie.geometry().center()
        assert strip.isVisible() and window._pie_reopened
        outer = strip.mapToGlobal(strip._tile_rect(4).center().toPoint())
        far = gui.pie.ring_outer(window._pie.modes, window.tracker.segment, window.tracker.path) + gui.pie.DEAD_ZONE
        assert math.hypot(outer.x() - c.x(), outer.y() - c.y()) > far     # the tile lies beyond the fold line
        segment = window.tracker.segment
        for step in (0.5, 0.8, 1.0):                 # on the way there, then on the tile
            where["pos"] = QPoint(round(c.x() + (outer.x() - c.x()) * step), round(c.y() + (outer.y() - c.y()) * step))
            window._pie_tick()
            assert window._pie.isVisible() and window._pie_open
        assert window.tracker.segment == segment     # the place picked stays
        window.on_click()
        assert [s["wid"] for s in window.sources] == [1, 2, 3, 4]
        where["pos"] = QPoint(c.x(), c.y() + 600)    # away from both: it folds as before
        window._pie_tick()
        assert not window._pie_open
    finally:
        window._pie_stop()


def test_a_click_on_a_tile_of_the_strip_takes_that_window_out(window, app, monkeypatch):
    """The pointer on a tile shows the X; a click there takes the window out
    of the question, and does not fold the circle."""
    from PyQt6.QtGui import QImage
    import sources
    where = _real_pointer(monkeypatch, (400, 300))
    monkeypatch.setattr(gui.wm, "get_backend", lambda: gui.wm.Backend())
    window.cfg.update(mode="ptt", polish_enabled=False, bot_url="http://127.0.0.1:8642/v1", pie_slots=None,
                      bot_send_screenshot=True)
    window.on_press()
    try:
        pic = QImage(4, 4, QImage.Format.Format_RGB32)
        window.sources = [{"wid": n, "title": t, "info": gui.wm.WMInfo(app_name="brave", window_title=t),
                           "image": pic, "thread": None} for n, t in ((1, "A - Brave"), (2, "B - Brave"))]
        window._sources_changed()
        strip = window._strip
        assert strip.isVisible() and len(strip.tiles) == 2
        second = strip.mapToGlobal(strip._tile_rect(1).center().toPoint())
        assert strip.tile_at(second) == 1
        where["pos"] = second
        window.on_click()
        assert [s["title"] for s in window.sources] == ["A - Brave"]
        assert window._pie.isVisible() and window._pie.badge == 1    # the circle stays open
        assert len(window._strip.tiles) == 1
        where["pos"] = strip.mapToGlobal(strip._tile_rect(0).center().toPoint())
        window.on_click()
        assert window.sources == [] and not window._strip.isVisible()
    finally:
        window._pie_stop()


def test_a_long_status_or_an_update_does_not_widen_the_main_window(window, app):
    """A mode with its pieces, an error or an update: the window keeps its
    width (it grew to fit the text and stayed that wide)."""
    window.show()
    app.processEvents()
    width = window.minimumSizeHint().width()
    for msg in ("Recording... (Ask your bot · Claude · Opus · think long)",
                "Error: the service at 127.0.0.1:8642 refused the connection after three tries"):
        window.set_status("error", msg)
        app.processEvents()
        assert window.minimumSizeHint().width() <= width
        assert window.status_label.text() == msg and window.status_label.toolTip() in ("", msg)   # smaller, or shortened
    window.update_btn.setText("Update 0.9.10+dev99")
    window.update_btn.setVisible(True)
    app.processEvents()
    assert window.minimumSizeHint().width() <= width


def test_a_conversation_is_kept_and_opens_again_where_it_was_left(window, app, monkeypatch):
    """Each answer keeps the conversation; from the history's Conversations
    tab it opens in an answer window as it was, and a follow-up carries it
    on with the same bot, from its last answer."""
    sent = []

    class FakeClient:
        def __init__(self, url, key, model, reasoning=""):
            self.response_id = ""
            self.session_id = "20261201_abc"
            self.session_profile = "default"

        def stream(self, messages, previous=""):
            sent.append((list(messages), previous))
            self.response_id = f"resp_{len(sent)}"
            yield f"Answer {len(sent)}: see [the shop](https://shop.example/a)."
    monkeypatch.setattr(gui.bot, "BotClient", FakeClient)
    window.cfg.update(bot_url="http://127.0.0.1:8642/v1", bot_send_context=True)
    window.context = wm.WMInfo("brave", "Disk A - Brave")
    window.on_ask_bot("Is this a good disk?")
    win = window._answers[-1]
    try:
        assert wait_for(lambda: not win.busy() and gui.conversations.PATH.exists(), app)
        win.input.setPlainText("And the price?")
        win._submit()
        assert wait_for(lambda: len(sent) == 2 and not win.busy(), app)
        assert wait_for(lambda: (gui.conversations.load(window.cfg) or [{}])[0].get("turns") == 2, app)
        kept = gui.conversations.load(window.cfg)
        assert len(kept) == 1
        e = kept[0]
        assert e["question"] == "Is this a good disk?" and e["app"] == "brave" and e["response_id"] == "resp_2"
        assert "Answer 1" in e["prefix"] and "And the price?" in e["prefix"] and e["text"].startswith("Answer 2")
        assert e["resume"]["kind"] == "hermes" and e["resume"]["session"] == "20261201_abc"
        win.close()
        app.processEvents()

        # The history window lists it and opens it again.
        window.open_history("conversations")
        h = window._history_win
        assert h.tabs.currentIndex() == 1 and h.talk_table.rowCount() == 1
        assert h.talk_term_btn.isEnabled() and "Answer 2" in h.talk_view.toPlainText()
        h._open_talk()
        again = window._answers[-1]
        assert again is not win and again.question.text() == "Is this a good disk?"
        assert "Answer 1" in again.view.toPlainText() and "Answer 2" in again.view.toPlainText()
        assert not again.busy() and again.text().startswith("Answer 2") and again.terminal_btn.isVisibleTo(again)
        again.input.setPlainText("Any cheaper one?")
        again._submit()
        assert wait_for(lambda: len(sent) == 3 and not again.busy(), app)
        messages, previous = sent[2]
        assert previous == "resp_2"                       # carried on from its last answer
        assert [m["role"] for m in messages][-3:] == ["user", "assistant", "user"]
        assert messages[-1]["content"] == "Any cheaper one?" and messages[-2]["content"].startswith("Answer 2")
        assert wait_for(lambda: gui.conversations.load(window.cfg)[0].get("turns") == 3, app)
        assert len(gui.conversations.load(window.cfg)) == 1           # the same conversation, not a new one
        h.close()
    finally:
        for w in list(window._answers):
            w.close()


def test_no_conversation_is_kept_with_the_history_off(window, app, monkeypatch):
    class FakeClient:
        def __init__(self, *a, **kw):
            self.response_id = ""

        def stream(self, messages, previous=""):
            yield "ok"
    monkeypatch.setattr(gui.bot, "BotClient", FakeClient)
    window.cfg.update(bot_url="http://127.0.0.1:8642/v1", history_days=0)
    window.on_ask_bot("Anything?")
    win = window._answers[-1]
    try:
        assert wait_for(lambda: not win.busy() and win.text() == "ok", app)
        app.processEvents()
        assert not gui.conversations.PATH.exists()
    finally:
        win.close()


def test_the_picture_of_the_window_asked_in_shows_at_once(window, app, monkeypatch):
    """Ask a bot with the picture of the window at the press: it shows in
    the answer window right away, before any answer."""
    from PyQt6.QtGui import QImage

    class SlowClient:
        def __init__(self, *a, **kw):
            self.response_id = ""

        def stream(self, messages, previous=""):
            time.sleep(0.3)
            yield "ok"
    monkeypatch.setattr(gui.bot, "BotClient", SlowClient)
    window.cfg.update(bot_url="http://x/v1", bot_send_screenshot=True)
    window.context = wm.WMInfo("brave", "Disk A - Brave")
    window.context_image = QImage(100, 50, QImage.Format.Format_RGB32)
    window.on_ask_bot("Is this a good disk?")
    win = window._answers[-1]
    try:
        assert win.busy() and win.sources_box.isVisibleTo(win)
        assert wait_for(lambda: not win.busy(), app)
    finally:
        win.close()


def test_remove_keeps_the_windows_from_the_next_question(window, app, monkeypatch):
    sent = []

    class FakeClient:
        def __init__(self, *a, **kw):
            self.response_id = ""

        def stream(self, messages, previous=""):
            sent.append(messages)
            yield "ok"
    monkeypatch.setattr(gui.bot, "BotClient", FakeClient)
    window.cfg.update(bot_url="http://x/v1", bot_send_screenshot=True)
    window.on_ask_bot("First?")
    win = window._answers[-1]
    try:
        assert wait_for(lambda: not win.busy(), app)
        from PyQt6.QtGui import QImage
        window.sources = [{"info": wm.WMInfo("brave", "B - Brave"), "image": QImage(10, 10, QImage.Format.Format_RGB32)}]
        window._keep_sources_for(win)
        assert win.pending.isVisibleTo(win)
        win.pending.linkActivated.emit("drop")
        assert win.pending_sources == [] and not win.pending.isVisibleTo(win)
        win.input.setPlainText("Second?")
        win._submit()
        assert wait_for(lambda: len(sent) == 2 and not win.busy(), app)
        assert sent[1][-1]["content"] == "Second?"           # no picture went along
    finally:
        win.close()


def test_a_question_sent_while_the_answer_comes_goes_right_after(window, app, monkeypatch):
    """Enter while the bot still answers: the field empties, the question is
    named above it and goes as soon as the answer is in. Two of them go as one."""
    sent = []
    gate = threading.Event()

    class SlowClient:
        def __init__(self, *a, **kw):
            self.response_id = ""

        def stream(self, messages, previous=""):
            sent.append(messages)
            if len(sent) == 1:
                gate.wait(5)
            yield f"Answer {len(sent)}"
    monkeypatch.setattr(gui.bot, "BotClient", SlowClient)
    window.cfg.update(bot_url="http://x/v1")
    window.on_ask_bot("First part?")
    win = window._answers[-1]
    try:
        assert win.busy()
        win.input.setPlainText("Second part")
        win._submit()
        win.input.setPlainText("Third part")
        win._submit()
        assert win.input.toPlainText() == "" and win.queued.isVisibleTo(win)
        assert "Second part" in win.queued.text() and len(sent) == 1
        gate.set()
        assert wait_for(lambda: len(sent) == 2 and not win.busy(), app)
        assert sent[1][-1]["content"] == "Second part\n\nThird part"
        assert not win.queued.isVisibleTo(win) and win.text() == "Answer 2"
    finally:
        gate.set()
        win.close()


def test_a_kept_question_goes_back_into_the_field_on_an_error_or_when_asked(window, app, monkeypatch):
    gate = threading.Event()

    class FailingClient:
        def __init__(self, *a, **kw):
            self.response_id = ""

        def stream(self, messages, previous=""):
            gate.wait(5)
            raise RuntimeError("service down")
            yield ""
    monkeypatch.setattr(gui.bot, "BotClient", FailingClient)
    window.cfg.update(bot_url="http://x/v1")
    window.on_ask_bot("First?")
    win = window._answers[-1]
    try:
        win.input.setPlainText("Then this")
        win._submit()
        win.queued.linkActivated.emit("back")                 # "Back into the field"
        assert win.input.toPlainText() == "Then this" and not win.queued.isVisibleTo(win)
        win._submit()
        gate.set()
        assert wait_for(lambda: win._state == "error", app)
        assert win.input.toPlainText() == "Then this"           # not lost
    finally:
        gate.set()
        win.close()


# --- a star on GitHub, asked once (star_ask.py) ---------------------------------------------
def _almost_due(path):
    """999 words on an earlier day: the next dictation today brings the line."""
    path.write_text('{"words": 999, "days": ["2000-01-01"], "state": ""}')


def test_star_line_hidden_on_a_fresh_install(window, app):
    assert not window.star_box.isVisibleTo(window)
    window.on_transcribed("eins zwei drei")
    app.processEvents()
    assert not window.star_box.isVisibleTo(window)
    assert gui.star_ask.load()["words"] == 3


def test_star_line_shows_all_its_words(window, app):
    """The main window keeps its width: the line wraps and the box is as
    tall as all its lines, none cut off at the bottom."""
    window.show()
    window._show_star(notify=False)
    for _ in range(5):
        app.processEvents()
    label = window.star_label
    assert label.heightForWidth(label.width()) >= 2 * label.fontMetrics().lineSpacing()  # it does wrap
    assert label.height() >= label.heightForWidth(label.width())
    assert window.width() < 700


def test_star_line_comes_up_once_and_the_dictation_still_goes_out(window, app, monkeypatch):
    _almost_due(gui.star_ask.PATH)
    notes = []
    monkeypatch.setattr(window, "on_notify", lambda *a: notes.append(a))
    width = window.minimumSizeHint().width()
    window.on_transcribed("Das ist ein Test")
    assert wait_for(lambda: window.typed == ["Das ist ein Test "], app)
    assert wait_for(lambda: window.star_box.isVisibleTo(window), app)
    assert len(notes) == 1
    assert window.star_later_btn.isVisibleTo(window)
    assert "1" in window.star_label.text() and "000" in window.star_label.text()
    assert window.minimumSizeHint().width() <= width          # the line wraps, the window keeps its width
    for b in (window.star_yes_btn, window.star_later_btn, window.star_no_btn):
        assert b.focusPolicy() == gui.Qt.FocusPolicy.NoFocus  # never takes the focus from the dictation
    # More dictations: no second notification.
    for _ in range(5):
        window.on_transcribed("noch ein paar Worte")
        app.processEvents()
    assert len(notes) == 1


def test_star_button_opens_github_and_ends_it(window, app, monkeypatch):
    _almost_due(gui.star_ask.PATH)
    opened = []
    monkeypatch.setattr(gui.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    monkeypatch.setattr(window, "on_notify", lambda *a: None)
    window.on_transcribed("eins")
    assert wait_for(lambda: window.star_box.isVisibleTo(window), app)
    window.star_yes_btn.click()
    assert opened == ["https://github.com/winidi/brepper-dictate"]
    assert not window.star_box.isVisibleTo(window)
    assert gui.star_ask.load()["state"] == gui.star_ask.DONE


@pytest.mark.parametrize("button,state", [("star_no_btn", "done"), ("star_later_btn", "later")])
def test_star_no_and_later(window, app, monkeypatch, button, state):
    _almost_due(gui.star_ask.PATH)
    opened = []
    monkeypatch.setattr(gui.QDesktopServices, "openUrl", lambda url: opened.append(url))
    monkeypatch.setattr(window, "on_notify", lambda *a: None)
    window.on_transcribed("eins")
    assert wait_for(lambda: window.star_box.isVisibleTo(window), app)
    getattr(window, button).click()
    assert not window.star_box.isVisibleTo(window) and opened == []
    assert gui.star_ask.load()["state"] == state


def test_star_line_back_after_a_restart_without_a_notification(app, monkeypatch, tmp_path):
    path = tmp_path / "star_ask.json"
    path.write_text('{"words": 1200, "days": ["2000-01-01", "2000-01-02"], "state": "shown"}')
    monkeypatch.setattr(gui.star_ask, "PATH", path)
    monkeypatch.setattr(history, "HISTORY_PATH", tmp_path / "history.jsonl")
    monkeypatch.setattr(gui.conversations, "PATH", tmp_path / "conversations.json")
    cfg = dict(core.DEFAULT_CONFIG, mode="toggle", threshold=0.0, provider="groq", api_key="gsk_x")
    monkeypatch.setattr(core, "load_config", lambda: dict(cfg))
    monkeypatch.setattr(core, "save_config", lambda c: None)
    monkeypatch.setattr(gui, "_make_listener", lambda *a, **kw: FakeListener())
    notes = []
    monkeypatch.setattr(gui.MainWindow, "on_notify", lambda self, *a: notes.append(a))
    win = gui.MainWindow()
    try:
        assert win.star_box.isVisibleTo(win) and win.star_later_btn.isVisibleTo(win)
        assert notes == []
    finally:
        win.hide()


def test_star_second_time_has_no_later(window, app, monkeypatch):
    gui.star_ask.PATH.write_text('{"words": 4990, "days": ["2000-01-01", "2000-01-02"], "state": "later"}')
    monkeypatch.setattr(window, "on_notify", lambda *a: None)
    window.on_transcribed("eins zwei drei vier fünf sechs sieben acht neun zehn")
    assert wait_for(lambda: window.star_box.isVisibleTo(window), app)
    assert not window.star_later_btn.isVisibleTo(window)


def test_star_failure_never_touches_the_dictation(window, app, monkeypatch):
    def boom(*a, **kw):
        raise RuntimeError("broken")
    monkeypatch.setattr(gui.star_ask, "count", boom)
    window.on_transcribed("Das kommt trotzdem an")
    assert wait_for(lambda: window.typed == ["Das kommt trotzdem an "], app)
    for _ in range(3):
        app.processEvents()
    assert not window.star_box.isVisibleTo(window)
    assert window.status_label.text() == gui.tr("Ready")


def test_closing_an_answer_window_that_waits_stops_the_turn(window, app, monkeypatch):
    """No network: the bot never answers. Closing the window takes effect at
    once and ends the turn, instead of holding it until the timeout."""
    stopped = threading.Event()
    asked = threading.Event()

    class HangingClient:
        def __init__(self, *a, **kw):
            pass

        response_id = ""

        def stream(self, messages, previous=""):
            asked.set()
            stopped.wait(10)            # like a request that gets no answer
            raise RuntimeError("Stopped.")
            yield ""

        def cancel(self):
            stopped.set()
    monkeypatch.setattr(gui.bot, "BotClient", HangingClient)
    monkeypatch.setattr(gui, "QCursor", types.SimpleNamespace(pos=lambda: gui.QPoint(300, 300)))
    window.cfg.update(bot_url="http://x/v1")
    window.on_ask_bot("Geht das ohne Netz?")
    win = window._answers[-1]
    assert asked.wait(2)
    started = time.monotonic()
    win.close()
    assert time.monotonic() - started < 0.5
    assert not win.isVisible() and window._answers == []
    assert stopped.wait(2)                  # the turn was told to stop
    assert wait_for(lambda: not win.streaming, app)


def test_bot_client_cancel_closes_the_request(monkeypatch):
    import bot

    class Resp:
        closed = False

        def close(self):
            Resp.closed = True
    c = bot.BotClient("http://x/v1")
    c._response = Resp()
    c.cancel()
    assert Resp.closed
    with pytest.raises(RuntimeError):
        c._post("/responses", {}, (1, 1))


def test_claude_without_internet_says_so_at_once(window, app, monkeypatch):
    import claude_code
    started = []

    class Never:
        def __init__(self, *a, **kw):
            started.append(1)
    monkeypatch.setattr(claude_code, "reachable", lambda timeout=3.0: False)
    monkeypatch.setattr(claude_code, "ClaudeCodeClient", Never)
    monkeypatch.setattr(gui, "QCursor", types.SimpleNamespace(pos=lambda: gui.QPoint(300, 300)))
    window.on_ask_bot("Hallo?", backend="claude")
    win = window._answers[-1]
    try:
        assert wait_for(lambda: win._state == "error", app)
        assert "internet" in win.status.text().lower() or "internet" in win.text().lower()
        assert not started                    # Claude Code was never started
    finally:
        win.close()


def test_the_circle_shows_its_centre_even_with_nothing_to_pick(window, app, monkeypatch):
    """Only speech recognition, no written text, no agent: the key still shows
    the circle (its centre), so the user sees it is recording."""
    monkeypatch.setattr(gui.pie, "use_overlay", lambda: True)
    monkeypatch.setattr(gui, "QCursor", types.SimpleNamespace(pos=lambda: gui.QPoint(400, 400),
                                                              setPos=lambda *a: None))
    window.cfg.update(polish_enabled=False, bot_url="", claude_code_enabled=False, pi_enabled=False,
                      circle_hint_shown=True)
    window._pie_start()
    try:
        assert window._pie is not None and window._pie.isVisible()
        assert window._pie.modes == [] and window._pie_modes == []
        assert gui.pie.ring_outer([], None) == gui.pie.DEAD_ZONE
        window._pie.grab()                     # paints without places
    finally:
        assert window._pie_stop() is None      # as spoken


def test_settings_say_when_ask_your_bot_waits_for_an_agent(app, monkeypatch):
    cfg = dict(core.DEFAULT_CONFIG, pie_slots=["", "", "builtin:clean", "builtin:ask"])
    dlg = gui.SettingsDialog(cfg)
    try:
        dlg.show()
        assert not dlg.ask_wait_row.isHidden()
        dlg.bot_url.setText("http://127.0.0.1:8642/v1")
        dlg.tabs.setCurrentIndex(dlg.TAB_BOT)
        dlg.tabs.setCurrentIndex(dlg.TAB_CIRCLE)
        assert dlg.ask_wait_row.isHidden()
    finally:
        dlg.close()


def test_the_bot_page_offers_what_runs_here(app, monkeypatch):
    import agent_finder
    monkeypatch.setattr(agent_finder, "scan", lambda timeout=1.0, home=None: {
        "claude": "", "pi": "", "hermes": "/usr/bin/hermes",
        "servers": [{"name": "Hermes", "url": "http://127.0.0.1:8642/v1", "key": "hk", "model": "hermes-agent",
                     "ok": True},
                    {"name": "Ollama", "url": "http://127.0.0.1:11434/v1", "key": "", "model": "", "ok": True}]})
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG))
    try:
        assert wait_for(lambda: dlg.finder_box.count() == 1, app)   # Ollama; Hermes has its own part
        assert not dlg.claude_install_row.isHidden()            # Claude Code missing: its install command
        assert "8642" in dlg.hermes_status.text() and not dlg.hermes_use_btn.isHidden()
        assert dlg.hermes_enable_btn.isHidden() and dlg.hermes_install_row.isHidden()
        dlg.hermes_use_btn.click()
        assert (dlg.bot_url.text(), dlg.bot_key.text(), dlg.bot_model.text()) == (
            "http://127.0.0.1:8642/v1", "hk", "hermes-agent")
        assert not dlg.hermes_use_btn.isEnabled()
    finally:
        dlg.close()


def test_each_agent_has_a_card_that_says_whether_it_is_here(app, monkeypatch):
    import agent_finder, claude_code, pi_agent
    monkeypatch.setattr(claude_code, "program", lambda: "")
    monkeypatch.setattr(pi_agent, "program", lambda: "")
    found = {"claude": "", "pi": "", "servers": []}
    monkeypatch.setattr(agent_finder, "scan", lambda timeout=1.0, home=None: dict(found))
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG))
    try:
        dlg.show()
        assert wait_for(lambda: not dlg._found_timer.isActive() and dlg._found is not None, app)
        assert gui.tr("not installed") in dlg.pi_pill.text() and gui.tr("not set up") in dlg.bot_pill.text()
        assert dlg.pi_enabled.isHidden() and not dlg.pi_install_note.isHidden()     # missing: how to get it
        assert dlg.claude_enabled.isHidden() and not dlg.claude_install_row.isHidden()
        found["pi"] = "/usr/bin/pi"
        dlg.look_again_btn.click()
        assert wait_for(lambda: not dlg.pi_enabled.isHidden(), app)
        assert dlg.pi_enabled.isEnabled() and dlg.pi_install_note.isHidden()
        assert gui.tr("on this computer") in dlg.pi_pill.text()
        dlg.bot_url.setText("http://127.0.0.1:11434/v1")
        assert dlg.bot_pill.text().endswith(gui.tr("set up")) and gui.tr("not set up") not in dlg.bot_pill.text()
    finally:
        dlg.close()


def test_hermes_without_its_api_is_switched_on_with_one_click(app, monkeypatch):
    import agent_finder
    monkeypatch.setattr(agent_finder, "scan", lambda timeout=1.0, home=None: {
        "claude": "", "pi": "", "hermes": "/usr/bin/hermes", "servers": []})
    calls = []

    def enable(progress=None, home=None, wait_s=0):
        progress("gateway")
        calls.append("enable")
        return {"name": "Hermes", "url": "http://127.0.0.1:8642/v1", "key": "brepper-k" * 3,
                "model": "hermes-agent", "ok": True}
    monkeypatch.setattr(agent_finder, "enable_hermes", enable)
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG))
    try:
        assert wait_for(lambda: not dlg.hermes_enable_btn.isHidden(), app)
        assert not dlg.hermes_manual.isHidden()                 # the same steps by hand, next to it
        assert "API_SERVER_ENABLED" in dlg.hermes_manual_cmds.toPlainText()
        assert dlg.bot_url.text() == ""
        dlg.hermes_enable_btn.click()
        assert wait_for(lambda: dlg.bot_url.text() == "http://127.0.0.1:8642/v1", app)
        assert calls == ["enable"] and dlg.bot_key.text() == "brepper-k" * 3
        # Written text (Email, English …) stays as it was: Hermes is offered for it, never ticked.
        assert not dlg.bot_for_polish.isHidden() and not dlg.bot_for_polish.isChecked()
        assert not dlg._polish_is_bot()
        assert dlg.hermes_manual.isHidden() and dlg.hermes_enable_btn.isHidden()
        assert "8642" in dlg.hermes_status.text()
    finally:
        dlg.close()


def test_hermes_switch_on_that_fails_says_why_and_keeps_the_way_by_hand(app, monkeypatch):
    import agent_finder
    monkeypatch.setattr(agent_finder, "scan", lambda timeout=1.0, home=None: {
        "claude": "", "pi": "", "hermes": "/usr/bin/hermes", "servers": []})

    def enable(progress=None, home=None, wait_s=0):
        raise agent_finder.HermesSetupError("hermes gateway install: no service manager")
    monkeypatch.setattr(agent_finder, "enable_hermes", enable)
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG))
    try:
        assert wait_for(lambda: not dlg.hermes_enable_btn.isHidden(), app)
        dlg.hermes_enable_btn.click()
        assert wait_for(lambda: "no service manager" in dlg.hermes_status.text(), app)
        assert not dlg.hermes_manual.isHidden() and dlg.hermes_enable_btn.isEnabled()
        assert dlg.bot_url.text() == ""
    finally:
        dlg.close()


def test_without_hermes_the_bot_page_says_how_to_install_it(app):
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG))       # conftest: nothing found here
    try:
        assert wait_for(lambda: not dlg.hermes_install_row.isHidden(), app)
        assert "hermes-agent.nousresearch.com" in dlg.hermes_install_cmd.text()
        assert dlg.hermes_enable_btn.isHidden() and dlg.hermes_use_btn.isHidden()
    finally:
        dlg.close()


def test_agent_and_circle_steps_after_the_first_dictation(app):
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG))
    try:
        dlg.start_guided(extras=True)
        assert dlg.guided_steps == [dlg.TAB_BOT, dlg.TAB_POLISH, dlg.TAB_CIRCLE]
        assert dlg.tabs.currentIndex() == dlg.TAB_BOT and dlg.next_btn.text() == gui.tr("Next")
        dlg.claude_enabled.setEnabled(True)
        dlg.claude_enabled.setChecked(True)
        dlg._go(0)
        assert dlg.next_btn.text() == gui.tr("Next")           # always Next, never "Skip"
        assert dlg.buttons.button(gui.QDialogButtonBox.StandardButton.Cancel).text() == gui.tr("Set up later")
    finally:
        dlg.close()


def test_a_new_bot_also_writes_the_text_of_the_circle(app):
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG))
    try:
        assert dlg.bot_for_polish.isHidden()                    # no bot: nothing to offer
        dlg.bot_url.setText("http://127.0.0.1:1234/v1")
        dlg.bot_model.setText("qwen")
        assert not dlg.bot_for_polish.isHidden() and dlg.bot_for_polish.isChecked()
        pc = dlg._polish_cfg()
        assert dlg.pl_enabled.isChecked() and pc["polish_backend"] == "external"
        assert pc["polish_external_url"] == "http://127.0.0.1:1234/v1" and pc["polish_external_model"] == "qwen"
        dlg.bot_for_polish.click()                              # only "Ask your bot" then
        assert not dlg.bot_for_polish.isChecked() and not dlg.pl_enabled.isChecked()
        dlg.bot_url.setText("http://127.0.0.1:11434/v1")         # the user's no stays
        assert not dlg.bot_for_polish.isChecked() and not dlg.pl_enabled.isChecked()
    finally:
        dlg.close()


def test_unticking_the_bot_for_written_text_holds_when_saved(app):
    """What Save (and Finish of the set-up) keeps, not only what the box
    shows: unticked, or the bot address removed, written text stays off and
    on its own source."""
    for url, tick, then in (("http://127.0.0.1:8642/v1", True, "untick"),       # Hermes: ticked by hand
                            ("http://127.0.0.1:1234/v1", False, "untick"),      # a model server: ticked by itself
                            ("http://127.0.0.1:1234/v1", False, "clear")):      # the address removed again
        dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG))
        try:
            dlg.bot_url.setText(url)
            if tick:
                dlg.bot_for_polish.click()
            assert dlg.bot_for_polish.isChecked() and dlg.pl_enabled.isChecked()
            if then == "untick":
                dlg.bot_for_polish.click()
            else:
                dlg.bot_url.setText("")
            saved = dlg.values()
            assert saved["polish_enabled"] is False, (url, then)
            assert saved["polish_backend"] == "builtin"
            assert saved["polish_external_url"] == core.DEFAULT_CONFIG["polish_external_url"]
        finally:
            dlg.close()


def test_hermes_is_offered_for_written_text_but_not_ticked(app):
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG))
    try:
        dlg.bot_url.setText("http://127.0.0.1:8642/v1")
        assert not dlg.bot_for_polish.isHidden() and not dlg.bot_for_polish.isChecked()
        assert not dlg.pl_enabled.isChecked()
    finally:
        dlg.close()


def test_written_text_with_its_own_model_hides_the_offer(app):
    cfg = dict(core.DEFAULT_CONFIG, polish_enabled=True, polish_backend="builtin", bot_url="http://127.0.0.1:1234/v1")
    dlg = gui.SettingsDialog(cfg)
    try:
        assert dlg.bot_for_polish.isHidden() and dlg._polish_cfg()["polish_backend"] == "builtin"
    finally:
        dlg.close()


def test_saved_bot_without_written_text_is_asked_not_switched(app):
    cfg = dict(core.DEFAULT_CONFIG, bot_url="http://127.0.0.1:1234/v1")
    dlg = gui.SettingsDialog(cfg)
    try:
        assert not dlg.bot_for_polish.isHidden() and not dlg.bot_for_polish.isChecked()
        assert not dlg.pl_enabled.isChecked()
        dlg.bot_for_polish.click()
        assert dlg.pl_enabled.isChecked() and dlg._polish_cfg()["polish_external_url"] == "http://127.0.0.1:1234/v1"
        dlg.bot_url.setText("")                                 # bot gone: its written text too
        assert dlg.bot_for_polish.isHidden() and not dlg.pl_enabled.isChecked()
    finally:
        dlg.close()


def test_qt_warnings_and_thread_errors_reach_the_log(app, monkeypatch):
    lines = []
    monkeypatch.setattr(gui.core.log, "warning", lambda fmt, *a: lines.append(fmt % a))
    monkeypatch.setattr(gui, "_QT_SEEN", {})
    from PyQt6.QtCore import QtMsgType
    for _ in range(8):
        gui._log_qt_message(QtMsgType.QtWarningMsg, None, "UpdateLayeredWindowIndirect failed")
    gui._log_qt_message(QtMsgType.QtDebugMsg, None, "chatter")
    assert len(lines) == 5 and "not logged" in lines[-1] and all("chatter" not in x for x in lines)
    errors = []
    monkeypatch.setattr(gui.core.log, "error", lambda fmt, *a, **k: errors.append(fmt % a))
    monkeypatch.setattr(gui.threading, "excepthook", lambda args: None)
    monkeypatch.setattr(gui.sys, "excepthook", lambda *a: None)
    from PyQt6.QtCore import qInstallMessageHandler
    try:
        gui.log_problems()
        t = gui.threading.Thread(target=lambda: 1 / 0, name="ask-bot")
        t.start()
        t.join()
        assert errors == ["error in thread ask-bot"]
    finally:
        qInstallMessageHandler(None)


def test_hermes_on_its_own_port_is_not_ticked_for_written_text(app, monkeypatch):
    import agent_finder
    monkeypatch.setattr(agent_finder, "hermes_url", lambda home=None: "http://127.0.0.1:8650/v1")
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG))
    try:
        dlg.bot_url.setText("http://127.0.0.1:8650/v1")
        assert not dlg.bot_for_polish.isHidden() and not dlg.bot_for_polish.isChecked()
        dlg.bot_url.setText("http://127.0.0.1:11434/v1")       # a plain model server: ticked
        assert dlg.bot_for_polish.isChecked()
    finally:
        dlg.close()


def test_an_answer_window_stays_movable_while_the_settings_are_open(window, app):
    """The settings block only the main window: an answer open meanwhile is
    not blocked by them, so it can still be dragged and asked a follow-up;
    asking for the settings a second time shows the open ones instead."""
    import answer
    from PyQt6.QtCore import QEvent, QObject

    class Watch(QObject):
        blocked = []

        def eventFilter(self, obj, event):
            if event.type() == QEvent.Type.WindowBlocked:
                self.blocked.append(obj)
            return False
    win = answer.AnswerWindow()
    win.show_at(gui.QPoint(200, 200), "Wie spät ist es?")
    watch = Watch()
    win.installEventFilter(watch)
    app.processEvents()
    seen = {}

    def inside():
        dlg = window._settings_dlg
        window.open_settings()                    # e.g. the tray menu: no second dialog
        seen["same"] = window._settings_dlg is dlg
        seen["answer blocked"] = bool(watch.blocked)
        dlg.reject()
    gui.QTimer.singleShot(50, inside)
    try:
        window.open_settings()
        assert seen["same"] and not seen["answer blocked"]
        assert window._settings_dlg is None
    finally:
        win.close()


def test_a_message_does_not_block_the_answer_windows(window, app):
    """theme.inform/ask (e.g. the result of "Test connection") block only the
    window they belong to: an open answer stays movable meanwhile."""
    import answer
    from PyQt6.QtCore import QEvent, QObject

    class Watch(QObject):
        blocked = []

        def eventFilter(self, obj, event):
            if event.type() == QEvent.Type.WindowBlocked:
                self.blocked.append(obj)
            return False
    win = answer.AnswerWindow()
    win.show_at(gui.QPoint(200, 200), "Wie spät ist es?")
    watch = Watch()
    win.installEventFilter(watch)
    app.processEvents()
    seen = {}

    def answer_it():
        box = gui.QApplication.activeModalWidget()
        seen["box"] = box is not None
        seen["answer blocked"] = bool(watch.blocked)
        if box is not None:
            box.button(gui.QMessageBox.StandardButton.Yes).click()
    gui.QTimer.singleShot(50, answer_it)
    try:
        chosen = gui.theme.ask(window, "Brepper", "Ja?")
        assert seen == {"box": True, "answer blocked": False}
        assert chosen == gui.QMessageBox.StandardButton.Yes
    finally:
        win.close()


def test_settings_and_workstation_never_open_together(window, app, monkeypatch):
    """Both block only the main window: the tray could open one while the
    other is open, and one Save would undo the other. The open one comes
    to the front instead."""
    import link_dialog
    made = []
    real = link_dialog.LinkDialog.__init__

    def counting(self, *a, **k):
        made.append(1)
        real(self, *a, **k)
    monkeypatch.setattr(link_dialog.LinkDialog, "__init__", counting)
    seen = {}

    def inside():
        window.open_link()                     # e.g. from the tray, while the settings are open
        seen["links"] = len(made)
        window._settings_dlg.reject()
    gui.QTimer.singleShot(50, inside)
    window.open_settings()
    assert seen == {"links": 0}


def test_saving_unchanged_instructions_keeps_following_the_defaults(app):
    """Save with the built-in instructions untouched stores "the defaults",
    not a copy that a later Brepper could no longer improve."""
    import polish
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG))
    try:
        v = dlg.values()
        assert v["polish_profiles"] is None and v["polish_default_instructions"] == ""
        dlg.pl_profiles_edit.setPlainText(dlg.pl_profiles_edit.toPlainText() + "\nslack = Short and casual.")
        v = dlg.values()
        assert {"match": "slack", "instructions": "Short and casual."} in v["polish_profiles"]
        assert len(v["polish_profiles"]) == len(polish.DEFAULT_PROFILES) + 1
    finally:
        dlg.close()


# --- tiles: a place of the circle that opens a circle of its own -----------------

TILE_CFG = {"polish_modes": [{"name": "Email", "instructions": "mail"}, {"name": "Short", "instructions": "s"}],
            "pie_count": 4, "pie_slots": ["tile:Mail", "mode:Short", "builtin:clean", ""],
            "pie_tiles": [{"name": "Mail", "count": 4, "slots": ["mode:Email", "builtin:lang:fr", "", ""]}]}


def test_a_tile_on_the_circle_carries_its_own_places():
    import pie
    ring = pie.ring(dict(TILE_CFG))
    assert ring[0]["tile"] and [m and m["id"] for m in ring[0]["places"]] == ["mode:Email", "builtin:lang:fr", None, None]
    assert pie.catalog(dict(TILE_CFG))[-1]["id"] == "tile:Mail"
    # never a tile in a tile, each name once, the places fit the count
    tiles = pie.tiles_for({"pie_tiles": [{"name": "Mail", "count": 6, "slots": ["tile:Other", "mode:Email"]},
                                         {"name": "Mail", "count": 4, "slots": []}, {"name": " ", "slots": []}, "junk"]})
    assert tiles == [{"name": "Mail", "count": 6, "slots": ["", "mode:Email", "", "", "", ""]}]
    # a tile with nothing usable in it is an empty place
    empty = dict(TILE_CFG, pie_tiles=[{"name": "Mail", "count": 4, "slots": ["mode:Gone", "", "", ""]}])
    assert pie.ring(empty)[0] is None


def test_the_circle_editor_makes_fills_renames_and_removes_tiles(app):
    import pie
    ed = pie.RingEditor(dict(core.DEFAULT_CONFIG, polish_modes=[{"name": "Email", "instructions": "m"}]))
    ed.resize(600, 600)
    assert ed.add_tile("Mail") == "tile:Mail" and "tile:Mail" in ed.slot_ids()     # on the first empty place
    main = list(ed.slots)
    ed.show_tile("Mail")
    assert ed.open_tile == "Mail" and ed.slots == [""] * 6 and ed.shown_count() == 6
    assert not any(e.get("tile") for e in ed._entries())                            # no tile in a tile
    ed.slots = pie.drop(ed.slots, "mode:Email", 1)
    ed.set_count(4)
    assert ed.shown_count() == 4 and ed.count() == pie.place_count(ed.cfg)          # the circle keeps its places
    ed.show_tile(None)
    assert ed.slots == main and ed.placed("mode:Email")
    ed.rename_tile("Mail", "Post")
    assert "tile:Post" in ed.slot_ids()
    assert ed.tiles_out() == [{"name": "Post", "count": 4, "slots": ["", "mode:Email", "", ""]}]
    ed.rename("mode:Email", "mode:E-Mail")                                          # a mode renamed: in the tile too
    assert ed.tiles_out()[0]["slots"][1] == "mode:E-Mail"
    ed.remove_tile("Post")
    assert ed.tiles_out() == [] and "tile:Post" not in ed.slot_ids()


def test_the_circle_editor_groups_its_entries_and_finds_them(app):
    """Next to the circle: own entries, tiles, skills, webhooks and the
    built-in ones, each group under its square button; the search keeps
    what matches. Narrow, the entries go below the circle."""
    import pie
    modes = [{"name": "E-Mail", "instructions": "m"},
             {"name": "Recherche", "instructions": "r", "target": "claude", "skill": "research"},
             {"name": "Licht an", "instructions": "", "target": "webhook", "webhook": "http://ha.local/api/webhook/a"}]
    ed = pie.RingEditor(dict(core.DEFAULT_CONFIG, polish_modes=modes,
                             pie_tiles=[{"name": "Haus", "count": 4, "slots": [""] * 4}]))
    ed.resize(900, 600)
    ed.show()                                   # a hidden widget gets its size only when shown
    group = {e["name"]: ed.group_of(e) for _, e in ed.chips}
    assert (group["E-Mail"], group["Haus"], group["Recherche"], group["Licht an"], group[gui.tr("Written text")]) == (
        "own", "tile", "skill", "webhook", "builtin")
    names = [e["name"] for _, e in ed.chips]
    assert names.index("E-Mail") < names.index("Haus") < names.index("Recherche") < names.index("Licht an")
    assert all(r.left() > ed._centre().x() + ed.R for r, _ in ed.chips)            # right of the circle
    ed.search.setText("MAIL")
    assert [e["name"] for _, e in ed.chips] == ["E-Mail"]
    ed.search.setText("nichts dergleichen")
    assert ed.chips == [] and ed._none_at is not None
    ed.search.setText("")
    ed.resize(500, 600)
    assert all(r.top() > 2 * ed.R for r, _ in ed.chips)                             # narrow: below it
    ed.hide()


def test_the_old_style_and_signature_move_into_the_entries():
    import pie
    cfg = dict(core.DEFAULT_CONFIG, polish_style="So schreibe ich.", polish_signature="Gruß\nAnna",
               polish_modes=[{"name": "Email", "instructions": "mail {signature}"},
                             {"name": "Kurz", "instructions": "short"},
                             {"name": "Frag", "instructions": "", "target": "claude"}])
    assert pie.move_style_into_entries(cfg)
    email, short, ask = cfg["polish_modes"]
    assert (email["style"], email["signature"]) == ("So schreibe ich.", "Gruß\nAnna")
    assert short["style"] == "So schreibe ich." and "signature" not in short    # it never asked for one
    assert "style" not in ask                                                     # an agent writes its own way
    assert cfg["pie_styles"][pie.CLEAN_ID] == "So schreibe ich."
    assert cfg["polish_style"] == cfg["polish_signature"] == ""
    assert not pie.move_style_into_entries(cfg)                                   # once
    ring = {e["id"]: e for e in pie.catalog(cfg)}
    assert ring["mode:Email"]["signature"] == "Gruß\nAnna" and ring[pie.CLEAN_ID]["style"] == "So schreibe ich."


def test_an_entry_card_has_style_and_signature_for_the_written_text_model(app):
    import pie
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG, polish_enabled=True,
                                  polish_modes=[{"name": "Email", "instructions": "mail"},
                                                {"name": "Frag", "instructions": "", "target": "claude"}]))
    dlg._show_entry("mode:Email")
    assert not dlg.entry_style.isHidden() and not dlg.entry_signature.isHidden()
    dlg.entry_style.setPlainText("So schreibe ich.")
    dlg.entry_signature.setPlainText("Gruß\nAnna")
    dlg._show_entry("mode:Frag")
    assert dlg.entry_style.isHidden() and dlg.entry_signature.isHidden()         # an agent: not read
    dlg._show_entry(pie.CLEAN_ID)
    assert not dlg.entry_style.isHidden() and dlg.entry_signature.isHidden()
    dlg.entry_style.setPlainText("Locker.")
    v = dlg.values()
    email = next(m for m in v["polish_modes"] if m["name"] == "Email")
    assert (email["style"], email["signature"]) == ("So schreibe ich.", "Gruß\nAnna")
    assert v["pie_styles"] == {pie.CLEAN_ID: "Locker."}
    assert "polish_style" not in v and not hasattr(dlg, "pl_style_edit")


def test_the_buttons_that_add_entries_head_their_groups(app):
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG, polish_enabled=True))
    for b in (dlg.add_own_btn, dlg.add_tile_btn, dlg.add_skills_btn, dlg.add_webhooks_btn):
        assert dlg.pl_ring.isAncestorOf(b) and b.objectName() == "addEntry" and not b.text().startswith("+")
    dlg._new_tile()
    assert dlg.add_tile_btn.isHidden()                                               # no tile in a tile
    dlg.tile_back.click()
    assert not dlg.add_tile_btn.isHidden()


def test_settings_make_a_tile_name_it_fill_it_and_save_it(app):
    import pie
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG, polish_enabled=True, pie_count=6))
    dlg._new_tile()
    assert dlg.pl_ring.open_tile == gui.tr("Tile") and not dlg.tile_bar.isHidden()
    dlg.entry_name.setText("Mail")
    dlg._entry_renamed()
    assert dlg.pl_ring.open_tile == "Mail" and dlg.tile_crumb.text().endswith("Mail")
    dlg.pl_ring.slots = pie.drop(dlg.pl_ring.slots, pie.CLEAN_ID, 0)
    dlg.pie_count_box.setCurrentIndex(dlg.pie_count_box.findData(8))                # the tile's places, not the circle's
    dlg.tile_back.click()
    assert dlg.pl_ring.open_tile is None and dlg.tile_bar.isHidden()
    assert dlg.pie_count_box.currentData() == pie.place_count(dlg.cfg)
    v = dlg.values()
    assert v["pie_tiles"] == [{"name": "Mail", "count": 8, "slots": [pie.CLEAN_ID] + [""] * 7}]
    assert "tile:Mail" in v["pie_slots"] and v["pie_count"] == 6
    dlg._show_entry("tile:Mail")
    assert dlg.entry_delete.text() == gui.tr("Remove this tile")
    dlg._delete_mode()
    assert dlg.values()["pie_tiles"] == [] and "tile:Mail" not in dlg.values()["pie_slots"]


def _tile_window(window, monkeypatch):
    from PyQt6.QtCore import QPoint
    where = _real_pointer(monkeypatch, (600, 450))
    done = []
    monkeypatch.setattr(window, "stop_and_transcribe", lambda mode=None: done.append(mode))
    monkeypatch.setattr(window, "_active_wid", lambda: "w")
    window.cfg.update(mode="ptt", polish_enabled=True, **TILE_CFG)
    window.on_press()
    return where, done, QPoint(window._pie.centre)


def test_resting_on_a_tile_opens_its_circle_and_leaving_it_brings_the_circle_back(window, app, monkeypatch):
    """The pointer rests on the tile: its edge fills, then its circle opens
    around the pointer with the tile's entries. Out of that circle the
    circle of before is back where it was. The release takes an entry of
    the tile."""
    from PyQt6.QtCore import QPoint
    where, done, c = _tile_window(window, monkeypatch)
    where["pos"] = QPoint(c.x(), c.y() - 120)                        # onto the tile at 12 o'clock
    window._pie_tick()
    assert window._tile is None and window._tile_seg == 0           # resting starts
    window._tile_since -= gui.pie.TILE_DWELL / 2
    window._pie_tick()
    assert 0.4 < window._pie.tile_progress < 1                      # the edge fills
    window._tile_since -= gui.pie.TILE_DWELL
    window._pie_tick()
    assert window._tile is not None and window._pie.title == "Mail"
    t = QPoint(window._pie.centre)
    assert (t - where["pos"]).manhattanLength() <= 2                # around the pointer
    assert [m and m["id"] for m in window._pie_modes] == ["mode:Email", "builtin:lang:fr", None, None]
    where["pos"] = QPoint(t.x() + gui.pie.RING + gui.pie.TILE_LEAVE + 20, t.y())   # out of it
    window._pie_tick()
    assert window._tile is None and window._pie.centre == c and window._pie.title == ""
    assert window._pie_modes[0]["id"] == "tile:Mail"
    where["pos"] = QPoint(c.x(), c.y() - 120)                        # once more ...
    window._pie_tick()
    window._tile_since -= gui.pie.TILE_DWELL + 0.1
    window._pie_tick()
    t = QPoint(window._pie.centre)
    where["pos"] = QPoint(t.x(), t.y() - 120)                        # ... onto Email in the tile
    window._pie_tick()
    assert window._mode_label(window.tracker.segment, [], None) == "Mail · Email"
    window.press_time -= 2
    window.on_release()
    assert done and done[-1]["id"] == "mode:Email" and window._tile is None


def test_the_circle_of_the_last_dictation_opens_tiles_and_keeps_the_arcs(window, app, monkeypatch):
    """In the circle of the last dictation tiles open too: let go in a
    tile's circle and the last dictation goes through its entry. Out of
    that tile's circle the circle of the last dictation is back, ◀ in its
    centre all along. Out on the arcs of "Ask your bot" the pointer is
    still in the circle, it does not go back."""
    from PyQt6.QtCore import QPoint
    pie = gui.pie
    window.cfg.update(bot_url="http://127.0.0.1:8642/v1")
    window.last_raw = "der alte text"
    TILE_CFG_ASK = dict(TILE_CFG, pie_slots=["tile:Mail", "mode:Short", "builtin:clean", "builtin:ask"])
    monkeypatch.setitem(globals(), "TILE_CFG", TILE_CFG_ASK)
    where, done, c = _tile_window(window, monkeypatch)
    assert window._pie.redo and not window._pie.again

    def open_last():
        where["pos"] = pie.redo_spot(c)
        window._pie_tick()
        window._redo_since -= pie.REDO_DWELL + 0.1
        window._pie_tick()
        return QPoint(window._pie.centre)
    r = open_last()
    assert window._tile["redo"] and window._pie.again and window._pie.title == "Last dictation"
    assert [m and m["id"] for m in window._pie_modes] == ["tile:Mail", "mode:Short", "builtin:clean", pie.ASK_ID]
    # Out on the arcs of "Ask your bot", past where the circle used to go back.
    where["pos"] = r + QPoint(-120, 0)
    window._pie_tick()
    where["pos"] = r + QPoint(-(pie.RING + pie.TILE_LEAVE + 26), -20)
    window._pie_tick()
    assert window._tile is not None and window._tile["redo"] and window.tracker.segment == pie.LEFT
    assert window.tracker.path
    # The tile Mail in it: its circle, still the last dictation.
    where["pos"] = r + QPoint(0, -120)
    window._pie_tick()
    window._tile_since -= pie.TILE_DWELL + 0.1
    window._pie_tick()
    assert window._tile["parent"]["redo"] and window._pie.again and window._pie.title == "Last dictation › Mail"
    t = QPoint(window._pie.centre)
    where["pos"] = t + QPoint(pie.RING + pie.TILE_LEAVE + 20, 0)        # out of it: the last dictation's circle
    window._pie_tick()
    assert window._tile["redo"] and "parent" not in window._tile and window._pie.centre == r
    assert window._pie.title == "Last dictation" and window._pie.again
    where["pos"] = r + QPoint(0, -120)                                    # Mail again, and Email in it
    window._pie_tick()
    window._tile_since -= pie.TILE_DWELL + 0.1
    window._pie_tick()
    t = QPoint(window._pie.centre)
    where["pos"] = t + QPoint(0, -120)
    window._pie_tick()
    window.press_time -= 2
    window.on_release()
    assert done and done[-1]["id"] == "mode:Email" and window._redo_text == "der alte text"
    assert window._tile is None


def test_a_click_opens_a_tile_at_once_and_a_tile_never_opened_types_as_spoken(window, app, monkeypatch):
    from PyQt6.QtCore import QPoint
    where, done, c = _tile_window(window, monkeypatch)
    where["pos"] = QPoint(c.x(), c.y() - 120)
    window._pie_tick()
    window.on_click()                                                # no waiting
    assert window._tile is not None and window._pie.isVisible()
    assert window._pill is None or not window._pill.isVisible()
    where["pos"] = QPoint(window._pie.centre)                        # the centre of the tile's circle
    window._pie_tick()
    window.press_time -= 2
    window.on_release()
    assert done == [None]                                            # as spoken
    window.on_press()
    c = QPoint(window._pie.centre)
    where["pos"] = QPoint(c.x(), c.y() - 120)                        # on the tile, let go before it opens
    window._pie_tick()
    window.press_time -= 2
    window.on_release()
    assert done == [None, None]


def test_a_pick_in_a_tile_survives_the_pill(window, app, monkeypatch):
    """A click on an entry of a tile folds into the pill with the tile's
    name; resting on the pill opens the tile's circle again, and leaving it
    folds it back with the pick."""
    from PyQt6.QtCore import QPoint
    where, done, c = _tile_window(window, monkeypatch)
    where["pos"] = QPoint(c.x(), c.y() - 120)
    window._pie_tick()
    window.on_click()
    t = QPoint(window._pie.centre)
    where["pos"] = QPoint(t.x() + 120, t.y())                        # French, at 3 o'clock of the tile
    window._pie_tick()
    window.on_click()
    assert window._pill.isVisible() and window._pill.label == "Mail · " + gui.tr("French")
    where["pos"] = window._pill.geometry().center()
    window._pie_tick()
    window._pill_hover_since -= 1
    window._pie_tick()
    assert window._pie.isVisible() and window._pie.title == "Mail"
    p = QPoint(window._pie.centre)
    where["pos"] = QPoint(p.x(), p.y() + 600)                        # far away: folds, the pick stays
    window._pie_tick()
    assert window._pill.isVisible() and window._pill.label == "Mail · " + gui.tr("French")
    window.press_time -= 2
    window.on_release()
    assert done and done[-1]["id"] == "builtin:lang:fr"


# --- skills of the agents as entries ---------------------------------------------

def _skill(root, rel, text):
    path = root / rel / "SKILL.md"
    path.parent.mkdir(parents=True)
    path.write_text(text, encoding="utf-8")


def test_skills_are_read_from_their_folders(tmp_path):
    import skills
    _skill(tmp_path, ".claude/skills/mail-triage", '---\nname: mail-triage\ndescription: "Sort the inbox."\n---\nbody')
    _skill(tmp_path, ".claude/skills/synced/x/docx", "---\nname: docx\ndescription: >\n  Word files,\n  made and read.\n---\n")
    _skill(tmp_path, ".claude/skills/plain", "no front matter")
    _skill(tmp_path, ".hermes/skills/email/inbox", "---\nname: inbox\ndescription: Mail.\n---\n")
    _skill(tmp_path, ".hermes/skills/.archive/old", "---\nname: old\ndescription: gone\n---\n")
    _skill(tmp_path, "elsewhere/linked", "---\nname: linked\ndescription: In from elsewhere.\n---\n")
    link, there = tmp_path / ".hermes" / "skills" / "linked", tmp_path / "elsewhere" / "linked"
    try:
        link.symlink_to(there)
    except OSError:                     # Windows allows that to administrators only; a junction does the same for a folder
        import _winapi
        _winapi.CreateJunction(str(there), str(link))
    assert skills.claude_skills(tmp_path) == [
        {"name": "docx", "description": "Word files, made and read.", "category": ""},
        {"name": "mail-triage", "description": "Sort the inbox.", "category": ""},
        {"name": "plain", "description": "", "category": ""}]
    assert skills.folder_skills(tmp_path / ".hermes" / "skills", category_from_parent=True) == [
        {"name": "inbox", "description": "Mail.", "category": "email"},
        {"name": "linked", "description": "In from elsewhere.", "category": ""}]
    entry = skills.entry_for("claude", {"name": "docx"}, "docx 2")
    assert entry["name"] == "docx 2" and entry["skill"] == "docx" and entry["target"] == "claude"
    assert "docx" in entry["instructions"]


def test_hermes_skills_come_from_its_api_or_else_from_hermes_itself(tmp_path, monkeypatch):
    """Hermes from 2026-09-11 to 0.23.5 answers GET /v1/skills with an error:
    on this computer the hermes program lists them; elsewhere a note says to
    update."""
    import skills
    cfg = {"bot_url": "http://127.0.0.1:8642/v1", "bot_key": "k"}
    asked = []
    monkeypatch.setattr(skills, "is_hermes", lambda url, key: asked.append(url) or False)
    assert skills.hermes_skills(cfg) is None and asked == ["http://127.0.0.1:8642/v1"]   # not Hermes
    monkeypatch.setattr(skills, "is_hermes", lambda url, key: True)
    monkeypatch.setattr(skills, "hermes_api_skills", lambda url, key: [{"name": "web", "description": "", "category": ""}])
    assert skills.hermes_skills(cfg) == ([{"name": "web", "description": "", "category": ""}], "")
    monkeypatch.setattr(skills, "hermes_api_skills", lambda url, key: None)           # its list fails
    monkeypatch.setattr(skills, "hermes_cli_skills", lambda profile, home: [{"name": profile, "description": "", "category": ""}])
    assert skills.hermes_skills(dict(cfg, bot_url="http://127.0.0.1:8642/p/anna/v1"))[0][0]["name"] == "anna"
    remote = skills.hermes_skills(dict(cfg, bot_url="https://hermes.example.org/v1"))
    assert remote[0] == [] and "0.23.6" in remote[1]


def test_the_hermes_program_s_list_is_read_with_descriptions(tmp_path, monkeypatch):
    import agent_finder
    import skills
    table = ("                Installed Skills (enabled only)\n"
             "┏━━━━━━━━━━━━━━━┳━━━━━━━━━━┳━━━━━━━━━┓\n"
             "┃ Name          ┃ Category ┃ Status  ┃\n"
             "┡━━━━━━━━━━━━━━━╇━━━━━━━━━━╇━━━━━━━━━┩\n"
             "│ mom-test      │          │ enabled │\n"
             "│ docx          │ office   │ enabled │\n"
             "└───────────────┴──────────┴─────────┘\n"
             "0 hub-installed, 1 builtin, 1 local — 2 enabled shown\n")
    assert skills.parse_skill_table(table) == [{"name": "mom-test", "description": "", "category": ""},
                                               {"name": "docx", "description": "", "category": "office"}]
    _skill(tmp_path, "skills/office/docx", "---\nname: docx\ndescription: Word files.\n---\n")
    ran = []

    class Done:
        returncode, stdout = 0, table
    monkeypatch.setattr(agent_finder, "hermes_program", lambda: "/bin/hermes")
    monkeypatch.setattr(skills.subprocess, "run", lambda args, **kw: ran.append((args, kw["env"]["COLUMNS"])) or Done)
    got = skills.hermes_cli_skills("default", tmp_path)
    assert ran == [(["/bin/hermes", "skills", "list", "--enabled-only"], "400")]
    assert got == [{"name": "docx", "description": "Word files.", "category": "office"},
                   {"name": "mom-test", "description": "", "category": ""}]
    skills.hermes_cli_skills("anna", tmp_path)
    assert ran[-1][0][:3] == ["/bin/hermes", "-p", "anna"]
    assert skills.hermes_profile("http://127.0.0.1:8642/p/anna/v1") == "anna"
    assert skills.hermes_profile("http://127.0.0.1:8642/v1") == "default"


def test_skills_window_searches_ticks_and_fills_a_new_tile(app, monkeypatch):
    import pie
    import skills_dialog
    found = [{"target": "bot", "label": "Hermes", "skills": [], "note": "not the bot"},
             {"target": "claude", "label": "Claude Code", "note": "",
              "skills": [{"name": f"s{i}", "description": "mail" if i % 2 else "web", "category": ""} for i in range(8)]}]
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG, polish_enabled=True, pie_count=6))

    def fake_exec(self):
        self._fill(found)
        assert self.agent_box.currentIndex() == 1                             # the first agent that can
        self.search.setText("mail")
        assert self.list.count() == 4
        for i in range(self.list.count()):
            self.list.item(i).setCheckState(gui.Qt.CheckState.Checked)
        self.search.setText("")
        self.list.item(0).setCheckState(gui.Qt.CheckState.Checked)            # s0 too, ticks kept across searches
        assert self.add_btn.isEnabled()
        self._accept()
        return gui.QDialog.DialogCode.Accepted
    monkeypatch.setattr(skills_dialog.SkillsDialog, "start", lambda self, cfg: None)
    monkeypatch.setattr(skills_dialog.SkillsDialog, "exec", fake_exec)
    dlg._add_skills()
    assert dlg.pl_ring.open_tile == "Claude Code"
    v = dlg.values()
    tile = v["pie_tiles"][0]
    assert tile["name"] == "Claude Code" and tile["count"] == 6
    assert tile["slots"][:5] == ["mode:s0", "mode:s1", "mode:s3", "mode:s5", "mode:s7"]
    made = {m["name"]: m for m in v["polish_modes"] if m.get("skill")}
    assert made["s3"] == {"name": "s3", "target": "claude", "skill": "s3",
                          "instructions": gui.tr("Use your skill \"{skill}\" for what follows.", skill="s3")}
    assert "tile:Claude Code" in v["pie_slots"]
    assert pie.ring(dict(dlg.cfg, **v))  # the circle can be built from it


def test_a_skill_entry_asks_claude_code_with_the_users_own_setup(window, app, monkeypatch):
    import claude_code
    made = []

    class FakeClaude:
        def __init__(self, cfg, *a, **kw):
            made.append(cfg.get("claude_code_own_setup"))

        def stream(self, messages, previous=""):
            yield "ok"
    monkeypatch.setattr(claude_code, "ClaudeCodeClient", FakeClaude)
    monkeypatch.setattr(claude_code, "reachable", lambda timeout=3.0: True)
    window.cfg.update(claude_code_own_setup=False)
    assert window._agent_text("claude", "", "", "Use your skill \"docx\".", "hallo", own=True) == "ok"
    assert window._agent_text("claude", "", "", "Formal.", "hallo") == "ok"
    assert made == [True, False] and window.cfg["claude_code_own_setup"] is False
    entry = gui.pie.mode_entry({"claude_code_enabled": True}, {"name": "docx", "target": "claude", "skill": "docx"}, "docx")
    assert entry["skill"] == "docx"


def test_switching_the_bot_to_hermes_here_works_without_typing_its_key(app, monkeypatch):
    """Hermes on this computer typed in as the bot: its key comes from its
    own .env, a model name from the server before is replaced by Hermes'
    only one when testing, and written text, which followed the old bot,
    stays on that model instead of going through the agent."""
    import agent_finder
    monkeypatch.setattr(agent_finder, "hermes_url", lambda home=None: "http://127.0.0.1:8642/v1")
    monkeypatch.setattr(agent_finder, "hermes_key", lambda home=None: "hermes-key")
    cfg = dict(core.DEFAULT_CONFIG, bot_url="http://127.0.0.1:8080/v1", bot_model="qwen4", polish_enabled=True,
               polish_backend="external", polish_external_url="http://127.0.0.1:8080/v1", polish_external_model="qwen4")
    dlg = gui.SettingsDialog(cfg)
    try:
        assert dlg.bot_for_polish.isChecked()                    # written text follows the bot
        dlg.bot_url.setText("")
        for ch in "http://127.0.0.1:8642/v1":                     # typed, one key at a time
            dlg.bot_url.setText(dlg.bot_url.text() + ch)
        assert dlg.bot_key.text() == "hermes-key"
        assert not dlg.bot_for_polish.isChecked()
        pc = dlg._polish_cfg()
        assert pc["polish_enabled"] and pc["polish_external_url"] == "http://127.0.0.1:8080/v1"
        assert pc["polish_external_model"] == "qwen4"
        tested, shown = [], []
        monkeypatch.setattr(gui.bot, "test_connection", lambda url, key, model: tested.append(model) or (
            (True, "up") if model == "hermes-agent" else (False, "no model")))
        monkeypatch.setattr(agent_finder, "probe", lambda url, key="", timeout=1.0: ("ok", ["hermes-agent"]))
        monkeypatch.setattr(gui.theme, "inform", lambda *a: shown.append("ok"))
        monkeypatch.setattr(gui.theme, "warn", lambda *a: shown.append("warn"))
        dlg.on_test_bot()
        assert tested == ["qwen4", "hermes-agent"] and dlg.bot_model.text() == "hermes-agent" and shown == ["ok"]
        assert dlg.values()["polish_external_url"] == "http://127.0.0.1:8080/v1"
    finally:
        dlg.close()


def test_a_server_that_wants_a_key_says_so(monkeypatch):
    import polish

    class R:
        status_code = 401
    monkeypatch.setattr(polish.requests, "get", lambda *a, **kw: R())
    ok, msg = polish.test_external("http://127.0.0.1:8642/v1")
    assert not ok and "API key" in msg


def _area_window(window, monkeypatch):
    from PyQt6.QtCore import QPoint, QRect
    from PyQt6.QtGui import QImage
    where = _real_pointer(monkeypatch, (400, 300))
    monkeypatch.setattr(window, "_active_wid", lambda: "w")
    monkeypatch.setattr(window, "_window_picture", lambda **kw: QImage(4, 4, QImage.Format.Format_RGB32))
    taken = []

    def shot(area, frozen=None):
        taken.append(QRect(area))
        return QImage(area.width(), area.height(), QImage.Format.Format_RGB32)
    monkeypatch.setattr(window, "_screen_area", shot)

    class Backend:
        can_grab = True

        def get_info(self, deep=True):
            return gui.wm.WMInfo(app_name="gnome-terminal", window_title="t")
    monkeypatch.setattr(gui.wm, "get_backend", lambda: Backend())
    window.cfg.update(mode="ptt", bot_url="http://x/v1", bot_send_screenshot=True, threshold=0.0, pie_slots=None)
    window.on_press()
    c = QPoint(window._pie.centre)
    return where, taken, QPoint(c.x() + 300, c.y() + 50)


def test_a_double_click_counts_when_the_app_comes_to_it_late(window, app, monkeypatch):
    """The second press is timed and placed where it happened (from the
    listener and the last ticks), not where the pointer is once a busy
    GUI thread gets to it: the user is already dragging by then."""
    from PyQt6.QtCore import QPoint
    where, taken, start = _area_window(window, monkeypatch)
    where["pos"] = start
    window._pie_tick()
    window._press_times.append(time.monotonic())
    window.on_click()
    window.on_click_release()
    window._pie_tick()
    window._press_times.append(time.monotonic())               # the second press, now ...
    time.sleep(0.1)
    where["pos"] = start + QPoint(60, 40)                       # ... handled late, the drag under way
    window.on_click()
    assert window._area_from is not None and window._area_from[0] == start
    where["pos"] = start + QPoint(200, 120)
    window.on_click_release()
    assert wait_for(lambda: len(window.sources) == 1, app)
    assert taken[0].topLeft() == start


def test_the_area_is_the_screen_at_the_second_press_without_the_pill(window, app, monkeypatch):
    """The drag marks text in the window below (blue): the area comes from
    the screen as it was at the second press. The pill waits out the double
    click, so it is not in that picture; after a single click it shows."""
    from PyQt6.QtCore import QPoint
    where, taken, start = _area_window(window, monkeypatch)
    frozen, seen = ("screen at the press", None), []
    monkeypatch.setattr(window, "_freeze_screen", lambda p: seen.append(
        (QPoint(p), window._pill is not None and window._pill.isVisible())) or frozen)
    monkeypatch.setattr(window, "_screen_area", lambda area, shot=None: taken.append(shot) or gui.QImage(
        area.width(), area.height(), gui.QImage.Format.Format_RGB32))
    where["pos"] = start
    window.on_click()
    window.on_click_release()
    app.processEvents()
    assert window._pill is not None and not window._pill.isVisible()   # not yet: a second press may follow
    window.on_click()                                                  # the second press: the screen now
    assert seen == [(start, False)]
    where["pos"] = start + QPoint(200, 120)
    window._pie_tick()
    window.on_click_release()
    assert wait_for(lambda: len(window.sources) == 1, app)
    assert taken == [frozen] and window._pill.isVisible()
    slow = QApplication.styleHints().mouseDoubleClickInterval() / 1000 + 0.2
    time.sleep(slow)
    where["pos"] = start + QPoint(300, 300)
    window.on_click()                                                  # one click: the pill comes after the wait
    window.on_click_release()
    assert wait_for(lambda: window._pill.isVisible(), app)
    assert window._pill.anchor == start + QPoint(300, 300) and len(seen) == 1


def test_letting_go_of_the_hotkey_while_still_dragging_keeps_the_area(window, app, monkeypatch):
    from PyQt6.QtCore import QPoint
    where, taken, start = _area_window(window, monkeypatch)
    seen = []
    monkeypatch.setattr(window, "stop_and_transcribe", lambda mode=None: seen.append(
        [s.get("area") for s in window.sources]))
    where["pos"] = start
    window.on_click()
    window.on_click_release()
    window.on_click()                                           # second press held ...
    where["pos"] = start + QPoint(200, 120)
    window._pie_tick()
    window.press_time -= 2
    window.on_release()                                         # ... and the hotkey goes first
    assert seen == [[True]] and taken and taken[0].size().width() == 200


def test_a_quiet_entry_goes_to_its_agent_and_only_says_it_is_done(window, app, monkeypatch):
    """No answer wanted (a note): nothing typed, no answer window, a short
    message with the agent's first line, the words kept in the history."""
    import pie
    asked, notes, kept = [], [], []

    class FakeClient:
        def __init__(self, *a, **kw):
            pass

        def stream(self, messages, previous=""):
            asked.append(messages)
            yield "Notiert unter Notizen/Browser.md\n\nDetails …"
    monkeypatch.setattr(gui.bot, "BotClient", FakeClient)
    monkeypatch.setattr(gui.core, "notify", lambda text, **kw: notes.append(text))
    monkeypatch.setattr(window, "_remember", lambda text, raw, secs, ctx, mode: kept.append((text, mode)))
    monkeypatch.setattr(core, "transcribe", lambda audio, c: "Milch kaufen")
    window.cfg.update(bot_url="http://x/v1")
    windows = len(window._answers)
    take = lambda: (FakeStream(), [np.full((16000, 1), 8000, np.int16)])  # noqa: E731
    mode = {"name": "Notiz", "target": "bot", "backend": "bot", "output": pie.OUT_QUIET,
            "instructions": "Use your skill \"notes\" for what follows."}
    window._stop_and_transcribe_worker(take(), ("brave", "Rezept"), mode)
    assert wait_for(lambda: notes, app)
    assert notes == ["Notiz: done. Notiert unter Notizen/Browser.md"]
    assert kept == [("Milch kaufen", "Notiz")] and window.typed == [] and len(window._answers) == windows
    user = [m for m in asked[0] if m["role"] == "user"][0]
    text = user["content"] if isinstance(user["content"], str) else user["content"][0]["text"]
    assert "notes" in text and "Milch kaufen" in text


def test_a_quiet_entry_that_fails_says_so_and_keeps_the_words(window, app, monkeypatch):
    notes, kept = [], []

    class FakeClient:
        def __init__(self, *a, **kw):
            pass

        def stream(self, messages, previous=""):
            raise RuntimeError("Hermes is not running")
            yield ""
    monkeypatch.setattr(gui.bot, "BotClient", FakeClient)
    monkeypatch.setattr(gui.core, "notify", lambda text, **kw: notes.append(text))
    monkeypatch.setattr(window, "_remember", lambda text, raw, secs, ctx, mode: kept.append(text))
    window.cfg.update(bot_url="http://x/v1", history_enabled=True)
    window._run_quietly("bot", "", "", "Note it.", "Milch kaufen", False, "Notiz", 1.0, ("brave", "Rezept"))
    assert len(notes) == 1 and "Hermes is not running" in notes[0] and notes[0].startswith("Notiz:")
    assert kept == ["Milch kaufen"]


HOOK = "http://homeassistant.local:8123/api/webhook/brepper-secret"


def test_an_entry_can_send_to_a_webhook(app):
    """Settings > Circle: "Webhook" asks for the address and starts with "No
    answer"; without a valid address the entry waits off the circle. It
    works without written text, like an agent's."""
    import pie
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG))
    dlg._new_mode()
    dlg.entry_name.setText("Haus")
    dlg._entry_renamed()
    assert not dlg.entry_form.isRowVisible(dlg.entry_url_row)
    dlg.entry_target.setCurrentIndex(dlg.entry_target.findData("webhook"))
    assert dlg.entry_form.isRowVisible(dlg.entry_url_row) and dlg.entry_form.isRowVisible(dlg.entry_url_note)
    assert dlg.entry_output.currentData() == pie.OUT_QUIET
    assert "address" in dlg.entry_url_note.text() and not dlg.entry_try_btn.isEnabled()
    dlg.entry_url.setText("homeassistant.local:8123/api/webhook/x")
    assert "http://" in dlg.entry_url_note.text() and not dlg.entry_try_btn.isEnabled()
    dlg.entry_url.setText(HOOK + " ")
    assert dlg.entry_try_btn.isEnabled() and "session_id" in dlg.entry_url_note.text()
    saved = dlg.values()["polish_modes"][-1]
    assert saved == {"name": "Haus", "instructions": "", "target": "webhook", "output": pie.OUT_QUIET,
                     "webhook": HOOK}
    cfg = dict(core.DEFAULT_CONFIG, polish_enabled=False, polish_modes=[saved])
    entry = next(e for e in pie.catalog(cfg) if e["name"] == "Haus")
    assert pie.is_webhook_mode(entry) and entry["webhook"] == HOOK and not entry.get("setup")
    assert not pie.is_agent_mode(entry) and pie.has_webhook(cfg)
    waiting = next(e for e in pie.catalog(dict(cfg, polish_modes=[dict(saved, webhook="")])) if e["name"] == "Haus")
    assert waiting.get("setup")
    # Back to the written-text model: the address goes with it.
    dlg.entry_target.setCurrentIndex(dlg.entry_target.findData(""))
    assert "webhook" not in dlg.values()["polish_modes"][-1]
    assert not dlg.entry_form.isRowVisible(dlg.entry_url_row)


WEBHOOK_KEY = "Qw3rTy7uIo9pAs1dFg5hJk2L"


def test_webhooks_pasted_in_are_named_ticked_and_fill_a_new_tile(app, monkeypatch):
    """+ Webhooks: what is on the clipboard comes in by itself; an automation
    pasted with its path only gets its server from the user's other webhooks;
    the text model names what came without a name, but never a name the user
    wrote or changed; the ticked ones go into a tile named after their server."""
    import pie
    import webhook_dialog
    import webhook_import
    asked = []

    def fake_suggest(cfg, items, timeout=90.0):
        asked.append([i["name"] for i in items])
        return {n: {"name": f"Modell {n}", "about": "Schaltet etwas."} for n in range(1, len(items) + 1)}
    monkeypatch.setattr(webhook_import, "suggest", fake_suggest)
    monkeypatch.setattr(webhook_import, "search", lambda kind, **kw: [])
    base = "http://192.168.0.20:8123"
    app.clipboard().setText(f"Licht an: {base}/api/webhook/licht-{WEBHOOK_KEY}\n"
                            f"{base}/api/webhook/-{WEBHOOK_KEY[::-1]}")
    cfg = dict(core.DEFAULT_CONFIG, polish_enabled=True, pie_count=6,
               polish_modes=[{"name": "Haus", "instructions": "", "target": "webhook", "output": "quiet",
                              "webhook": f"{base}/api/webhook/haus-{WEBHOOK_KEY}"}])
    dlg = gui.SettingsDialog(cfg)
    automation = (f"alias: Kaffee\ntriggers:\n  - trigger: webhook\n    webhook_id: kaffee-{WEBHOOK_KEY}\n"
                  "actions:\n  - action: switch.turn_on\n")

    def fake_exec(self):
        assert self.items and "Licht an" in self.paste.toPlainText()      # from the clipboard
        assert wait_for(lambda: not self._naming, app)
        assert asked == [["Licht an", ""]]
        names = [self.tree.topLevelItem(i).text(0) for i in range(self.tree.topLevelItemCount())]
        assert names == ["Licht an", "Modell 2"]                         # the user's name stays
        assert "Schaltet etwas." in self.tree.topLevelItem(1).text(1)
        self.tree.topLevelItem(1).setText(0, "Steckdose")                # renamed by the user
        self.paste.setPlainText(self.paste.toPlainText() + "\n" + automation)
        self._read()
        assert self.server_box.isVisible() or not self.isVisible()
        assert self.servers() == {webhook_import.HA: base}               # from the entry "Haus"
        assert wait_for(lambda: len(asked) == 2 and not self._naming, app)
        assert asked[1] == ["Kaffee"]                                    # only what is new goes to the model
        names = [self.tree.topLevelItem(i).text(0) for i in range(self.tree.topLevelItemCount())]
        assert names == ["Licht an", "Steckdose", "Kaffee"]
        self.tree.topLevelItem(0).setCheckState(0, gui.Qt.CheckState.Unchecked)
        assert self.add_btn.isEnabled() and "2" in self.status.text()
        self._accept()
        return gui.QDialog.DialogCode.Accepted
    monkeypatch.setattr(webhook_dialog.WebhooksDialog, "exec", fake_exec)
    dlg._add_webhooks()
    assert dlg.pl_ring.open_tile == "Home Assistant"
    v = dlg.values()
    tile = next(t for t in v["pie_tiles"] if t["name"] == "Home Assistant")
    assert tile["slots"][:2] == ["mode:Steckdose", "mode:Kaffee"]
    made = {m["name"]: m for m in v["polish_modes"]}
    assert made["Kaffee"] == {"name": "Kaffee", "instructions": "", "target": "webhook", "output": "quiet",
                              "webhook": f"{base}/api/webhook/kaffee-{WEBHOOK_KEY}"}
    assert made["Steckdose"]["webhook"] == f"{base}/api/webhook/-{WEBHOOK_KEY[::-1]}"
    assert pie.ring(dict(dlg.cfg, **v))
    app.clipboard().clear()


def test_a_name_in_the_address_stays_and_the_text_model_only_says_what_it_does(app, monkeypatch):
    import webhook_dialog
    import webhook_import
    monkeypatch.setattr(webhook_import, "suggest", lambda cfg, items, timeout=90.0: {
        1: {"name": "Outlet", "about": "Schaltet die Steckdose."}, 2: {"name": "Lamp", "about": "Schaltet Licht."}})
    base = "http://192.168.0.20:8123/api/webhook/"
    dlg = webhook_dialog.WebhooksDialog({}, {}, 6, "")
    dlg.paste.setPlainText(f"{base}steckdose-{WEBHOOK_KEY}\n{base}-{WEBHOOK_KEY[::-1]}")
    dlg._read()
    assert wait_for(lambda: not dlg._naming, app)
    rows = [dlg.tree.topLevelItem(i) for i in range(dlg.tree.topLevelItemCount())]
    assert [r.text(0) for r in rows] == ["Steckdose", "Lamp"]
    assert rows[0].text(1).startswith("Schaltet die Steckdose.")


def test_a_dropped_file_is_read_and_a_webhook_on_the_circle_is_not_offered_again(app, monkeypatch, tmp_path):
    import json
    from PyQt6.QtCore import QMimeData, QUrl
    import webhook_dialog
    import webhook_import
    monkeypatch.setattr(webhook_import, "suggest", lambda cfg, items, timeout=90.0: None)
    monkeypatch.setattr(webhook_import, "search", lambda kind, **kw: ["http://127.0.0.1:5678"])
    flow = {"name": "Mail sortieren", "active": True, "nodes": [
        {"type": "n8n-nodes-base.webhook", "name": "Webhook", "parameters": {"path": "mail", "httpMethod": "POST"}}]}
    path = tmp_path / "workflow.json"
    path.write_text(json.dumps(flow), encoding="utf-8")
    dlg = webhook_dialog.WebhooksDialog({}, {HOOK: "Licht"}, 3, "Haus")
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(path))])
    dlg.paste.insertFromMimeData(mime)
    assert "workflow.json (1)" in dlg.files_label.text() and not dlg.paste.toPlainText()
    assert wait_for(lambda: dlg.servers().get(webhook_import.N8N) == "http://127.0.0.1:5678", app)
    dlg.paste.setPlainText(HOOK)
    dlg._read()
    rows = [dlg.tree.topLevelItem(i) for i in range(dlg.tree.topLevelItemCount())]
    assert rows[0].text(0) == "Brepper secret"
    assert rows[0].text(1).startswith("Already on your circle as \"Licht\".")
    assert not rows[0].flags() & gui.Qt.ItemFlag.ItemIsUserCheckable and rows[0].data(0, gui.Qt.ItemDataRole.CheckStateRole) is None
    assert rows[1].text(0) == "Mail sortieren" and rows[1].checkState(0) == gui.Qt.CheckState.Checked
    assert wait_for(lambda: dlg._no_model, app)
    assert dlg._ticked() == [{"name": "Mail sortieren", "url": "http://127.0.0.1:5678/webhook/mail",
                              "output": "quiet", "kind": webhook_import.N8N}]
    assert "\"Haus\" (3 free)" in dlg.status.text() and "Already on your circle: Licht." in dlg.status.text()
    assert wait_for(lambda: not dlg._naming, app)
    dlg.tree.topLevelItem(1).setCheckState(0, gui.Qt.CheckState.Unchecked)
    assert dlg.status.text().startswith("Already on your circle: Licht. Nothing new to add.")
    assert not dlg.add_btn.isEnabled()


def test_try_it_sends_a_test_and_shows_what_came_back(app, monkeypatch):
    import webhook
    sent = []
    monkeypatch.setattr(webhook, "send", lambda url, body, timeout=None: sent.append((url, body)) or "Licht an")
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG))
    dlg._new_mode()
    dlg.entry_target.setCurrentIndex(dlg.entry_target.findData("webhook"))
    dlg.entry_url.setText(HOOK)
    dlg._try_webhook()
    assert wait_for(lambda: "Licht an" in dlg.entry_url_note.text(), app)
    assert sent[0][0] == HOOK and sent[0][1]["text"] == "Test from Brepper" and sent[0][1]["app"] == ""
    monkeypatch.setattr(webhook, "send", lambda url, body, timeout=None: "")
    dlg._try_webhook()
    assert wait_for(lambda: "no text back" in dlg.entry_url_note.text(), app) and dlg.entry_try_btn.isEnabled()

    def down(url, body, timeout=None):
        raise RuntimeError("homeassistant.local:8123 cannot be reached")
    monkeypatch.setattr(webhook, "send", down)
    dlg._try_webhook()
    assert wait_for(lambda: "Did not arrive: homeassistant.local:8123 cannot be reached" in dlg.entry_url_note.text(),
                    app)


def _hook_mode(output):
    import pie
    return {"name": "Haus", "id": "mode:Haus", "target": "webhook", "output": output, "webhook": HOOK,
            "instructions": "Schalte, was gesagt wird."}


def test_a_quiet_webhook_entry_sends_the_words_and_the_window(window, app, monkeypatch):
    import pie
    import webhook
    sent, notes, kept = [], [], []
    monkeypatch.setattr(webhook, "send", lambda url, body, timeout=None: sent.append((url, body)) or "")
    monkeypatch.setattr(gui.core, "notify", lambda text, **kw: notes.append(text))
    monkeypatch.setattr(window, "_remember", lambda text, raw, secs, ctx, mode: kept.append((text, mode)))
    monkeypatch.setattr(core, "transcribe", lambda audio, c: "Licht im Wohnzimmer an")
    window.context = wm.WMInfo(app_name="brave", window_title="Rezept - Brave", url="https://example.org/r")
    windows = len(window._answers)
    take = (FakeStream(), [np.full((16000, 1), 8000, np.int16)])
    window._stop_and_transcribe_worker(take, ("brave", "Rezept"), _hook_mode(pie.OUT_QUIET))
    assert notes == ["Haus: sent \"Licht im Wohnzimmer an\"."] and kept == [("Licht im Wohnzimmer an", "Haus")]
    url, body = sent[0]
    assert url == HOOK and body["text"] == "Licht im Wohnzimmer an" and body["entry"] == "Haus"
    assert body["instructions"] == "Schalte, was gesagt wird." and body["url"] == "https://example.org/r"
    assert window.typed == [] and len(window._answers) == windows
    # The window is not sent when Settings > Bot says so.
    window.cfg["bot_send_context"] = False
    window._stop_and_transcribe_worker(take, ("brave", "Rezept"), _hook_mode(pie.OUT_QUIET))
    assert sent[1][1]["title"] == "" and sent[1][1]["text"] == "Licht im Wohnzimmer an"


def test_letting_go_on_a_webhook_entry_without_a_word_sends_it_all_the_same(window, app, monkeypatch):
    import pie
    import webhook
    sent, notes, kept, errors = [], [], [], []
    monkeypatch.setattr(webhook, "send", lambda url, body, timeout=None: sent.append((url, body)) or "")
    monkeypatch.setattr(gui.core, "notify", lambda text, *a, **kw: notes.append(text))
    monkeypatch.setattr(window, "_remember", lambda text, raw, secs, ctx, mode: kept.append(text))
    monkeypatch.setattr(core, "transcribe", lambda audio, c: "")
    window.bridge.error.connect(errors.append)
    silence = (FakeStream(), [np.zeros((4000, 1), np.int16)])
    window._stop_and_transcribe_worker(silence, ("", ""), _hook_mode(pie.OUT_QUIET))
    assert sent[0][0] == HOOK and sent[0][1]["text"] == "" and sent[0][1]["entry"] == "Haus"
    assert notes == ["Haus: sent."] and kept == [] and errors == []
    # An entry whose answer opens a window still wants words.
    window._stop_and_transcribe_worker((FakeStream(), [np.zeros((4000, 1), np.int16)]), ("", ""),
                                       _hook_mode(pie.OUT_WINDOW))
    app.processEvents()
    assert len(sent) == 1 and errors and errors[0].startswith("Nothing transcribed")


def test_an_entry_goes_onto_an_empty_place_only_and_gets_a_name_of_its_own():
    import json
    import pie
    cfg = dict(core.DEFAULT_CONFIG, pie_count=4, pie_slots=["builtin:clean", "", "tile:Haus", ""],
               polish_modes=[{"name": "Licht", "instructions": "", "target": "webhook", "output": "quiet",
                              "webhook": HOOK}],
               pie_tiles=[{"name": "Haus", "count": 4, "slots": ["mode:Licht", "", "", ""]}])
    assert pie.free_name(cfg, "Steckdose") == "Steckdose"
    assert pie.free_name(cfg, "licht") == "licht 2" and pie.free_name(cfg, "Haus") == "Haus 2"
    entry = {"name": "Steckdose", "instructions": "", "target": "webhook", "output": "quiet", "webhook": HOOK + "2"}
    before = json.dumps(cfg, sort_keys=True)
    assert not pie.put_entry(cfg, entry, "Haus", 0) and not pie.put_entry(cfg, entry, "", 2)   # taken
    assert not pie.put_entry(cfg, entry, "Garten", 1) and not pie.put_entry(cfg, entry, "Haus", 9)
    assert json.dumps(cfg, sort_keys=True) == before
    assert pie.put_entry(cfg, entry, "Haus", 1)
    assert cfg["pie_tiles"][0]["slots"] == ["mode:Licht", "mode:Steckdose", "", ""]
    assert [m["name"] for m in cfg["polish_modes"]] == ["Licht", "Steckdose"]
    assert pie.put_entry(cfg, dict(entry, name="Kaffee"), "", 3) and cfg["pie_slots"][3] == "mode:Kaffee"


def test_a_webhook_copied_becomes_an_entry_by_letting_go_on_an_empty_place_and_saying_its_name(window, app,
                                                                                               monkeypatch):
    """The quick way: copy a webhook's address (in Home Assistant), press,
    go to an empty place of a tile ("+ Webhook"), say its name, let go."""
    from PyQt6.QtCore import QPoint
    import pie
    notes = []
    monkeypatch.setattr(gui.core, "notify", lambda text, *a, **kw: notes.append(text))
    base = "http://192.168.1.20:8123/api/webhook/"
    window.cfg.update(polish_enabled=True, pie_count=4, pie_slots=["builtin:clean", "", "tile:Smart Home", ""],
                      polish_modes=[{"name": "Haus", "instructions": "", "target": "webhook", "output": "quiet",
                                     "webhook": HOOK}],
                      pie_tiles=[{"name": "Smart Home", "count": 4, "slots": ["mode:Haus", "", "", ""]}])
    # Nothing new on the clipboard: the empty places stay empty.
    app.clipboard().setText("https://example.org/rezepte/kuchen")
    window._pie_start()
    assert [m and m["name"] for m in window._pie_modes] == ["Written text", None, "Smart Home", None]
    window._pie_stop()
    app.clipboard().setText(f"{base}-{WEBHOOK_KEY}")
    window._pie_start()
    assert [m and m["name"] for m in window._pie_modes] == ["Written text", "+ Webhook", "Smart Home", "+ Webhook"]
    window._open_tile(2, QPoint(300, 300))
    assert [m and m["name"] for m in window._pie_modes] == ["Haus", "+ Webhook", "+ Webhook", "+ Webhook"]
    window.tracker.set_segment(1)
    chosen = window._pie_stop()
    assert chosen["id"] == pie.NEW_WEBHOOK_ID and chosen["in_tile"] == "Smart Home" and chosen["place"] == 1
    monkeypatch.setattr(core, "transcribe", lambda audio, c: "Steckdose.")
    take = (FakeStream(), [np.full((16000, 1), 8000, np.int16)])
    window._stop_and_transcribe_worker(take, ("", ""), chosen)
    app.processEvents()
    assert window.cfg["pie_tiles"][0]["slots"] == ["mode:Haus", "mode:Steckdose", "", ""]
    new = window.cfg["polish_modes"][-1]
    assert new == {"name": "Steckdose", "instructions": "", "target": "webhook", "output": "quiet",
                   "webhook": f"{base}-{WEBHOOK_KEY}"}
    assert notes == ["New entry \"Steckdose\" in Smart Home. Let go on it and the webhook goes off."]
    # Pressed again: it is on the circle, so nothing is offered; the entry is there.
    window._pie_start()
    assert [m and m["name"] for m in window._pie_modes] == ["Written text", None, "Smart Home", None]
    window._pie_stop()
    # Another one, let go on the circle without a word: named by its address.
    app.clipboard().setText(f"{base}kaffee-{WEBHOOK_KEY}")
    window._pie_start()
    window.tracker.set_segment(3)
    chosen = window._pie_stop()
    monkeypatch.setattr(core, "transcribe", lambda audio, c: "")
    window._stop_and_transcribe_worker((FakeStream(), [np.zeros((4000, 1), np.int16)]), ("", ""), chosen)
    app.processEvents()
    assert window.cfg["pie_slots"][3] == "mode:Kaffee" and window.cfg["polish_modes"][-1]["name"] == "Kaffee"
    # While the settings are open nothing is offered: saving them would drop it.
    app.clipboard().setText(f"{base}licht-{WEBHOOK_KEY}")
    window._settings_dlg = object()
    try:
        window._pie_start()
        assert window._pie_modes[1] is None
        window._pie_stop()
    finally:
        window._settings_dlg = None


def test_a_quiet_webhook_entry_that_fails_says_so_and_keeps_the_words(window, app, monkeypatch):
    import pie
    import webhook
    notes, kept = [], []

    def down(url, body, timeout=None):
        raise RuntimeError("homeassistant.local:8123 cannot be reached")
    monkeypatch.setattr(webhook, "send", down)
    monkeypatch.setattr(gui.core, "notify", lambda text, **kw: notes.append(text))
    monkeypatch.setattr(window, "_remember", lambda text, raw, secs, ctx, mode: kept.append(text))
    window.cfg.update(history_enabled=True)
    window._send_webhook(_hook_mode(pie.OUT_QUIET), "Licht an", 1.0, ("brave", ""))
    assert notes == ["Haus: homeassistant.local:8123 did not do it (homeassistant.local:8123 cannot be reached). "
                     "Your words are in the history."]
    assert kept == ["Licht an"] and window.typed == []


def test_a_typed_webhook_entry_types_what_came_back(window, app, monkeypatch):
    import pie
    import webhook
    notes = []
    monkeypatch.setattr(gui.core, "notify", lambda text, **kw: notes.append(text))
    monkeypatch.setattr(webhook, "send", lambda url, body, timeout=None: "Sehr geehrte Frau Weber,")
    window._send_webhook(_hook_mode(pie.OUT_TYPE), "schreib frau weber", 1.0, ("", ""))
    assert wait_for(lambda: window.typed == ["Sehr geehrte Frau Weber, "], app)
    monkeypatch.setattr(webhook, "send", lambda url, body, timeout=None: "")
    window._send_webhook(_hook_mode(pie.OUT_TYPE), "licht an", 1.0, ("", ""))
    app.processEvents()
    assert notes == ["Haus: sent. No text came back to type."] and window.typed == ["Sehr geehrte Frau Weber, "]

    def down(url, body, timeout=None):
        raise RuntimeError("n8n.example.org: HTTP 404")
    monkeypatch.setattr(webhook, "send", down)
    window._send_webhook(_hook_mode(pie.OUT_TYPE), "schreib frau weber", 1.0, ("", ""))
    assert wait_for(lambda: window.typed[-1:] == ["schreib frau weber "], app)    # typed as spoken
    assert "n8n.example.org: HTTP 404" in notes[-1]


def test_a_webhook_entry_answers_in_the_window_and_follow_ups_keep_its_session(window, app, monkeypatch):
    import pie
    import webhook
    sent = []
    monkeypatch.setattr(webhook, "send", lambda url, body, timeout=None, http=None: sent.append(body)
                        or f"Antwort {len(sent)}")
    monkeypatch.setattr(gui, "QCursor", types.SimpleNamespace(pos=lambda: gui.QPoint(300, 300)))
    mode = _hook_mode(pie.OUT_WINDOW)
    window.cfg.update(polish_modes=[{k: mode[k] for k in ("name", "target", "output", "webhook", "instructions")}])
    window.context = wm.WMInfo(app_name="brave", window_title="Rezept - Brave", selection="200 g Mehl")
    window.on_ask_webhook("Wie viel ist das in Tassen?", mode)
    win = window._answers[-1]
    try:
        assert wait_for(lambda: win.text() == "Antwort 1" and not win.busy(), app)
        win.input.setPlainText("Und in Löffeln?")
        win._submit()
        assert wait_for(lambda: win.text() == "Antwort 2" and not win.busy(), app)
        first, second = sent
        assert (first["text"], first["selection"], first["follow_up"]) == ("Wie viel ist das in Tassen?",
                                                                           "200 g Mehl", False)
        assert (second["text"], second["follow_up"], second["title"]) == ("Und in Löffeln?", True, "Rezept - Brave")
        assert first["session_id"] and first["session_id"] == second["session_id"] == win.conversation["id"]
        kept = gui.conversations.load(window.cfg)[0]
        assert kept["backend"] == "webhook" and kept["model"] == "Haus"
        assert gui.HistoryWindow._bot_label(kept) == "Haus"
        # The entry no longer sends to a webhook: a follow-up says so.
        window.cfg["polish_modes"] = []
        win.input.setPlainText("Noch was?")
        win._submit()
        assert wait_for(lambda: "no longer sends to a webhook" in win.status.text(), app)
    finally:
        win.close()


def test_with_a_webhook_entry_the_address_is_read_at_the_press(window, monkeypatch):
    deep = []
    backend = types.SimpleNamespace(get_info=lambda deep=True: deep_seen(deep))

    def deep_seen(d):
        deep.append(d)
        return wm.WMInfo()
    monkeypatch.setattr(gui.wm, "get_backend", lambda: backend)
    window.cfg.update(bot_url="", polish_modes=[])
    window._capture_context()
    window._context_thread.join(2)
    window.cfg["polish_modes"] = [{"name": "Haus", "target": "webhook", "webhook": HOOK, "instructions": ""}]
    window._capture_context()
    window._context_thread.join(2)
    assert deep == [False, True]


def test_an_agent_entry_gets_the_address_copied_from_a_browser(window, monkeypatch):
    """No address from the accessibility layer: copied out of the address
    bar, for the agent only, and only with the context switched on."""
    copied = []
    monkeypatch.setattr(gui.address_copy, "possible", lambda info: True)
    monkeypatch.setattr(gui.address_copy, "copy_url", lambda wid: copied.append(wid) or "https://example.org/a")
    window._press_wid = 42
    window.context = gui.wm.WMInfo(app_name="brave", window_title="A - Brave")
    window._copy_address()
    assert copied == [42] and window.context.url == "https://example.org/a"
    assert window.context.url_source == "copied"
    assert "Address: https://example.org/a" in gui.bot.context_text(window.context)
    window.context = gui.wm.WMInfo(app_name="brave", window_title="A - Brave")
    window.cfg["bot_send_context"] = False
    window._copy_address()
    assert copied == [42] and window.context.url == ""


def test_skills_can_be_added_with_how_their_answer_comes_back(app, monkeypatch):
    import pie
    import skills_dialog
    found = [{"target": "bot", "label": "Hermes", "note": "",
              "skills": [{"name": "notes", "description": "notes", "category": ""}]}]
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG, polish_enabled=True, pie_count=6))

    def fake_exec(self):
        self._fill(found)
        self.list.item(0).setCheckState(gui.Qt.CheckState.Checked)
        self.output_box.setCurrentIndex(self.output_box.findData(pie.OUT_QUIET))
        self._accept()
        return gui.QDialog.DialogCode.Accepted
    monkeypatch.setattr(skills_dialog.SkillsDialog, "start", lambda self, cfg: None)
    monkeypatch.setattr(skills_dialog.SkillsDialog, "exec", fake_exec)
    dlg._add_skills()
    made = [m for m in dlg.values()["polish_modes"] if m.get("skill")]
    assert made[0]["output"] == pie.OUT_QUIET
    entry = pie.mode_entry({"bot_url": "http://x/v1"}, made[0], "notes")
    assert entry["output"] == pie.OUT_QUIET
    dlg._show_entry(pie.mode_id("notes"))
    assert dlg.entry_output.currentData() == pie.OUT_QUIET


def _picture(w=40, h=30):
    from PyQt6.QtGui import QImage
    image = QImage(w, h, QImage.Format.Format_RGB32)
    image.fill(0x336699)
    return image


def _pictures_sent(messages):
    user = [m for m in messages if m["role"] == "user"][0]["content"]
    return 0 if isinstance(user, str) else sum(part.get("type") == "image_url" for part in user)


def test_a_typed_entry_sends_the_picture_of_the_window_like_the_answer_window(window, app, monkeypatch):
    """A LinkedIn profile behind the message box: the agent must see it to
    write the personal sentence, though its answer is typed in."""
    asked = []

    class FakeClient:
        def __init__(self, *a, **kw):
            pass

        def stream(self, messages, previous=""):
            asked.append(messages)
            yield "Hallo Herr Beispiel,"
    monkeypatch.setattr(gui.bot, "BotClient", FakeClient)
    window.cfg.update(bot_url="http://x/v1", bot_send_screenshot=True, bot_send_context=True)
    window.context = wm.WMInfo(app_name="brave", window_title="Profil | LinkedIn")
    window.context_image, window.sources = _picture(), []
    pictures = window._agent_pictures()
    assert window._agent_text("bot", "", "", "Use your skill \"linkedin\".", "los", own=True,
                              pictures=pictures) == "Hallo Herr Beispiel,"
    assert _pictures_sent(asked[0]) == 1

    # With pictures off in Settings nothing but the words and the window's name go.
    window.cfg["bot_send_screenshot"] = False
    window._agent_text("bot", "", "", "x", "los", pictures=window._agent_pictures())
    assert _pictures_sent(asked[1]) == 0


def test_a_typed_entry_sends_the_windows_gathered_by_double_click(window, app, monkeypatch):
    asked = []

    class FakeClient:
        def __init__(self, *a, **kw):
            pass

        def stream(self, messages, previous=""):
            asked.append(messages)
            yield "ok"
    monkeypatch.setattr(gui.bot, "BotClient", FakeClient)
    window.cfg.update(bot_url="http://x/v1", bot_send_screenshot=True, bot_send_context=True)
    window.context = wm.WMInfo(app_name="brave", window_title="Nachrichten | LinkedIn")
    window.context_image = _picture()
    window.sources = [{"wid": 1, "title": "Profil", "info": wm.WMInfo(window_title="Profil"), "image": _picture(),
                       "thread": None},
                      {"wid": None, "title": "", "info": wm.WMInfo(area=True), "image": _picture(20, 20),
                       "thread": None, "area": True}]
    pictures = window._agent_pictures()
    assert window.sources == []                       # used up, as an answer window would
    window._agent_text("bot", "", "", "x", "los", pictures=pictures)
    assert _pictures_sent(asked[0]) == 2              # the two gathered, not the window at the press
    assert "Window 2" in asked[0][0]["content"]


def test_a_typed_entry_leaves_the_window_picture_out_when_text_is_marked(window, app, monkeypatch):
    asked = []

    class FakeClient:
        def __init__(self, *a, **kw):
            pass

        def stream(self, messages, previous=""):
            asked.append(messages)
            yield "ok"
    monkeypatch.setattr(gui.bot, "BotClient", FakeClient)
    window.cfg.update(bot_url="http://x/v1", bot_send_screenshot=True, bot_send_context=True)
    window.context = wm.WMInfo(app_name="brave", selection="ein markierter Satz")
    window.context_image, window.sources = _picture(), []
    window._agent_text("bot", "", "", "x", "los", pictures=window._agent_pictures())
    assert _pictures_sent(asked[0]) == 0


def test_space_after_can_be_switched_off(window, app):
    window.space_box.setChecked(False)
    assert window.cfg["trailing_space"] is False
    window.on_transcribed("eins zwei")
    assert wait_for(lambda: window.typed == ["eins zwei"], app)
    window.space_box.setChecked(True)
    window.on_transcribed("drei")
    assert wait_for(lambda: window.typed == ["eins zwei", "drei "], app)


class FakeLive:
    """A running take decoded while it runs (core.start_live_take): the text
    comes through window._on_live_text in the tests."""
    pieces = 0

    def __init__(self):
        self.cancelled = False

    def cancel(self):
        self.cancelled = True

    def finish(self, audio):
        return None


def _circle_with_live_text(window, monkeypatch):
    from PyQt6.QtCore import QPoint
    where = _real_pointer(monkeypatch, (500, 400))
    live = FakeLive()
    monkeypatch.setattr(core, "start_live_take", lambda cfg, read, on_text: live)
    got = []
    monkeypatch.setattr(core, "transcribe", lambda audio, c, **kw: got.append(kw.get("live")) or "Hallo Welt.")
    monkeypatch.setattr(gui.polish, "polish", lambda cfg, raw, *ctx, mode="", **kw: f"[{mode}] {raw}")
    window.cfg.update(mode="ptt", polish_enabled=True, pie_count=4, pie_slots=["mode:Englisch", "", "mode:Kurz", ""],
                      polish_modes=[{"name": "Englisch", "instructions": "EN"}, {"name": "Kurz", "instructions": "SHORT"}])
    window.on_press()
    window._pie_tick()
    return where, live, got


def rest(window):
    """The pointer has rested long enough for the card."""
    import pie
    window._live_still_since -= pie.CARD_STILL_S + 0.1
    window._pie_tick()


def test_the_text_so_far_takes_the_place_of_the_circle_while_the_pointer_rests(window, app, monkeypatch):
    from PyQt6.QtCore import QPoint
    where, live, got = _circle_with_live_text(window, monkeypatch)
    centre = QPoint(window._pie.centre)
    window._pie_tick()
    window._on_live_text("Hallo zusammen, kurz zum Termin.")
    window._pie_tick()
    assert window._pie.isVisible() and window._live_card is None          # not rested long enough yet
    where["pos"] = centre + QPoint(3, 2)                                  # a tremble is no move
    rest(window)
    card = window._live_card
    assert card.isVisible() and not window._pie.isVisible()
    assert card.text == "Hallo zusammen, kurz zum Termin." and card.place == ""   # the centre: as spoken
    window._on_live_text("Hallo zusammen, kurz zum Termin. Wir brauchen die Zahlen.")
    assert card.text.endswith("die Zahlen.")
    # Over the card the pointer moves freely and chooses nothing.
    where["pos"] = centre + QPoint(0, -100)                               # where Englisch would be
    window._pie_tick()
    assert card.isVisible() and card.place == ""
    # Out of the card: a slip over the edge keeps it, a moment out brings the circle back where it was.
    pie = gui.pie
    where["pos"] = centre + QPoint(0, -(pie.CARD_SIDE // 2 + pie.CARD_LEAVE_PX + 20))
    window._pie_tick()
    assert card.isVisible()
    window._live_left_at -= pie.CARD_LEAVE_S + 0.01
    window._pie_tick()
    assert window._pie.isVisible() and not card.isVisible() and window._pie.centre == centre
    rest(window)
    assert card.isVisible() and card.place == "Englisch"                  # resting chose nothing: it points there
    where["pos"] = centre + QPoint(0, 100)                                # down over the card, to read
    window._pie_tick()
    assert card.isVisible() and card.place == "Englisch"
    window.on_release()
    assert not card.isVisible()
    assert wait_for(lambda: window.typed, app)
    assert window.typed == ["[EN] Hallo Welt. "] and got == [live]         # Englisch, and the take went to transcribe


def test_the_text_card_can_be_switched_off(window, app, monkeypatch):
    where, live, got = _circle_with_live_text(window, monkeypatch)
    window.cfg["live_card"] = False
    window._on_live_text("Schon etwas gesagt.")
    rest(window)
    assert window._live_card is None and window._pie.isVisible()


def test_the_card_scrolls_and_new_words_keep_the_place_read(app):
    import pie
    from PyQt6.QtCore import QPoint, Qt
    card = pie.LiveCard()
    long = " ".join(["Ein Satz mit einigen Wörtern darin."] * 30)
    card.set_content(long, "", "1:00")
    card.show_at(QPoint(600, 500))
    card.grab()
    assert card.scroll == 0 and card._overflow() > 0
    from PyQt6.QtCore import QPointF
    from PyQt6.QtGui import QWheelEvent
    up = QWheelEvent(QPointF(10, 10), QPointF(10, 10), QPoint(0, 0), QPoint(0, 120),
                     Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    card.wheelEvent(up)
    assert card.scroll == 48
    card.set_content(long + " Und noch ein ganz neuer Satz, der eine weitere Zeile braucht und mehr.")
    assert card.scroll > 48                                               # the lines read stay in view
    card.hide()


def test_esc_throws_the_live_take_away_with_its_card(window, app, monkeypatch):
    where, live, got = _circle_with_live_text(window, monkeypatch)
    window._on_live_text("Schon etwas gesagt.")
    rest(window)
    assert window._live_card.isVisible()
    window.cancel_recording()
    assert live.cancelled and not window._live_card.isVisible() and window._live_take is None


def test_a_click_while_the_card_shows_picks_no_place_unseen(window, app, monkeypatch):
    from PyQt6.QtCore import QPoint
    where, live, got = _circle_with_live_text(window, monkeypatch)
    window._on_live_text("Schon etwas gesagt.")
    where["pos"] = window._pie.centre + QPoint(0, -100)   # over Englisch, but the circle is hidden
    window._pie_tick()
    rest(window)
    assert window._live_card.isVisible()
    window.on_click()
    assert window._pie_lock is None


def test_a_click_into_the_card_opens_the_words_to_edit_and_learns_the_corrected_ones(window, app, monkeypatch):
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    where, live, got = _circle_with_live_text(window, monkeypatch)
    monkeypatch.setattr(core, "transcribe", lambda audio, c, **kw: "Ich teste gerade Rapper auf Linux.")
    notes = []
    monkeypatch.setattr(core, "notify", lambda msg, **kw: notes.append(msg))
    monkeypatch.setattr(window, "_active_wid", lambda: 4711)
    back = []
    monkeypatch.setattr(window, "_focus_back", lambda wid: back.append(wid))
    window.cfg["vocabulary"] = "Parakeet"
    window._on_live_text("Ich teste gerade Rapper")
    rest(window)
    assert window._live_card.isVisible()
    window.on_click()                                             # into the card
    assert window._edit_take and window._live_card.edit
    window.on_release()
    assert wait_for(lambda: window._edit_card is not None and window._edit_card.isVisible(), app)
    card = window._edit_card
    assert card.edit.toPlainText() == "Ich teste gerade Rapper auf Linux." and window.typed == []
    assert not window._live_card.edit                             # the next take's card starts plain
    card.edit.setPlainText("Ich teste gerade Brepper auf Linux.")
    QTest.keyClick(card.edit, Qt.Key.Key_Return)
    assert not card.isVisible()
    assert wait_for(lambda: window.typed, app)
    assert "Brepper" in window.typed[0] and "Rapper" not in window.typed[0] and back == [4711]
    assert window.cfg["vocabulary"].splitlines() == ["Parakeet", "Rapper -> Brepper"]
    assert notes == ["Learnt for next time: Rapper → Brepper"]


def test_escape_in_the_edit_card_throws_the_words_away(window, app, monkeypatch):
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    where, live, got = _circle_with_live_text(window, monkeypatch)
    window._on_live_text("Schon etwas gesagt.")
    rest(window)
    window.on_click()
    window.on_release()
    assert wait_for(lambda: window._edit_card is not None and window._edit_card.isVisible(), app)
    QTest.keyClick(window._edit_card.edit, Qt.Key.Key_Escape)
    app.processEvents()
    assert not window._edit_card.isVisible() and window._editing is None and window.typed == []


def test_without_a_click_into_the_card_the_words_go_out_as_ever(window, app, monkeypatch):
    where, live, got = _circle_with_live_text(window, monkeypatch)
    window._on_live_text("Schon etwas gesagt.")
    rest(window)
    window.on_release()
    assert wait_for(lambda: window.typed, app)
    assert window._edit_card is None


def test_resting_before_any_text_shows_the_card_as_soon_as_text_comes(window, app, monkeypatch):
    where, live, got = _circle_with_live_text(window, monkeypatch)
    rest(window)
    assert window._pie.isVisible() and window._live_card is None          # nothing heard yet: the circle stays
    window._on_live_text("Jetzt kommt Text.")
    window._pie_tick()
    assert window._live_card.isVisible() and not window._pie.isVisible()


def test_the_card_comes_back_in_a_circle_opened_again_from_the_pill(window, app, monkeypatch):
    """A click folds the circle into the pill; resting on the pill opens it
    again, and resting there the card shows the text once more. The release
    takes the place the card names."""
    from PyQt6.QtCore import QPoint
    where, live, got = _circle_with_live_text(window, monkeypatch)
    window._on_live_text("Erst etwas gesagt.")
    c = QPoint(window._pie.centre)
    where["pos"] = QPoint(c.x(), c.y() - 100)                             # Englisch at 12 o'clock
    window._pie_tick()
    window.on_click()                                                     # picked: folds into the pill
    assert window._pill.isVisible() and window._pie_lock is not None
    where["pos"] = window._pill.geometry().center()
    window._pie_tick()
    window._pill_hover_since -= 1
    window._pie_tick()
    assert window._pie.isVisible() and window._pie_reopened
    r = QPoint(window._pie.centre)
    where["pos"] = QPoint(r.x(), r.y() + 100)                             # onto Kurz at 6 o'clock
    window._pie_tick()
    window._on_live_text("Erst etwas gesagt. Dann mehr.")
    rest(window)
    card = window._live_card
    assert card is not None and card.isVisible() and not window._pie.isVisible()
    assert card.text.endswith("Dann mehr.") and card.place == "Kurz"
    where["pos"] = QPoint(r.x(), r.y() - 100)                             # over the card: chooses nothing
    window._pie_tick()
    assert card.isVisible() and card.place == "Kurz"
    window.on_release()
    assert not card.isVisible()
    assert wait_for(lambda: window.typed, app)
    assert window.typed == ["[SHORT] Hallo Welt. "]


def test_the_card_keeps_the_pick_of_a_circle_opened_again_when_resting_off_its_places(window, app, monkeypatch):
    """Opened again from the pill, the pointer off the circle's places (not
    yet far enough to fold it): the place clicked before counts, and the
    card names it."""
    from PyQt6.QtCore import QPoint
    where, live, got = _circle_with_live_text(window, monkeypatch)
    window._on_live_text("Etwas gesagt.")
    c = QPoint(window._pie.centre)
    where["pos"] = QPoint(c.x(), c.y() - 100)
    window._pie_tick()
    window.on_click()
    where["pos"] = window._pill.geometry().center()
    window._pie_tick()
    window._pill_hover_since -= 1
    window._pie_tick()
    r = QPoint(window._pie.centre)
    where["pos"] = QPoint(r.x() + gui.pie.RING + 20, r.y())             # beside the circle, not far
    window._pie_tick()
    assert window._pie.isVisible()
    rest(window)
    assert window._live_card.isVisible() and window._live_card.place == "Englisch"
    window.on_release()
    assert wait_for(lambda: window.typed, app)
    assert window.typed == ["[EN] Hallo Welt. "]


def test_the_card_shows_in_a_tiles_circle_and_the_release_takes_its_entry(window, app, monkeypatch):
    from PyQt6.QtCore import QPoint
    where, live, got = _circle_with_live_text(window, monkeypatch)
    window._pie_stop()
    window._discard_take()
    window.recording_active = False
    window.key_held = False
    window.cfg.update(**TILE_CFG)
    window.on_press()
    window._pie_tick()
    c = QPoint(window._pie.centre)
    where["pos"] = QPoint(c.x(), c.y() - 120)                             # onto the tile at 12 o'clock
    window._pie_tick()
    window._tile_since -= gui.pie.TILE_DWELL + 0.1
    window._pie_tick()
    assert window._tile is not None
    window._on_live_text("Bitte an alle.")
    window._pie_tick()
    assert not (window._live_card and window._live_card.isVisible())      # the tile just opened: a fresh rest first
    t = QPoint(window._pie.centre)
    where["pos"] = QPoint(t.x(), t.y() - 120)                             # Email in the tile
    window._pie_tick()
    rest(window)
    card = window._live_card
    assert card.isVisible() and card.place == "Mail · Email" and card.text == "Bitte an alle."
    where["pos"] = QPoint(t.x() + 60, t.y() + 60)                         # over the card
    window._pie_tick()
    assert card.isVisible() and window._tile is not None
    window.on_release()
    assert wait_for(lambda: window.typed, app)
    assert window.typed == ["[mail] Hallo Welt. "]


# --- "Do it": its key, and the press that stops it -------------------------------

class Working:
    """The client of a task: at work until it is stopped."""
    response_id = ""
    steps = ()

    def __init__(self, typing=False):
        self.stopped = threading.Event()
        self.desk = types.SimpleNamespace(watch=types.SimpleNamespace(_own=int(typing), _quiet_until=0.0))

    def cancel(self):
        self.stopped.set()


@pytest.fixture
def doing(window, monkeypatch):
    """window with "Do it" switched on; doing.at_work(...) makes a task."""
    window.cfg.update(pc_enabled=True, do_agreed=True)
    monkeypatch.setattr(pc_place, "WINDOWS", True)          # (elsewhere a touch always ends a task)
    monkeypatch.setattr(pie, "use_overlay", lambda: False)
    monkeypatch.setattr(window, "_pie_show", lambda *a, **kw: None)

    def at_work(**kw):
        win = window._new_answer_window("pc")
        win.streaming, win.client = True, Working(**kw)
        return win
    window.at_work = at_work
    yield window
    for win in list(window._answers):
        win.streaming = False
        win.close()


def test_what_is_said_on_do_it_is_done_and_not_typed(window, monkeypatch):
    window.cfg["pc_enabled"] = True
    got = []
    monkeypatch.setattr(window.assist, "instant", lambda text, front=None: got.append((text, front)))
    monkeypatch.setattr(window, "on_ask_bot", lambda *a, **kw: None)
    window._press_wid = 42
    window._use_words("Trag Ada Lovelace ins Formular ein", 2.0, ("brave", "Formular"), pie.assist_entry(window.cfg, pie.PC_ID))
    assert got == [("Trag Ada Lovelace ins Formular ein", 42)] and window.typed == []


def test_words_for_a_question_that_waits_are_no_command(doing, monkeypatch):
    asked, done = [], []
    monkeypatch.setattr(doing.assist, "instant", lambda text, front=None: done.append(text))
    doing.bridge.ask_bot.disconnect()
    doing.bridge.ask_bot.connect(lambda question, *a: asked.append(question))
    win = doing.at_work()
    monkeypatch.setattr(win, "open_question", lambda: {"approve": {}})
    doing._assist_words(pie.assist_entry(doing.cfg, pie.PC_ID), "Nein, lass das")
    assert asked == ["Nein, lass das"] and done == []
    monkeypatch.setattr(win, "open_question", lambda: None)
    doing._assist_words(pie.assist_entry(doing.cfg, pie.PC_ID), "Lauter")
    assert done == ["Lauter"]


@pytest.mark.parametrize("on_touch", ["go_on", "stop"])
def test_a_tap_on_the_hotkey_stops_the_task_and_does_nothing_else(doing, app, monkeypatch, on_touch):
    monkeypatch.setattr(gui, "TAP_S", 0.3)
    doing.cfg.update(mode="ptt", pc_on_touch=on_touch)
    win = doing.at_work()
    doing.on_press()
    doing.on_release()
    assert win.client.stopped.wait(5)
    assert not doing.recording_active and not doing.paused
    win.streaming = False
    doing.on_press()                    # soon after: no second tap of a pause, it records as ever
    assert doing.recording_active and not doing.paused
    doing._discard_take()


def test_held_on_the_hotkey_stops_the_task_and_takes_what_is_said_next(doing, app):
    doing.cfg.update(mode="ptt", pc_on_touch="stop")
    win = doing.at_work()
    doing.on_press()
    assert win.client.stopped.wait(5) and doing.recording_active
    doing._discard_take()


def test_in_toggle_mode_the_press_that_stops_begins_no_recording(doing, app):
    doing.cfg.update(mode="toggle", pc_on_touch="stop")
    win = doing.at_work()
    doing.on_press()
    assert win.client.stopped.wait(5) and not doing.recording_active and not doing.key_held


@pytest.mark.parametrize("mode", ["ptt", "toggle"])
def test_a_task_goes_on_while_they_dictate_or_copy_somewhere_else(doing, app, mode):
    doing.cfg["mode"] = mode
    win = doing.at_work()
    doing.on_press()                                    # held to dictate
    assert doing.recording_active and gui.pc_place.busy_speaking()
    doing._discard_take()
    doing.recording_active = doing.key_held = False
    doing.on_press()                                    # Ctrl+C
    doing.on_other_press()
    doing.on_release()
    assert not win.client.stopped.wait(0.1)
    doing._discard_take()
    doing.recording_active = False


def test_the_key_of_do_it_stops_a_task_alone_not_for_a_capital_letter(doing, app):
    win = doing.at_work()
    doing.on_do_key_press()
    doing.on_other_press()                              # Shift+a, typed somewhere else
    doing.on_do_key_release()
    assert not win.client.stopped.wait(0.1)
    doing.on_do_key_press()                             # held alone: the next task is being said
    doing._do_key_start(doing.press_time)
    assert win.client.stopped.wait(5) and doing.recording_active
    doing._discard_take()


def test_esc_stops_a_task_wherever_it_is_pressed_and_only_the_person_can(doing, app, monkeypatch):
    got = {}
    monkeypatch.setattr(gui, "_make_listener", lambda on_press, on_release, *a, **kw: got.update(press=on_press) or FakeListener())
    monkeypatch.setattr(gui.pc_place, "esc_alone", lambda: got.get("alone", True))
    monkeypatch.setitem(gui.core.KEY_MAP, "ctrl", {"CTRL"})
    doing.cfg["key"] = "ctrl"
    win = doing.at_work()
    doing.restart_listener()
    before = gui.pc_place._touched[0]
    got["press"](gui.ESC, True)                         # one the task pressed itself
    got["alone"] = False
    app.processEvents()
    assert gui.pc_place._touched[0] == before
    got["press"](gui.ESC)                               # Ctrl+Shift+Esc
    app.processEvents()
    assert not win.client.stopped.wait(0.1) and gui.pc_place._touched[0] > before
    got["alone"] = True
    got["press"](gui.ESC)
    app.processEvents()
    assert win.client.stopped.wait(5)


@pytest.mark.parametrize("on_touch", ["go_on", "stop"])
def test_esc_ends_every_task_also_one_that_waits_for_an_answer(doing, app, monkeypatch, on_touch):
    got = {}
    monkeypatch.setattr(gui, "_make_listener", lambda on_press, on_release, *a, **kw: got.update(press=on_press) or FakeListener())
    monkeypatch.setattr(gui.pc_place, "esc_alone", lambda: True)
    monkeypatch.setitem(gui.core.KEY_MAP, "ctrl", {"CTRL"})
    doing.cfg.update(key="ctrl", pc_on_touch=on_touch)
    works, presses, asks, recall = doing.at_work(), doing.at_work(typing=True), doing.at_work(), doing.at_work()
    monkeypatch.setattr(asks, "open_question", lambda: {"approve": {}})
    recall.backend = "recall"                           # an answer that is only read: Esc in another program leaves it alone
    doing.restart_listener()
    doing.recorder.start()                              # while they dictate, Esc is for the dictation
    got["press"](gui.ESC)
    app.processEvents()
    assert not works.client.stopped.wait(0.1)
    doing._discard_take()
    got["press"](gui.ESC)
    app.processEvents()
    assert all(w.client.stopped.wait(5) for w in (works, presses, asks)) and not recall.client.stopped.is_set()


def test_a_task_hears_from_the_keyboard_that_somebody_is_writing_until_they_speak(doing, app, monkeypatch):
    got, letter = {}, type("Key", (), {"char": "a"})()
    monkeypatch.setattr(gui, "_make_listener", lambda on_press, on_release, *a, **kw: got.update(press=on_press) or FakeListener())
    monkeypatch.setattr(gui.pc_place, "_wrote", [0.0])
    monkeypatch.setitem(gui.core.KEY_MAP, "ctrl", {"CTRL"})
    monkeypatch.setitem(gui.core.KEY_MAP, "shift", {"SHIFT"})
    monkeypatch.setattr(gui, "route_key", lambda *a: "tolerated")
    doing.cfg.update(key="ctrl", do_key="shift")
    doing.restart_listener()
    for speaks in ("CTRL", "SHIFT"):
        got["press"](letter, True)                      # a program types: that is nobody writing
        assert not gui.pc_place._wrote[0]
        got["press"](letter)
        assert gui.pc_place._wrote[0] > 0
        got["press"](speaks)
        assert not gui.pc_place._wrote[0]


def test_stop_said_to_do_it_ends_the_task_and_is_no_task_of_its_own(doing, app, monkeypatch):
    asked, done = [], []
    monkeypatch.setattr(doing.assist, "instant", lambda text, front=None: done.append(text))
    doing.bridge.ask_bot.disconnect()
    doing.bridge.ask_bot.connect(lambda question, *a: asked.append(question))
    win = doing.at_work()
    doing._assist_words(pie.assist_entry(doing.cfg, pie.PC_ID), "Stopp, bitte!")
    app.processEvents()
    assert win.client.stopped.wait(5) and asked == [] and done == []
    win.streaming = False
    doing._assist_words(pie.assist_entry(doing.cfg, pie.PC_ID), "Stopp")         # nothing at work: the music, perhaps
    assert done == ["Stopp"]


def test_words_on_their_way_into_a_window_are_known_until_they_are_there(doing, app, monkeypatch):
    going = threading.Event()
    monkeypatch.setattr(gui.core, "type_text", lambda *a, **kw: going.wait(5))
    assert not gui.pc_place.busy_speaking()
    doing.set_status("transcribing", "")
    assert gui.pc_place.busy_speaking()
    doing.on_transcribed("Hallo")
    assert doing._status[0] == "ready" and gui.pc_place.busy_speaking()
    going.set()
    for t in doing._typers:
        t.join(5)
    assert not gui.pc_place.busy_speaking()


def test_a_question_that_waits_is_answered_with_the_hotkey_not_stopped(doing, app, monkeypatch):
    win = doing.at_work()
    monkeypatch.setattr(win, "open_question", lambda: {"approve": {}})
    doing.on_press()
    assert doing.recording_active and not win.client.stopped.wait(0.1)
    doing._discard_take()


def test_the_keys_a_task_presses_itself_do_not_stop_it(doing, app):
    win = doing.at_work(typing=True)
    doing.on_press()                    # AltGr for an @: the test Brepper's hotkey
    doing.on_release()
    doing.on_do_key_press()             # Shift for a capital letter
    assert not win.client.stopped.wait(0.1) and not doing.recording_active and not doing.key_held


def test_the_key_of_do_it_records_with_the_circle_alone_and_sends_it_there(doing, app, monkeypatch):
    sent, shown = [], []
    monkeypatch.setattr(doing, "stop_and_transcribe", lambda mode=None: sent.append(mode))
    monkeypatch.setattr(doing, "_pie_show", lambda ring, pos=None, title="", centre="": shown.append((ring, centre)))
    monkeypatch.setattr(doing, "_active_wid", lambda: 77)
    woken = []
    monkeypatch.setattr(doing.assist, "get_ready", woken.append)
    doing.on_do_key_press()
    assert not doing.recording_active and not woken  # not yet: Shift for a capital letter is no task
    doing._do_key_start(doing.press_time)            # held alone the moment (DO_KEY_WAIT_MS)
    assert woken == [77]                             # the window it is about wakes while the task is still being said
    assert doing.recording_active and shown == [([], "Do it")] and doing._press_wid == 77
    doing.on_do_key_release()
    assert [m["id"] for m in sent] == [pie.PC_ID] and not doing.recording_active and not doing.key_held


def test_resting_on_do_it_wakes_the_window_once_and_a_mode_of_text_wakes_nothing(window, app, monkeypatch):
    from PyQt6.QtCore import QPoint
    where, woken = _real_pointer(monkeypatch, (500, 400)), []
    monkeypatch.setattr(window.assist, "get_ready", woken.append)
    monkeypatch.setattr(window, "_active_wid", lambda: 77)
    window.cfg.update(mode="ptt", polish_enabled=True, pc_enabled=True, do_agreed=True, pie_count=4, pie_slots=[pie.PC_ID, "", "mode:Email", ""],
                      polish_modes=[{"name": "Email", "instructions": "mail"}])
    window.on_press()
    for y, want in ((120, []), (-120, [77]), (120, [77]), (-120, [77])):
        where["pos"] = window._pie.centre + QPoint(0, y)
        window._pie_tick()
        assert woken == want, y
    window._pie_stop()
    window._discard_take()


def test_shift_for_a_capital_letter_or_a_click_is_no_task(doing, app, monkeypatch):
    sent = []
    monkeypatch.setattr(doing, "stop_and_transcribe", lambda mode=None: sent.append(mode))
    doing.on_do_key_press()
    doing.on_other_press()                           # the letter
    doing._do_key_start(doing.press_time)
    doing.on_do_key_release()
    assert not doing.recording_active and sent == []
    doing.on_do_key_press()
    doing._do_key_start(doing.press_time)
    doing._clicks = 1                                # Shift+click: marking, not a task
    doing.on_do_key_release()
    assert not doing.recording_active and sent == [] and not doing.key_held


def test_what_is_said_while_the_key_goes_down_is_recorded_too(doing, app):
    ear = doing.recorder
    doing.on_do_key_press()
    first = ear._early
    assert first is not None and not ear.recording and not doing.recording_active        # open, and still no take: Escape and the arrows mean what they did
    doing._do_key_start(doing.press_time)
    assert ear._take is first and ear._early is None and ear.opened == 1
    doing._discard_take()
    doing.recording_active = doing.key_held = doing._do_key_down = False
    doing.on_press()                                    # the hotkey: the microphone first, then the look at the windows
    assert ear.recording and ear._early is None and ear.opened == 2
    doing._discard_take()


@pytest.mark.parametrize("how", ["let go", "a letter", "typing", "bluetooth", "no model"])
def test_the_microphone_does_not_stay_open_without_a_take(doing, app, monkeypatch, how):
    ear = doing.recorder
    if how == "typing":
        doing._typed_at = time.monotonic()              # Shift for the next capital letter: not even for a moment
    ear.bluetooth = how == "bluetooth"                  # there it would turn their music into a telephone call
    doing.on_do_key_press()
    assert ear.opened == (how not in ("typing", "bluetooth"))
    if how == "let go":
        doing.on_do_key_release()
    elif how == "a letter":
        doing.on_other_press()
    elif how == "no model":
        monkeypatch.setattr(core, "provider_key", lambda cfg: "")
        monkeypatch.setattr(doing, "_loading_text", lambda: "")
    if how not in ("typing", "bluetooth"):
        doing._do_key_start(doing.press_time)
    assert ear._early is None and not ear.recording and not doing.recording_active


@pytest.mark.parametrize("name, is_one", [("Headset (WH-1000XM4 Hands-Free ", True), ("Headset (Buds)", True), ("Mikrofon (HyperX Cloud III S Wi", False), ("Microphone (USB Headset)", False), ("", False)])
def test_a_bluetooth_headset_is_known_by_its_name(monkeypatch, name, is_one):
    monkeypatch.setattr(core.sd, "query_devices", lambda kind=None: {"name": name})
    assert core.Recorder.by_bluetooth() is is_one


def test_a_click_before_the_key_is_no_typing():
    assert gui.is_mouse(("mouse", "right")) and gui.is_mouse(types.SimpleNamespace(code=0x111)) and not gui.is_mouse("a") and not gui.is_mouse(types.SimpleNamespace(code=30))


def test_a_tap_on_the_key_of_do_it_stops_the_task(doing, app):
    win = doing.at_work()
    doing.on_do_key_press()
    doing.on_do_key_release()
    assert win.client.stopped.wait(5) and not doing.key_held and not doing.recording_active


@pytest.fixture
def lesson_runs(doing):
    """A lesson (pc_show.py) waits for the person in an answer window."""
    import lesson
    win, told = doing.at_work(), []
    one = types.SimpleNamespace(c=win.client, hear=lambda kind: told.append(kind) or True)
    lesson.begin(one)
    yield win, told
    lesson.end(one)


@pytest.mark.parametrize("on_touch", ["go_on", "stop"])
def test_a_lesson_goes_on_while_they_say_something_to_it(doing, app, lesson_runs, on_touch):
    win, told = lesson_runs
    doing.cfg.update(mode="ptt", pc_on_touch=on_touch)
    doing.on_do_key_press()                             # the key of "Do it", held
    doing._do_key_start(doing.press_time)
    assert doing.recording_active and not win.client.stopped.wait(0.1)
    doing._discard_take()
    doing.recording_active = doing.key_held = doing._do_key_down = False
    doing.on_press()                                    # the hotkey, held
    assert doing.recording_active and not win.client.stopped.wait(0.1)
    doing._discard_take()
    doing.recording_active = doing.key_held = False
    doing.on_do_key_press()                             # and a tap alone still ends it
    doing.on_do_key_release()
    assert win.client.stopped.wait(5)


@pytest.mark.parametrize("place", [pie.PC_ID, pie.RECALL_ID])
def test_words_for_a_lesson_open_no_window(doing, lesson_runs, place):
    asked = []
    doing.bridge.ask_bot.disconnect()
    doing.bridge.ask_bot.connect(lambda question, *a: asked.append(question))
    doing._assist_words({"id": place}, "Ich finde es nicht")
    assert lesson_runs[1] == ["again"] and asked == []


def test_what_is_written_into_the_window_of_a_lesson(doing, lesson_runs):
    win, told = lesson_runs
    win.queue("Wo denn?")
    assert told == ["again"] and not win._queued
    win.queue("Wie wird das Wetter?")                   # something else: the lesson ends, then it is asked
    assert told == ["again", "end"] and win._queued == "Wie wird das Wetter?"


def test_the_key_of_do_it_is_routed_apart_from_the_hotkey(doing, app, monkeypatch):
    got = {}
    monkeypatch.setattr(gui, "_make_listener", lambda on_press, on_release, *a, **kw:
                        got.update(press=on_press, release=on_release) or FakeListener())
    monkeypatch.setitem(gui.core.KEY_MAP, "ctrl", {"CTRL"})        # pynput's keys are stand-ins here
    monkeypatch.setitem(gui.core.KEY_MAP, "shift", {"SHIFT"})
    events = []
    doing.bridge.do_key_press.connect(lambda: events.append("do down"))
    doing.bridge.do_key_release.connect(lambda: events.append("do up"))
    doing.bridge.hotkey_press.connect(lambda: events.append("hotkey"))
    doing.cfg.update(key="ctrl", do_key="shift")
    doing.restart_listener()
    got["press"]("SHIFT")
    got["release"]("SHIFT")
    got["press"]("CTRL")
    app.processEvents()
    assert events == ["do down", "do up", "hotkey"]
    doing.cfg.update(pc_enabled=False)                    # switched off: at once Shift is Shift
    events.clear()
    got["press"]("SHIFT")
    app.processEvents()
    assert "do down" not in events


def test_yes_said_to_do_it_answers_its_question(window, monkeypatch):
    win = window._new_answer_window("pc")
    asked = []
    monkeypatch.setattr(win, "said", lambda text: asked.append(text) or True)
    monkeypatch.setattr(window, "_ask", lambda *a, **kw: asked.append("a new task"))
    window.on_ask_bot("Ja, bitte.", backend="pc")
    assert asked == ["Ja, bitte."]
    win.close()
