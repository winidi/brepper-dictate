"""The set-up: what a stranger sees after the installer, without a question they cannot answer."""
import time

import pytest
from PyQt6.QtWidgets import QApplication

import cloud_client
import cloud_guard
import core
import i18n
import loads
import local_stt
import pie
import polish
import this_pc
import welcome
from fake_cloud import KEY, FakeCloud

STRONG, MIDDLE, WEAK = ("NVIDIA GeForce RTX 4070", 12.9, "32.0.15.9636"), ("AMD Radeon RX 6600", 8.6, "31.0.1.2"), ("Intel(R) UHD Graphics", 0.13, "31.0.101.2111")


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


CODE = "dictate://join?control=https%3A%2F%2Fnet.brepper.com&key=k&pin=p&tls=t&server=http%3A%2F%2Fws%3A8000&token=yk_x&name=Workstation"


def test_a_code_is_found_inside_the_invitation_message():
    msg = f"Du kannst Brepper Dictate mit meinem PC nutzen:\n\n1. Installieren …\n\n{CODE}\n"
    assert welcome.find_code(msg) == CODE
    assert welcome.find_code("(dictate://setup?server=http://pc:8000&token=t).") == "dictate://setup?server=http://pc:8000&token=t"
    assert welcome.find_code("nothing here") == ""


class There:
    """What this computer has, for the test to change."""

    def __init__(self):
        self.speech, self.brain, self.browser, self.mic, self.card = False, False, False, this_pc.OK, WEAK
        self.started = []


@pytest.fixture
def there(monkeypatch):
    t = There()
    monkeypatch.setattr(local_stt, "model_installed", lambda model="": t.speech)
    monkeypatch.setattr(polish, "installed", lambda cfg: t.brain)
    monkeypatch.setattr(this_pc, "microphone", lambda: t.mic)
    monkeypatch.setattr(this_pc, "graphics", lambda: t.card)
    monkeypatch.setattr(this_pc, "system_tongue", lambda: "en")
    monkeypatch.setattr(i18n, "language", lambda: "en")
    return t


@pytest.fixture
def make(app, there):
    made = []

    def go(start="hello", clipboard="", link_ok=True, **cfg):
        app.clipboard().setText(clipboard)
        cfg = {**core.DEFAULT_CONFIG, "circle_spot": True, **cfg}
        linked, saved = [], []
        speech, brain = loads.Load(None), loads.Load(None)
        speech.start, brain.start = lambda: there.started.append("speech"), lambda: there.started.append("brain")
        dlg = welcome.WelcomeDialog(cfg, lambda code: linked.append(code) or link_ok, lambda v: (saved.append(v), cfg.update(v)), None,
                                    speech, brain, lambda: there.browser, start)
        dlg.linked, dlg.saved = linked, saved
        made.append(dlg)
        dlg.show()
        return dlg
    yield go
    for d in made:
        d.close()


def seen(w):
    return w.isVisibleTo(w.window())


def put(load, state, text="", share=None):
    load.state, load.text, load.share = state, text, share
    load.changed.emit()


# --- dictating ----------------------------------------------------------------------------------------------------------------------------

def test_one_click_chooses_and_loads_and_the_next_page_says_what_to_do(make, there):
    dlg = make()
    assert dlg.page() == "hello" and "670 MB" in dlg.hello_load.text()
    dlg.next_btn.click()
    assert dlg.page() == "try" and there.started == ["speech"]
    assert {k: dlg.saved[0][k] for k in ("provider", "model")} == {"provider": "parakeet_local", "model": "parakeet-tdt-0.6b-v3-int8"}
    assert dlg.cap.text() == "Ctrl" and dlg.next_btn.isEnabled()        # nobody has to wait for the download
    put(dlg.speech, loads.LOADING, "212 / 640 MB", .33)
    # nothing to hold or say yet, and nothing urges to go on: the exercise comes by itself
    assert not seen(dlg.cap) and not seen(dlg.example) and not seen(dlg.words_box) and "by itself" in dlg.try_hint.text()
    assert not dlg.next_btn.isDefault() and dlg.next_btn.isEnabled()
    assert seen(dlg.load_bar) and dlg.load_bar.value() == 330 and "212" in dlg.load_text.text()
    put(dlg.speech, loads.WAITING, "No connection to the internet.", .33)
    assert seen(dlg.load_bar) and "No connection" in dlg.load_text.text() and not seen(dlg.retry_btn)
    put(dlg.speech, loads.FAILED, "There is not enough room on the disk")
    assert seen(dlg.retry_btn) and "room" in dlg.load_text.text() and not seen(dlg.try_hint) and not seen(dlg.cap)
    dlg.retry_btn.click()
    assert there.started == ["speech", "speech"]
    there.speech = True
    put(dlg.speech, loads.READY, "", 1.0)
    assert not seen(dlg.load_text) and not seen(dlg.load_bar) and not seen(dlg.retry_btn) and dlg.title.text() == "Try it out"
    assert seen(dlg.cap) and seen(dlg.example) and seen(dlg.words_box) and "say the sentence" in dlg.try_hint.text() and dlg.next_btn.isDefault()


def test_who_starts_brepper_is_told_the_risk_before_the_first_dictation(make, there):
    d = make()
    assert d.page() == "hello" and d.hello_risk.isVisibleTo(d)
    text = d.hello_risk.text().lower()
    assert ("own risk" in text or "eigene gefahr" in text) and "beta" in text and "recall" in text


def test_the_installer_says_so_too_in_both_languages():
    from pathlib import Path
    folder = Path(__file__).resolve().parent.parent / "packaging" / "windows"
    script = (folder / "dictate.iss").read_text(encoding="utf-8-sig")
    for name, words in (("notice.de.txt", ("eigene Gefahr", "Beta", "haftet")), ("notice.en.txt", ("own risk", "beta", "liable"))):
        raw = (folder / name).read_bytes()
        assert raw.startswith(b"\xef\xbb\xbf"), "without the mark Setup reads the umlauts wrong"
        assert all(w in raw.decode("utf-8-sig") for w in words) and f'LicenseFile: "{name}"' in script


def test_the_first_sentence_has_no_name_in_it_that_can_be_misheard():
    import i18n_setup
    import inspect
    english = "“Hello, today I am writing with my voice.”"
    assert english in inspect.getsource(welcome) and "Brepper" not in i18n_setup.DE[english]


def test_the_first_words_show_and_so_does_what_went_wrong(make, there):
    there.speech = True
    dlg = make("try")
    dlg.listening(True)
    assert dlg.words.text() == "I am listening …"
    dlg.listening(False)
    dlg.trouble("That was too short.")
    assert dlg.words.text() == "That was too short." and dlg.title.text() == "Try it out"
    dlg.heard("Hello Brepper")
    assert dlg.words.text() == "Hello Brepper" and dlg.title.text() == "It works!" and dlg.face.state == "happy"


@pytest.mark.parametrize("state, word", [(this_pc.NONE, "no microphone"), (this_pc.BLOCKED, "Windows does not let"), (this_pc.MUTED, "muted")])
def test_a_microphone_that_cannot_hear_is_said_before_anyone_speaks(make, there, monkeypatch, state, word):
    opened = []
    monkeypatch.setattr(this_pc, "open_microphone_settings", opened.append)
    monkeypatch.setattr(core, "IS_WINDOWS", True)
    there.mic = state
    dlg = make("try")
    assert seen(dlg.mic_box) and word in dlg.mic_text.text()
    dlg.mic_btn.click()
    assert opened == [state]
    there.mic = this_pc.OK
    dlg._look()                             # plugged in, or switched on: noticed by itself
    assert not seen(dlg.mic_box)


def test_another_key_or_a_tap_is_there_for_who_asks(make, there):
    there.speech = True
    dlg = make("try", provider="parakeet_local")
    assert not seen(dlg.key_row)
    dlg.key_link.click()
    assert seen(dlg.key_row) and not seen(dlg.key_link)
    dlg.key_box.setCurrentIndex(dlg.key_box.findData("f8"))
    dlg.r_tap.click()
    assert dlg.saved[-1] == {"mode": "toggle", "key": "f8"} and dlg.cap.text() == "F8" and "Tap" in dlg.try_hint.text()


def test_the_keys_are_called_as_they_are_printed(monkeypatch):
    monkeypatch.setattr(i18n, "_lang", "de")
    assert welcome.key_name("ctrl") == "Strg" and welcome.key_name("ctrl_r") == "Strg rechts" and welcome.key_name("caps_lock") == "Feststelltaste"
    assert welcome.talk_key({"key": "ctrl"}) == "Strg"
    assert welcome.talk_key({"key": "ctrl", "pc_enabled": True, "do_key": "ctrl_r"}) == "Strg links"


# --- "Do it" --------------------------------------------------------------------------------------------------------------------------------

def test_do_it_stays_off_until_it_is_switched_on_and_then_has_a_key_and_a_place(make, there):
    there.speech = True
    dlg = make("try")
    dlg.next_btn.click()
    assert dlg.page() == "do" and not dlg.cfg["pc_enabled"] and "never types a password" in " ".join(x.text() for x in dlg.do_off.findChildren(welcome.QLabel))
    dlg.next_btn.click()
    assert dlg.page() == "do" and dlg.cfg["pc_enabled"] and dlg.cfg["do_agreed"] and dlg.cfg["do_key"] == "ctrl_r" and dlg.do_cap.text() == "Right Ctrl"
    ring = pie.slot_ids(dlg.cfg)
    assert ring[len(ring) // 4] == pie.PC_ID and pie.SPOT_ID in ring and pie.CLEAN_ID in ring       # on the right; the others are still there
    dlg.did(True, "Calculator is open.")
    assert dlg.title.text() == "It works!" and dlg.do_status.text() == "Calculator is open."


def test_skipping_it_switches_nothing_on(make, there):
    dlg = make("try")
    dlg.go("do")
    dlg.later_btn.click()
    assert dlg.page() == "all" and not dlg.cfg["pc_enabled"] and dlg.saved == []


def test_a_circle_somebody_arranged_and_a_key_somebody_chose_stay(there):
    full = ["mode:English", pie.SPOT_ID, pie.CLEAN_ID, "mode:Email"]
    cfg = {**core.DEFAULT_CONFIG, "pie_slots": full, "do_key": "shift"}
    assert welcome.do_values(cfg) == {"pc_enabled": True, "do_agreed": True}
    assert welcome.do_values({**cfg, "pie_slots": [*full[:3], ""]})["pie_slots"] == [*full[:3], pie.PC_ID]
    assert "do_key" not in welcome.do_values({**cfg, "do_key": "", "key": "ctrl_r"})


# --- the language model -----------------------------------------------------------------------------------------------------------------------

def test_this_computer_decides_which_way_is_shown(make, there):
    assert this_pc.text_model(STRONG) == ("gemma4-12b-q4", "cuda") and this_pc.text_model(MIDDLE) == ("gemma4-e4b-q4", "vulkan")
    assert this_pc.text_model(WEAK) == ("", "") and this_pc.text_model(("", 0.0, "")) == ("", "")
    assert this_pc.text_model(("NVIDIA GeForce RTX 3080", 10.7, "31.0.15.3179")) == ("gemma4-12b-q4", "vulkan")      # an old driver
    there.card = STRONG
    dlg = make("try", pc_enabled=True)
    dlg.go("brain")
    assert seen(dlg.own_part) and not seen(dlg.cloud_part) and "7.0 GB" in dlg.own_text.text() and dlg.next_btn.text() == "Download"
    dlg.next_btn.click()
    assert there.started == ["brain"] and dlg.saved == []            # nothing is switched on before it is there
    put(dlg.brain_load, loads.LOADING, "1 / 7 GB", .1)
    assert dlg.next_btn.text() == "Next" and seen(dlg.own_bar)
    dlg.next_btn.click()
    assert dlg.page() == "all" and "10 %" in dlg.parts["brain"][1].text()
    there.card = WEAK
    dlg = make("try", pc_enabled=True)
    dlg.go("brain")
    assert seen(dlg.cloud_part) and not seen(dlg.own_part) and not dlg.next_btn.isEnabled() and "too weak" in dlg.cloud_text.text()


def wait_for(app, cond, seconds=10):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not cond():
        app.processEvents()
        time.sleep(0.005)
    assert cond()


@pytest.fixture
def cloud(monkeypatch, tmp_path):
    monkeypatch.setattr(cloud_guard, "ledger", cloud_guard.Ledger(tmp_path / "spent.json"))
    with FakeCloud() as c:
        for name in ("mistral", "openai"):
            monkeypatch.setitem(cloud_client.cloud_models.PROVIDERS, name,
                                __import__("dataclasses").replace(cloud_client.cloud_models.PROVIDERS[name], url=c.base(name), url_eu="", eu_first=False))
        c.answer = lambda messages, schema: '{"number": 5, "why": "it says so"}' if schema else "red"
        yield c


def test_a_service_needs_a_key_a_yes_and_a_test_that_works(make, there, app, cloud, monkeypatch):
    dlg = make("try", pc_enabled=True)
    dlg.go("brain")
    dlg.key_edit.setText("a-wrong-key-0123")
    assert not dlg.next_btn.isEnabled()                          # the yes is missing
    dlg.yes_box.click()
    assert dlg.next_btn.isEnabled() and dlg.saved == [] and not cloud.requests
    dlg.next_btn.click()
    wait_for(app, lambda: dlg.face.state == "sorry")
    assert dlg.saved == [] and dlg.cloud_status.text() and dlg.page() == "brain"      # nothing is kept of a key that does not work
    app.clipboard().setText(KEY + "\n")
    dlg.paste_btn.click()
    dlg.next_btn.click()
    wait_for(app, lambda: dlg.saved)
    kept = dlg.saved[0]
    assert kept["assist_where"] == "cloud" and kept["cloud_provider"] == "mistral" and kept["cloud_agreed"]["provider"] == "mistral" and not kept["cloud_pictures"]
    assert cloud_guard.reveal(kept["cloud_keys"]["mistral"]) == KEY and welcome.brain(dlg.cfg) == "cloud"
    if core.IS_WINDOWS:
        assert KEY not in str(kept)
    assert dlg.key_edit.text() == "" and dlg.next_btn.text() == "Next" and not seen(dlg.yes_box)
    dlg.next_btn.click()
    assert "Mistral" in dlg.parts["brain"][1].text()


def test_another_service_asks_for_its_own_yes(make, there, cloud):
    dlg = make("try")
    dlg.go("brain")
    dlg.key_edit.setText(KEY)
    dlg.yes_box.click()
    dlg.provider_box.setCurrentIndex(dlg.provider_box.findData("openai"))
    assert not dlg.yes_box.isChecked() and dlg.key_edit.text() == "" and "OpenAI" in dlg.leaves.text() and not dlg.next_btn.isEnabled()


# --- everything else --------------------------------------------------------------------------------------------------------------------------

def test_the_browser_is_offered_with_do_it_and_noticed_by_itself(make, there, app):
    dlg = make("all", pc_enabled=False)
    assert not seen(dlg.parts["browser"][2])
    dlg = make("all", pc_enabled=True)
    dlg.parts["browser"][2].click()
    assert dlg.page() == "browser" and seen(dlg.browser_steps)
    dlg.copy_page_btn.click()
    assert app.clipboard().text() == "chrome://extensions"
    there.browser = True
    dlg._look()
    assert dlg.title.text() == "The browser is connected" and not seen(dlg.browser_steps)


def test_who_has_everything_sees_everything_green(make, there):
    there.speech = there.browser = True
    dlg = make("all", pc_enabled=True, do_key="shift", assist_url="http://127.0.0.1:1/v1", assist_where="server")
    colours = {s[1] for s in dlg.states().values()}
    assert colours == {welcome.theme.OK} and dlg.saved == []
    dlg.next_btn.click()
    assert dlg.result() == welcome.QDialog.DialogCode.Accepted and dlg.saved == []


def test_a_code_on_the_clipboard_is_offered_and_connected(make, there):
    dlg = make(clipboard="Hier: " + CODE)
    assert seen(dlg.code_box) and dlg.code_edit.text() == CODE and dlg.next_btn.text() == "Connect"
    dlg.next_btn.click()
    assert dlg.linked == [CODE] and dlg.page() == "try" and there.started == []


def test_a_failed_connection_stays_on_the_first_page(make):
    dlg = make(clipboard=CODE, link_ok=False)
    dlg.next_btn.click()
    assert dlg.linked == [CODE] and dlg.page() == "hello"
    dlg.code_edit.setText("hello")
    dlg.next_btn.click()
    assert dlg.linked == [CODE] and "dictate://" in dlg.code_note.text()


def test_set_it_up_myself_closes_at_once(make):
    dlg = make()
    dlg.own_link.click()
    assert dlg.choice == welcome.USE_ADVANCED and dlg.result() == welcome.QDialog.DialogCode.Accepted
    assert dlg.linked == dlg.saved == []


def test_the_recognition_fits_language_and_computer(monkeypatch):
    assert this_pc.speech_model("de", "de", 4) == local_stt.DEFAULT_MODEL
    assert this_pc.speech_model("en", "en", 16) == this_pc.speech_model("en", "pl", 2) == local_stt.MULTILINGUAL_MODEL
    assert this_pc.speech_model("en", "en", 2) == "parakeet-tdt-110m-en"


@pytest.mark.skipif(not core.IS_WINDOWS, reason="the registry of Windows")
def test_the_microphone_is_judged_without_opening_it(monkeypatch):
    said = {}
    monkeypatch.setattr(this_pc, "_value", lambda root, path, name: said.get(path.rsplit("\\", 1)[-1]))
    monkeypatch.setattr(this_pc, "_microphone_volume", lambda: 80)
    assert this_pc.microphone() == this_pc.OK
    said["NonPackaged"] = "Deny"
    assert this_pc.microphone() == this_pc.BLOCKED
    said.clear()
    monkeypatch.setattr(this_pc, "_microphone_volume", lambda: 0)
    assert this_pc.microphone() == this_pc.MUTED

    def none():
        raise OSError("method 4: 0x80070490")
    monkeypatch.setattr(this_pc, "_microphone_volume", none)
    assert this_pc.microphone() == this_pc.NONE


def test_the_window_is_never_higher_than_the_screen(make, there, app):
    for card in (STRONG, WEAK):
        there.card = card
        dlg = make("try")
        for page in welcome.PAGES:
            dlg.go(page)
            for _ in range(4):
                app.processEvents()
            screen = dlg.screen().availableGeometry().height()
            assert dlg.height() <= screen - 60
            assert dlg.scroll.verticalScrollBar().maximum() == 0 or dlg.height() == screen - 60, page
