"""live_desk.py: what a sentence does, on a desk that is made up."""
import threading
from types import SimpleNamespace as NS

import pytest

import core
import live_desk
import live_notes
import pc_utterances
import pc_windows
from live_desk import Desk
from live_session import Where
from live_words import Heard

W = pc_windows.Window(7, pid=1, program="Outlook", exe="outlook", title="Antwort an Weber")


class Assist:
    def __init__(self, result=None, service=None):
        self.result, self.service, self.asked, self.shown, self._undo = result, service, [], [], (None, 0)

    def instant(self, text, front=None):
        self.asked.append((text, front))
        return self.result

    def done(self, r):
        self.shown.append(r)


@pytest.fixture
def typed(monkeypatch):
    out = []
    pc_utterances.invent(monkeypatch)
    monkeypatch.setattr(core, "type_text", lambda text, app="", method="": out.append(text) or True)
    monkeypatch.setattr(pc_windows, "is_front", lambda w: True)
    monkeypatch.setattr(pc_windows, "press", lambda keys, w=None: out.append(keys) or True)
    monkeypatch.setattr(live_desk, "field_in_focus", lambda pid=0, deadline=0: (True, False))
    return out


@pytest.fixture(autouse=True)
def notes(monkeypatch, tmp_path):
    monkeypatch.setattr(live_notes, "FILE", tmp_path / "live_notes.jsonl")


def desk(assist=None, **k):
    d = Desk({"pc_enabled": True, **k.pop("cfg", {})}, assist or Assist(), **k)
    d.told = []
    d.ask = lambda backend, text, where: d.told.append((backend, text))
    return d


def do(d, kind, words, where=Where(True, "outlook", W.title, W), **k):
    return d.do(Heard(words, kind, words, **k), where)


# ================================================================ always listening, without the name
class Voice:
    speaking, lately, stops = False, ("", 0.0), 0

    def stop(self):
        self.stops += 1


def test_both_voices_count_and_are_known_again(monkeypatch):
    live, reads = Voice(), Voice()
    a = Assist()
    a._speaker = reads
    d = desk(a, speaker=live)
    monkeypatch.setattr(live_desk.time, "monotonic", lambda: 100.0)
    assert not d.speaking() and not d.echo("Öffne den Rechner.")
    reads.speaking, reads.lately = True, ("Soll ich den Rechner öffnen und die Datei löschen?", 95.0)
    assert d.speaking() and d.echo("Ich den Rechner öffnen.") and not d.echo("Mach den Tab zu.")
    assert not d.echo("Brepper, den Rechner öffnen.")               # who calls it is not itself ...
    reads.lately = "Sag einfach Brepper, öffne den Rechner.", 95.0
    assert d.echo("Brepper, öffne den Rechner.")                    # ... unless it said its name
    reads.lately = "Soll ich den Rechner öffnen und die Datei löschen?", 95.0
    reads.lately = reads.lately[0], 50.0
    assert not d.echo("Ich den Rechner öffnen.")
    d.hush()
    assert live.stops == reads.stops == 1


def test_a_question_nobody_addressed_does_not_leave_the_network():
    cfg = {"bot_url": "https://api.example.com/v1", "bot_key": "k", "bot_model": "m"}
    d = desk(cfg=cfg)
    do(d, "ask", "Wie hoch ist der Brocken?")
    do(d, "ask", "Wie hoch ist der Brocken?", guessed=True)
    d.cfg["bot_url"] = "http://127.0.0.1:8642/v1"
    do(d, "ask", "Wie hoch ist der Brocken?", guessed=True)
    assert [b for b, _ in d.told] == ["bot", "pc", "bot"]


def test_a_task_for_a_model_outside_is_asked_about_first(monkeypatch):
    import cloud_ui
    d = desk()
    monkeypatch.setattr(cloud_ui, "sign_for", lambda cfg: ("Cloud: X", "", ""))
    assert d.outside(Heard("x", "do", "x", guessed=True)) and not d.outside(Heard("x", "command", "x", guessed=True))
    monkeypatch.setattr(cloud_ui, "sign_for", lambda cfg: ("", "", ""))
    assert not d.outside(Heard("x", "do", "x", guessed=True))


@pytest.mark.parametrize("names, partial, there", [(["Versandkosten anzeigen", "Start", "Hilfe"], False, True), (["Start", "Hilfe", "Impressum"], False, False),
                                                   (["Start", "Hilfe", "Impressum"], True, None), ([], False, None)])
def test_what_is_to_be_clicked_stands_in_the_window(monkeypatch, names, partial, there):
    import win_controls

    class Found(list):
        pass
    found = Found(NS(name=n) for n in names)
    found.partial = partial
    monkeypatch.setattr(core, "IS_WINDOWS", True)
    monkeypatch.setattr(win_controls, "controls", lambda hwnd, deadline, painted: found)
    assert desk().shows("Klick mal auf Versandkosten.", W) is there and desk().shows("Klick da mal drauf.", None) is None


# ================================================================ writing
def test_words_go_into_the_field_and_can_be_taken_back(typed):
    deed = do(desk(), "write", "Vielen Dank.")
    assert deed.ok and typed == ["Vielen Dank. "]
    assert deed.undo() and typed[-1] == "ctrl+z"


@pytest.mark.parametrize("where", [Where(False, "chrome", "", W), Where(True, "chrome", "", W, "", True)])
def test_no_field_or_a_password_gets_nothing(typed, where):
    assert not do(desk(), "write", "Vielen Dank.", where).ok and typed == []


def test_a_password_field_that_has_the_keyboard_by_now(typed, monkeypatch):
    monkeypatch.setattr(live_desk, "field_in_focus", lambda pid=0, deadline=0: (True, True))
    assert not do(desk(), "write", "Vielen Dank.").ok and typed == []


def test_not_into_another_window(typed, monkeypatch):
    monkeypatch.setattr(pc_windows, "is_front", lambda w: False)
    assert not do(desk(), "write", "Vielen Dank.").ok and typed == []


def test_a_terminal_gets_no_enter_and_no_undo(typed):
    place = Where(True, "windowsterminal", "", W)
    assert not do(desk(), "write", "\n", place).ok and typed == []
    assert do(desk(), "write", "git status", place).undo is None


# ================================================================ notes
def test_a_note_without_recall_goes_into_the_file(typed):
    deed = do(desk(), "note", "Rechnung am Freitag.")
    kept = live_notes.Store().notes()
    assert deed.ok and [(n["text"], n["window"], n["app"]) for n in kept] == [("Rechnung am Freitag.", W.title, "Outlook")]
    assert deed.undo() and live_notes.Store().notes() == []


def test_with_recall_on_recall_has_it(typed):
    took, gone = [], []
    service = NS(store=object(), add_note=lambda text, **k: took.append((text, k["source"], k["front"])) or {"id": 5}, delete_note=lambda n: gone.append(n) or 1)
    deed = do(desk(Assist(service=service)), "note", "Rechnung am Freitag.")
    assert took == [("Rechnung am Freitag.", "live", W)] and live_notes.Store().notes() == []
    assert deed.undo() and gone == [5]


def test_a_note_is_not_lost_when_recall_fails(typed):
    def no(*a, **k):
        raise OSError("locked")
    do(desk(Assist(service=NS(store=object(), add_note=no))), "note", "Rechnung am Freitag.")
    assert len(live_notes.Store().notes()) == 1


def test_a_private_window_leaves_no_trace_in_a_note():
    n = live_notes.keep("Geschenkidee", "https://shop.example/x", "Uhren - [InPrivate] - Microsoft Edge", app="Edge")
    assert n["url"] == n["window"] == "" and n["app"] == "Edge"


def test_notes_are_numbered_listed_and_survive_a_broken_line():
    s = live_notes.Store()
    a, b = s.add("eins"), s.add("zwei")
    with open(s.path, "a", encoding="utf-8") as f:
        f.write("{broken\n")
    assert [n["text"] for n in s.notes()] == ["zwei", "eins"] and a["id"] != b["id"]
    assert s.delete(a["id"]) and not s.delete(a["id"]) and [n["text"] for n in s.notes()] == ["zwei"]
    with pytest.raises(ValueError):
        s.add(" … ")


def test_a_reminder_is_a_note_and_says_so(typed):
    assert "remind" in do(desk(), "note", "Erinner mich morgen an den Zahnarzt.").text
    assert not do(desk(), "note", "").ok


# ================================================================ commands and tasks
def test_a_command(typed):
    undone = []
    a = Assist(NS(ok=True, text="Louder", undo=lambda: undone.append(1) or NS(ok=True), choices=(), ask="", go=None))
    deed = do(desk(a), "command", "Mach lauter.")
    assert a.asked == [("Mach lauter.", 7)] and deed.text == "Louder" and deed.undo() and undone == [1]
    assert a._undo[0] is not None


def test_a_careful_one_asks_first(typed):
    a = Assist(NS(ok=True, text="Closed", undo=None, choices=(), ask="", go=None))
    d = desk(a)
    deed = do(d, "command", "Mach das Fenster zu.", careful=True)
    assert deed.asks and a.asked == [] and d.question()
    assert d.answer(True, "Ja").text == "Closed" and len(a.asked) == 1 and not d.question()
    do(d, "command", "Mach das Fenster zu.", careful=True)
    assert d.answer(False, "Nein").ok and len(a.asked) == 1


def test_a_command_that_asks_itself(typed):
    a = Assist(NS(ok=True, text="", undo=None, choices=(), ask="Close it anyway?", go=lambda: NS(ok=True, text="Closed", undo=None, choices=(), ask="", go=None)))
    d = desk(a)
    assert do(d, "command", "Schließ Word.").text == "Close it anyway?"
    assert d.answer(True, "Ja").text == "Closed"


def test_an_old_question_is_no_longer_open(typed, monkeypatch):
    d = desk()
    do(d, "command", "Mach das Fenster zu.", careful=True)
    t = live_desk.time.monotonic()
    monkeypatch.setattr(live_desk.time, "monotonic", lambda: t + live_desk.ASK_S + 1)
    assert not d.question()


def test_what_is_no_command_after_all_goes_to_the_model(typed):
    d = desk(Assist(None))
    assert do(d, "command", "Öffne die Sache da.").running and d.told == [("pc", "Öffne die Sache da.")]


def test_tasks_and_questions_go_to_their_window(typed):
    d = desk(cfg={"recall_enabled": True, "bot_url": "http://127.0.0.1:1"})
    for kind, backend in (("do", "pc"), ("past", "recall"), ("ask", "bot")):
        assert do(d, kind, "Worte").running and d.told[-1] == (backend, "Worte")
    d.cfg["bot_url"] = ""
    do(d, "ask", "Worte")
    assert d.told[-1] == ("pc", "Worte")


def test_what_is_switched_off_is_a_sentence(typed):
    d = desk(cfg={"pc_enabled": False, "recall_enabled": False})
    for kind in ("command", "do", "past", "ask"):
        with pytest.raises(RuntimeError):
            do(d, kind, "Worte")
    assert d.told == []


# ================================================================ stop, and questions in a window
def test_stop_ends_the_tasks_and_the_voice(typed):
    quiet, stopped = [], []
    win = NS(gone=False, streaming=True, backend="pc", open_question=lambda: None)
    other = NS(gone=False, streaming=True, backend="claude", open_question=lambda: None)
    d = desk(answers=lambda: [win, other], stop=stopped.append, speaker=NS(stop=lambda: quiet.append(1), speaking=True))
    assert d.working() and d.speaking()
    d.interrupt()
    assert stopped == [win] and quiet == [1]


def test_the_answer_goes_to_the_window_that_asks(typed):
    said = []
    win = NS(gone=False, streaming=True, backend="pc", open_question=lambda: {"type": "approval"})
    d = desk(answers=lambda: [win], reply=lambda w, text: said.append((w, text)))
    assert d.question() and d.answer(True, "Ja, mach das.").ok and said == [(win, "Ja, mach das.")]


def test_a_spoken_command_takes_the_guards_road(typed, monkeypatch):
    """Through pc_agent.instant with its check: "press Enter" in a chat asks first, and only a yes does it."""
    import pc_agent
    import pc_commands
    import pc_guard
    did, verdict = [], [pc_guard.Verdict("ask", kind="send", title="Send this?")]
    monkeypatch.setitem(pc_commands._RUN, "press", lambda c, ctx: did.append(c.args["keys"]) or pc_commands.Result(True, "Pressed."))
    monkeypatch.setattr(pc_commands, "_front", lambda ctx: W)
    monkeypatch.setattr(pc_agent.PcClient, "verdict_on", lambda self, w, action, keys: verdict[0])
    a = Assist()
    a.instant = lambda text, front=None: pc_agent.instant({"pc_enabled": True}, None, text, front)
    d = desk(a)
    deed = do(d, "command", "Drück Enter.")
    assert deed.asks and "Send this?" in deed.text and did == []
    assert d.question() and d.answer(True, "Ja").ok and did == ["enter"]
    verdict[0] = pc_guard.Verdict("never", "Not here.")
    deed = do(d, "command", "Drück Enter.")
    assert not deed.ok and not deed.asks and deed.text == "Not here." and did == ["enter"]


def test_a_no_with_what_to_do_instead_is_the_windows(typed):
    win = NS(gone=False, streaming=True, backend="pc", open_question=lambda: {"type": "approval"})
    d = desk(answers=lambda: [win])
    assert d.refuses("Nein, an Tom.") and not d.refuses("Schick es an Tom.")
    assert not desk().refuses("Nein, an Tom.")


def test_a_program_that_does_not_answer_costs_half_a_second(monkeypatch):
    import win_uia
    monkeypatch.setattr(core, "IS_WINDOWS", True)
    late = threading.Event()

    def slow(end):
        late.wait(3)
        raise OSError("gone")
    monkeypatch.setattr(win_uia, "_Com", slow)
    t = live_desk.time.monotonic()
    assert live_desk.field_in_focus(1, 0.1) == (None, False)
    assert live_desk.time.monotonic() - t < 1
    late.set()


def test_misheard_words_are_put_right_as_with_the_key_but_not_what_is_dictated(monkeypatch):
    import misheard
    monkeypatch.setattr(misheard, "put_right", lambda cfg, said, front=0: said.replace("Grafen", "Graphen"))
    d = desk()
    do(d, "do", "Zeig mir die Grafen")
    assert d.told == [("pc", "Zeig mir die Graphen")]
