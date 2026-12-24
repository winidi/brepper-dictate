"""misheard.py: words the speech recognition got wrong, put right with what is on the screen. No network, no model, no window."""
import json
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import core  # noqa: E402
import misheard  # noqa: E402
import pc_open  # noqa: E402

SHOP = ["Übersicht", "Graphen", "Tabelle", "Berichte", "Unique Visitors", "Sticker", "Einstellungen", "Warenkorb", "Preis", "Mine", "Abbrechen", "Speichern"]


@pytest.fixture(autouse=True)
def _clean(monkeypatch, request):
    """As on every computer: the lists of words alone, except where a test asks for Windows' own checker."""
    if "speller" not in request.fixturenames:
        monkeypatch.setattr(misheard, "_spelled_right", lambda word, lang: None)
    misheard.saw(0, ())
    misheard._told.clear()
    monkeypatch.setitem(misheard._own_words, "words", ())
    monkeypatch.setitem(misheard._own_words, "for", None)
    monkeypatch.setattr(pc_open, "_programs", [])
    monkeypatch.setattr(pc_open, "_index", (None, None))


@pytest.fixture
def speller():
    pass


def right(said, names=SHOP, **more):
    return misheard.repair(said, misheard.Names(screen=names, **more))


@pytest.mark.parametrize("said, meant", [
    ("Zeig mir mal die Grafen, da ist ja so eine Tabelle.", "Zeig mir mal die Graphen, da ist ja so eine Tabelle."),
    ("Wo finde ich denn die Stika?", "Wo finde ich denn die Sticker?"),
    ("Klick auf Uniek Visitors.", "Klick auf Unique Visitors."),
])
def test_what_is_on_the_screen_puts_a_word_right(said, meant):
    assert right(said).text == meant


@pytest.mark.parametrize("said", [
    "Er verzog keine Miene.",                                   # a word that does exist, in a sentence that is not about the screen
    "Erzähl mir was über die Grafen von Hohenlohe.",
    "Du musst den Reis noch waschen.",
    "Zeig mir die Berichte vom letzten Monat.",
    "Wie ist die Einstellung von dem Mann dazu?",               # only another form of the word
    "Schreib Anna, dass ich morgen später komme.",
    "Mach das Fenster zu.", "Ja.", "Nein, das andere.", "", "3 mal 4", "https://example.org/a?b=c",
])
def test_what_fits_stays_as_it_was_said(said):
    assert right(said).text == said


def test_a_name_that_is_nearly_another_ones_stays():
    people = ["Björn Ostkamp", "Yvonne Drexler"]
    assert right("Schreib Björn Osterkamp eine Nachricht.", people).text == "Schreib Björn Osterkamp eine Nachricht."
    assert right("Zeig mir die Bilder von Björn Ostkam.", people).text == "Zeig mir die Bilder von Björn Ostkamp."


def test_where_something_goes_to_a_person_the_model_is_told_instead():
    r = right("Schreib Björn Osterkamp eine Nachricht.", ["Björn Ostkamp", "Yvonne Drexler"])
    assert r.text == "Schreib Björn Osterkamp eine Nachricht." and "Björn Ostkamp" in r.note


def test_two_that_fit_alike_change_nothing_and_are_told():
    r = right("Öffne die Rechnug.", ["Rechnung", "Rechnungen"])
    assert r.text in ("Öffne die Rechnug.", "Öffne die Rechnung.")          # the nearer one, or none
    r = right("Klick auf Melinger.", ["Mellinger", "Meilinger"])
    assert r.text == "Klick auf Melinger." and "Mellinger" in r.note and "Meilinger" in r.note


def test_what_is_not_sure_is_one_line_for_the_model():
    r = right("Erzähl mir was über die Grafen von Hohenlohe.")
    assert r.text.startswith("Erzähl mir was über die Grafen") and 'heard "Grafen"' in r.note and '"Graphen"' in r.note and "\n" not in r.note
    assert right("Zeig mir die Tabelle.").note == ""


def test_a_program_counts_only_when_one_is_to_be_opened():
    assert right("Öffne Audassity.", [], programs=["Audacity"]).text == "Öffne Audacity."
    assert right("Die Audassity war gut.", [], programs=["Audacity"]).text == "Die Audassity war gut."


def test_it_takes_milliseconds_with_a_full_page():
    names = misheard.Names(screen=[f"{a} {b}" for a in SHOP for b in ("Neu", "Alt", "Liste", "Archiv", "Ordner")] * 12)
    said = "Zeig mir mal die Grafen und sag mir, wie viele Leute gestern auf der Seite waren und was sie gekauft haben."
    misheard.repair(said, names)
    began = time.perf_counter()
    for _ in range(5):
        misheard.repair(said, names)
    assert (time.perf_counter() - began) / 5 < 0.15


# ---------------------------------------------------------------- while Brepper runs

def test_put_right_takes_the_window_in_front_and_no_other():
    misheard.saw(7, SHOP, "Shop")
    assert misheard.put_right({}, "Zeig mir die Grafen.", 7) == "Zeig mir die Graphen."
    assert misheard.put_right({}, "Zeig mir die Grafen.", 8) == "Zeig mir die Grafen."
    assert misheard.put_right({"do_put_right": False}, "Zeig mir die Grafen.", 7) == "Zeig mir die Grafen."


def test_the_names_of_a_window_are_soon_forgotten(monkeypatch):
    misheard.saw(7, SHOP)
    late = time.monotonic() + misheard.FRESH_S + 1
    monkeypatch.setattr(misheard.time, "monotonic", lambda: late)
    assert misheard.put_right({}, "Zeig mir die Grafen.", 7) == "Zeig mir die Grafen."


def test_a_failure_leaves_the_words(monkeypatch):
    monkeypatch.setattr(misheard, "repair", lambda *a: 1 / 0)
    assert misheard.put_right({}, "Zeig mir die Grafen.", 7) == "Zeig mir die Grafen."


def test_a_doubt_is_told_with_the_sentence_it_came_from_only():
    misheard.saw(7, SHOP)
    said = misheard.put_right({}, "Erzähl mir was über die Grafen von Hohenlohe.", 7)
    assert "Graphen" in misheard.doubts_of(said)
    assert misheard.doubts_of("Öffne den Rechner.") == ""


def test_what_the_person_told_brepper_counts():
    cfg = {"pc_wishes": "Meine Steuerberaterin ist Frau Quendlbacher.", "vocabulary": "Zweiradhaus Pöttke"}
    misheard.get_ready(cfg)
    assert misheard.put_right(cfg, "Öffne die Mail von Frau Quendelbacher.") == "Öffne die Mail von Frau Quendlbacher."
    assert "Zweiradhaus Pöttke" in misheard.hints(cfg)


def test_words_said_often_are_read_from_the_history_only_when_there_is_one(tmp_path, monkeypatch):
    import history
    path = tmp_path / "history.jsonl"
    path.write_text("\n".join(json.dumps({"text": t}) for t in ["x"] + ["Das Vormbrock ist offen.", "Der Mann ist da."] * 4), encoding="utf-8")
    monkeypatch.setattr(history, "HISTORY_PATH", path)
    monkeypatch.setattr(history, "enabled", lambda cfg: True)
    assert misheard._said_often({}) == ["Vormbrock"]
    monkeypatch.setattr(history, "enabled", lambda cfg: False)
    assert misheard._said_often({}) == []


# ---------------------------------------------------------------- what the speech recognition is told

def test_a_recognition_elsewhere_hears_nothing_of_the_screen_unless_allowed():
    misheard.saw(7, ["KSampler", "Zurück"], "Bilder")
    assert misheard.hints({}, 7) == ["KSampler"]                                    # only what it would not know
    assert misheard.hints({}, 7, outside=True) == []
    assert misheard.hints({"stt_screen_names": True}, 7, outside=True) == ["KSampler"]
    misheard.saw(7, ["KSampler"], "Bank", private="banking")
    assert misheard.hints({"stt_screen_names": True}, 7, outside=True) == []
    assert misheard.hints({"do_put_right": False}, 7) == []


def test_which_recognition_is_elsewhere():
    assert not core.heard_elsewhere({"provider": "parakeet_local"})
    assert not core.heard_elsewhere({"provider": "dictate_server", "server_url": "http://192.168.1.4:8000"})
    assert core.heard_elsewhere({"provider": "groq"})


def test_the_names_go_with_the_take(monkeypatch):
    sent = {}

    class Answer:
        status_code, text, headers = 200, "Der KSampler.", {}

        def raise_for_status(self):
            pass
    monkeypatch.setattr(core.requests, "post", lambda url, files, data, headers, timeout: sent.update(data) or Answer())
    import numpy as np
    core.transcribe(np.zeros(1600, dtype=np.int16), {"provider": "groq", "groq_api_key": "k", "vocabulary": "Pöttke"}, hints=["KSampler"])
    assert sent["prompt"] == "Pöttke, KSampler"
    core.transcribe(np.zeros(1600, dtype=np.int16), {"provider": "groq", "groq_api_key": "k", "vocabulary": "Pöttke"})
    assert sent["prompt"] == "Pöttke"


def test_the_local_recognizer_gets_names_without_signs_and_only_when_made_for_them():
    import local_stt
    import numpy as np
    told = []

    class Stream:
        class result:
            text = " da "

        def accept_waveform(self, rate, chunk):
            pass

    class Engine:
        def create_stream(self, names=None):
            told.append(names)
            return Stream()

        def decode_stream(self, s):
            pass
    rec = local_stt.LocalRecognizer.__new__(local_stt.LocalRecognizer)
    rec._recognizer, rec._decode_lock, rec._ready, rec.hinted = Engine(), local_stt.threading.Lock(), local_stt.threading.Event(), True
    rec._ready.set()
    audio = np.ones(1600, dtype=np.float32)
    assert rec.transcribe(audio, hints=["KSampler", "A/B:2.0", "#"]) == "da"
    rec.transcribe(audio)
    rec.hinted = False
    rec.transcribe(audio, hints=["KSampler"])
    rec.hinted = True
    rec.transcribe(audio, hints=[("Brepper", 2.0), "KSampler"])     # one that matters more
    assert told == ["KSampler/A B 2.0", None, None, "Brepper :2/KSampler"]


def test_the_pieces_for_it_come_from_the_models_own_list(tmp_path):
    import local_stt
    (tmp_path / "tokens.txt").write_text("<unk> 0\n▁da 1\ns 2\n", encoding="utf-8")
    assert local_stt._pieces(tmp_path).read_text(encoding="utf-8") == "<unk>\t-0.0\n▁da\t-1.0\ns\t-2.0\n"


# ---------------------------------------------------------------- the window is read while they speak

class _Window:
    hwnd, exe, program, title, own = 7, "shop.exe", "Shop", "Shop", False


class _Desk:
    def __init__(self, w=None, page=None):
        self.w, self.page, self.bridge = w or _Window(), page, self
        self.asked = []

    def front(self):
        return self.w

    def window(self, hwnd):
        return self.w

    def why_not(self):
        return ""

    def is_browser(self, w):
        return self.page is not None

    def connected(self):
        return True

    def call(self, op, **args):
        self.asked.append(op)
        return {"tabs": {"tabs": [{"active": True, "url": self.page, "title": "Shop"}]},
                "tree": {"tree": json.dumps({"controls": [{"id": 1, "name": "Graphen"}]})}, "text": {"text": "Umsatz nach Regionen\n" + "Ein langer Satz, der keine Überschrift ist, weil er einfach nicht aufhört.\n"}}[op]

    def controls(self, w):
        class C:
            name = "Graphen"
        return [C()]


def test_a_window_and_a_page_are_read_and_one_brepper_keeps_out_of_is_not(monkeypatch):
    import pc_agent
    monkeypatch.setattr(pc_agent, "_ready", {})
    pc_agent._wake_window({}, None, 7, _Desk())
    assert misheard._in_front(7)["names"] == ["Graphen"]
    pc_agent._wake_window({}, None, 7, _Desk(page="https://shop.example/"))
    assert misheard._in_front(7)["names"] == ["Graphen", "Umsatz nach Regionen"]
    desk = _Desk(page="https://shop.example/")
    pc_agent._wake_window({"pc_never": ["shop.example"]}, None, 7, desk)
    assert not misheard._in_front(7).get("names") and desk.asked == ["tabs"]


def test_the_model_is_told_what_is_open(monkeypatch):
    import inspect

    import pc_agent
    assert "misheard.doubts_of(goal)" in inspect.getsource(pc_agent.PcClient._next_step)


def test_the_words_shown_are_the_ones_put_right(monkeypatch):
    import gui
    monkeypatch.setattr(gui.pc_place, "touched", lambda *a: None)
    out = []

    class Signal:
        def emit(self, *a):
            out.append(a)

    class Bridge:
        ask_bot = quiet_started = Signal()

    class App:
        cfg, _press_wid, bridge, _answers = {}, 7, Bridge(), []

        class assist:
            @staticmethod
            def instant(raw, front):
                out.append(("instant", raw))
    misheard.saw(7, SHOP)
    App._at_work = lambda self: []
    gui.MainWindow._assist_words(App(), {"id": gui.pie.PC_ID}, "Zeig mir die Grafen.") 
    assert ("instant", "Zeig mir die Graphen.") in out and out[-1][0] == "Zeig mir die Graphen."


@pytest.mark.skipif(sys.platform != "win32", reason="the spell checker of Windows")
def test_windows_own_checker_knows_words_no_list_has(speller):
    if misheard._spelled_right("Haus", "de") is None:
        pytest.skip("no German checker here")
    assert misheard._spelled_right("Haustürschlüssel", "de") and not misheard._spelled_right("Stika", "de")
