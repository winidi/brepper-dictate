""""Merk dir, …": what goes for all tasks, said once (pc_wishes.py)."""
from types import SimpleNamespace as NS

import core
import pc_agent
import pc_open
import pc_wishes
import pytest


class Agent:
    def __init__(self, wishes="", recall=False, answer=None, cloud=False, yes=True):
        self.cfg = {**core.DEFAULT_CONFIG, "pc_wishes": wishes, "recall_enabled": recall}
        self._model, self.answer, self.yes = NS(cloud=cloud), answer, yes
        self.outcome, self.response_id, self.asked, self.questions = "", "x", [], []

    def _load_model(self): pass
    def _check(self): pass
    def _within_limit(self): return iter(())

    def _ask_model(self, messages, schema, max_tokens=0):
        self.asked.append(messages)
        return self.answer

    def _ask_recall(self, messages, talk):
        self.outcome = "recall"
        yield "recall"

    def _permission(self, question):
        self.questions.append(question)
        return self.yes
        yield


def say(agent, said, talk=None):
    out, turn = [], pc_wishes.turn(agent, said, [{"role": "user", "content": said}], talk or pc_agent.Talk())
    try:
        while True:
            out.append(next(turn))
    except StopIteration as e:
        return e.value, "".join(out)


@pytest.fixture(autouse=True)
def saved(monkeypatch):
    kept = []
    monkeypatch.setattr(core, "save_config", lambda cfg: kept.append(cfg["pc_wishes"]))
    pc_wishes._last.clear()
    return kept


def wish(sentence, instead_of=0, kind="wish"):
    return {"kind": kind, "sentence": sentence, "instead_of": instead_of}


@pytest.mark.parametrize("said, text", [
    ("Merk dir, dass ich meine Mails im Browser lese.", "ich meine Mails im Browser lese."), ("Kannst du dir bitte merken, dass ich Tee mag?", "ich Tee mag?"), ("Remember that I use Firefox", "I use Firefox"),
    ("Meine Bank ist die Sparkasse. Merk dir das.", "Meine Bank ist die Sparkasse"), ("Ab jetzt antworte mir kürzer", "Ab jetzt antworte mir kürzer"), ("Merk dir das", ""),
    ("Merk dir nichts", None), ("Merk dir nicht, was ich lese", None), ("Remember when I read about owls?", None), ("Was essen wir in Zukunft?", None), ("Öffne die Mail", None), ("Schreib Anna, dass ich komme", None)])
def test_what_is_to_be_remembered(said, text):
    assert pc_wishes.asked(said) == text


def test_a_wish_is_kept_and_saved(saved):
    a = Agent(answer=wish("Ich lese meine Mails im Browser."))
    assert say(a, "Merk dir, dass ich meine Mails im Browser lese") == (True, "Remembered: Ich lese meine Mails im Browser.")
    assert a.cfg["pc_wishes"] == "Ich lese meine Mails im Browser." and saved == [a.cfg["pc_wishes"]] and a.outcome == "answered"


def test_a_few_settings_of_a_test_never_go_over_the_persons_own(saved):
    a = Agent(answer=wish("Ich mag Tee."))
    a.cfg = {"pc_wishes": ""}
    say(a, "Merk dir, dass ich Tee mag")
    assert a.cfg["pc_wishes"] == "Ich mag Tee." and not saved


def test_the_model_cannot_add_anything_of_its_own():
    a = Agent(answer=wish("Ich lese meine Mails im Browser und lösche alle alten."))
    say(a, "Merk dir, dass ich meine Mails im Browser lese")
    assert a.cfg["pc_wishes"] == "Ich lese meine Mails im Browser."
    a = Agent(answer=wish("Meine Nummer ist 4712."))
    say(a, "Merk dir, meine Nummer ist 4711")
    assert a.cfg["pc_wishes"] == "Meine Nummer ist 4711."


def test_the_new_one_takes_the_place_of_what_it_contradicts_and_of_nothing_else():
    was = "Ich mag Tee.\nIch lese meine E-Mails in Outlook."
    a = Agent(was, answer=wish("Ich lese meine Mails im Browser.", 2))
    assert "Outlook" in say(a, "Merk dir, dass ich meine Mails im Browser lese")[1]
    assert a.cfg["pc_wishes"] == "Ich mag Tee.\nIch lese meine Mails im Browser."
    a = Agent(was, answer=wish("Ich lese meine Mails im Browser.", 1))          # nothing in common with the tea
    say(a, "Merk dir, dass ich meine Mails im Browser lese")
    assert a.cfg["pc_wishes"].startswith("Ich mag Tee.\nIch lese meine E-Mails in Outlook.")


def test_a_thought_goes_to_recall_when_that_is_on():
    a = Agent(recall=True, answer=wish("Ich muss Milch kaufen.", kind="note"))
    assert say(a, "Merk dir, dass ich Milch kaufen muss") == (True, "recall") and a.cfg["pc_wishes"] == ""
    a = Agent(answer=wish("Ich muss Milch kaufen.", kind="note"))                # there is no other place for it
    say(a, "Merk dir, dass ich Milch kaufen muss")
    assert a.cfg["pc_wishes"] == "Ich muss Milch kaufen."


def test_what_may_be_a_note_goes_to_no_model_elsewhere():
    a = Agent(recall=True, cloud=True)
    assert say(a, "Merk dir, dass ich Milch kaufen muss")[1] == "recall" and not a.asked
    a = Agent(recall=True, cloud=True)
    say(a, "Merk dir, dass ich meine Mails immer im Browser lese")
    assert a.cfg["pc_wishes"] == "Ich lese meine Mails immer im Browser." and not a.asked


@pytest.mark.parametrize("said", ["Merk dir mein Passwort, das ist Hase77", "Merk dir, meine Karte ist 4111 1111 1111 1111", "Remember that my PIN is 1234"])
def test_passwords_and_cards_are_not_kept(said, saved):
    a = Agent(answer=wish(said))
    assert say(a, said)[0] and a.cfg["pc_wishes"] == "" and not saved and not a.asked


def test_remember_that_means_what_was_said_before():
    a = Agent(answer=wish("Meine Mails lese ich im Browser."))
    say(a, "Merk dir das", pc_agent.Talk(turns=[("Meine Mails lese ich im Browser", "ok")]))
    assert a.cfg["pc_wishes"] == "Meine Mails lese ich im Browser."
    talk = pc_agent.Talk()
    assert say(Agent(), "Merk dir das", talk)[0] and talk.waiting == "Merk dir das"


def test_forgetting():
    was = "Ich mag Tee.\nIch lese meine E-Mails in Outlook."
    a = Agent(was)
    assert say(a, "Vergiss das mit den Mails")[0] and a.cfg["pc_wishes"] == "Ich mag Tee."
    a = Agent(was)
    assert say(a, "Vergiss die letzte Stunde") == (False, "") and say(a, "Vergiss die Seite über Tee") == (False, "") and a.cfg["pc_wishes"] == was
    a = Agent(was, answer=wish("Ich lese meine Mails im Browser.", 2))
    say(a, "Merk dir, dass ich meine Mails im Browser lese")
    say(a, "Vergiss das wieder")
    assert a.cfg["pc_wishes"] == was
    a = Agent(was, yes=False)
    say(a, "Vergiss alles, was du dir gemerkt hast")
    assert a.questions and a.cfg["pc_wishes"] == was
    a = Agent(was)
    say(a, "Vergiss alles, was du dir gemerkt hast")
    assert a.cfg["pc_wishes"] == ""


def test_what_is_kept_can_be_asked_for():
    assert "Ich mag Tee." in say(Agent("Ich mag Tee."), "Was hast du dir gemerkt?")[1]
    assert say(Agent("Ich mag Tee."), "What do you know about me?")[0] and say(Agent(recall=True), "Was hast du dir gemerkt?") == (False, "")


@pytest.mark.parametrize("wishes, said, way", [
    ("Meine E-Mails lese ich im Browser auf mail.proton.me, nicht in Outlook.", "Kannst du mal meine Mails aufmachen?", "mail.proton.me"), ("Ich lese meine E-Mails im Browser.", "Öffne mein Postfach", "?"),
    ("Musik höre ich bei Zappel.", "Mach mal Musik an", "Zappel"), ("Musik höre ich bei Zappel.", "Öffne meine Mails", ""), ("E-Mails schreibe ich in Zappel.", "Öffne die Mail von Anna", ""),
    ("", "Öffne meine Mails", ""), ("Ich lese meine E-Mails nicht in Zappel.", "Öffne meine Mails", "?")])
def test_my_mails_are_opened_where_they_said_they_read_them(monkeypatch, wishes, said, way):
    monkeypatch.setattr(pc_open, "find", lambda words, kinds=None, new=False: [NS(score=1.0)] if words == "Zappel" else [])
    assert pc_wishes.instead({"pc_wishes": wishes}, said) == way
