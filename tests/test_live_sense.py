"""live_sense.py and "decides itself" in live_session.py: with a model that says
what the test tells it, sounds that are made up and no microphone."""
import logging
from types import SimpleNamespace as NS

import numpy as np
import pytest

import live_around
import live_judge
import live_sense as sense
import live_session as ls
import pc_utterances
from live_around import Sounds
from live_sense import Sense, Signs
from live_session import BLOCK, RATE, Deed, LiveSession
from test_live_session import Desk, Hears, NoMic, S

QUIET, TALK = Signs(quiet=60.0), Signs(quiet=2.0)


@pytest.fixture(autouse=True)
def computer(monkeypatch):
    pc_utterances.invent(monkeypatch)


class Model:
    """Instead of live_judge.Judge: says the same about every sentence."""

    def __init__(self, said="computer", there=True):
        self.said, self.is_there, self.asked = said, there, []

    def ready(self):
        return self if self.is_there else None

    def there(self):
        return self.is_there

    def ask(self, messages, form):
        self.asked.append(messages)
        return {"for": self.said} if self.said else {}


def weigh(words, signs=QUIET, said="computer", **k):
    m = Model(said)
    return Sense(m).weigh(words, signs, **k), m


# ================================================================ the words
@pytest.mark.parametrize("words", [
    "Hast du schon die Spülmaschine ausgeräumt?", "Klicken Sie jetzt auf unsere Webseite.", "Das hat er gestern auch schon gesagt.", "Ja.", "Nein, lass mal.",
    "Gestern waren in Hamburg viertausend Menschen auf der Straße.", "Wann kommst du nach Hause?", "Where did you put the car keys?", "", "...",
    "Such ich nachher und dann bringe ich dir das alles auf einmal mit wenn ich wieder zu Hause bin und die Kinder im Bett sind weil vorher habe ich keine Zeit dafür."])
def test_what_nobody_says_to_a_computer_never_reaches_the_model(words):
    g, m = weigh(words)
    assert g.level == "no" and m.asked == []


@pytest.mark.parametrize("words, mild", [
    ("Öffne den Rechner.", True), ("Scroll ein bisschen runter.", True), ("Such im Internet nach einem Klempner in der Nähe.", True), ("Was ist die Hauptstadt von Kanada?", True),
    ("Lauter.", True), ("Übersetz mir die Seite ins Deutsche.", True), ("Search the web for a plumber.", True), ("Wo habe ich das mit der Wärmepumpe gelesen?", True),
    ("Mach den Tab zu.", False), ("Schreib Peter eine Nachricht, dass ich später komme.", False), ("Lösch diese Mail.", False), ("Notiz: Milch kaufen.", False), ("Sperr den Bildschirm.", False),
    ("Antworte ihm, dass das so geht.", False), ("Mach die Überschrift größer.", False), ("Such die Mail von Anna und lösch sie.", False), ("Reply to Susan that Tuesday is fine.", False),
    ("Schick meiner Mutter eine Nachricht, wir kommen erst um drei.", False), ("Mach einen Screenshot und leg ihn auf den Desktop.", False), ("Alle Fenster zumachen außer Word.", False),
    ("Sag dem Handwerker per Mail, der Termin passt nicht.", False), ("Sag mir das Wetter für morgen.", True), ("Tell the landlord I am late.", False), ("Kannst du Anna schreiben, dass du später kommst?", False), ("Verkauf die Aktien.", None), ("Starte den PC einmal neu.", False), ("Such die Mail und leg sie in den Ordner Steuer.", False), ("Such das Rezept und zeig es mir.", True),
    ("Das ist zu laut, mach die Musik leiser.", False), ("Den Film mal auf Vollbild.", False), ("Fahr den PC runter.", False), ("Rename this file to invoice.", False), ("Frobnicate the page.", None)])
def test_what_would_happen(words, mild):
    w = sense.wish(words)
    assert (w and w.mild) is mild


# ================================================================ the three outcomes
def test_a_plain_order_after_a_quiet_time_needs_no_model():
    g, m = weigh("Öffne mal den Rechner.")
    assert (g.level, g.heard.kind, m.asked) == ("sure", "command", [])


def test_an_order_about_your_things_is_for_a_person():
    """"im Auto" was taken for the shop Otto, and a search there runs at once and without the model."""
    for words in ("Such mal deine Jacke im Auto.", "Such mal deine Jacke, die liegt bestimmt im Auto."):
        assert sense.wish(words) is None
    assert sense.wish("Such mal meine Jacke bei Otto.").command is not None


def test_in_a_talk_nothing_is_done_only_shown():
    for words in ("Öffne mal den Rechner.", "Such im Internet nach einem Klempner."):
        assert weigh(words, TALK)[0].level == "maybe"
    assert weigh("Öffne mal den Rechner.", TALK, "person")[0].level == "no"


def test_what_changes_something_waits_for_a_yes_unless_brepper_was_just_spoken_to():
    for words in ("Mach den Tab zu.", "Lösch diese Mail.", "Notiz: Milch kaufen."):
        assert weigh(words)[0].level == "maybe", words
        assert weigh(words, Signs(quiet=60.0, led=5.0))[0].level == "sure", words


def test_the_word_of_the_model():
    words = "Zeig mir mal ein paar günstige Klempner."
    assert [weigh(words, said=x)[0].level for x in ("computer", "either")] == ["sure", "maybe"]
    assert weigh("Zeig mir mal was Günstigeres.", said="person")[0].level == "no"
    assert weigh("Zeig mir mal was Günstigeres.", said="")[0].level == "no"           # no usable answer


def test_only_the_sentence_is_told_to_the_model():
    _, m = weigh("Zeig mir mal was Günstigeres.", Signs(quiet=60.0, plays="spotify"))
    assert m.asked[0][1]["content"] == "Sentence: Zeig mir mal was Günstigeres."


def test_without_a_model_only_the_name_counts():
    s = Sense(Model(there=False))
    assert not s.able and s.weigh("Öffne mal den Rechner.", QUIET).level == "no" and Sense().weigh("Öffne den Rechner.", QUIET).level == "no"


def test_while_another_program_uses_the_microphone_only_the_name_counts():
    g, m = weigh("Öffne mal den Rechner.", Signs(quiet=60.0, call="zoom"))
    assert g.level == "no" and m.asked == []


def test_louder_needs_something_that_is_heard():
    assert weigh("Mach leiser.", Signs(quiet=2.0, plays="spotify"))[0].level == "sure"          # also in a talk: nobody is hurt by it
    assert weigh("Mach leiser.", TALK)[0].level == "no" and weigh("Mach leiser.")[0].level == "maybe"


@pytest.mark.parametrize("signs", [Signs(quiet=60.0, clear=0.6), Signs(quiet=60.0, far=15.0), Signs(quiet=60.0, idle=3600.0)])
def test_what_speaks_against_it_makes_a_question_of_it(signs):
    assert weigh("Zeig mir mal ein paar günstige Klempner.", signs)[0].level == "maybe"


def test_a_question_of_knowledge_is_answered_only_when_somebody_sits_there():
    words = "Was ist die Hauptstadt von Kanada?"
    assert weigh(words, Signs(quiet=60.0, idle=5.0))[0].level == "sure" and weigh(words, Signs(quiet=60.0, idle=300.0))[0].level == "maybe"


def test_a_click_is_believed_when_the_window_shows_such_a_thing():
    assert weigh("Klick auf Versandkosten.", TALK, "person", shown=lambda w: True)[0].level == "maybe"
    assert weigh("Klick auf Versandkosten.", TALK, "person", shown=lambda w: None)[0].level == "no"


def test_what_one_says_to_people_too_is_only_shown():
    for words in ("Ich will noch eine Folge gucken.", "Was ist denn das für ein Lied?", "Das ist zu dunkel, zeig die Seite größer."):
        assert weigh(words)[0].level == "maybe", words


def test_too_little_said_is_never_done_and_in_a_talk_not_even_shown():
    for words in ("Zeig mal.", "Wann?", "Go ahead.", "Weiter runter."):
        assert weigh(words)[0].level != "sure" and weigh(words, TALK)[0].level == "no", words


def test_stricter_after_that_was_not_for_you():
    now = [1000.0]
    s = Sense(Model(), clock=lambda: now[0])
    s.scold()
    assert s.weigh("Öffne mal den Rechner.", QUIET).level == "maybe"
    now[0] += 601
    assert s.weigh("Öffne mal den Rechner.", QUIET).level == "sure"
    s.scold()                                               # the second time within the hour
    now[0] += 3000
    assert s.weigh("Öffne mal den Rechner.", QUIET).level == "maybe"


def test_how_loud_the_person_usually_is():
    s = Sense(Model())
    assert s.far(-60.0) == 0.0
    for loud in (-20.0, -22.0, -21.0):
        s.known(loud)
    assert s.far(-35.0) == 14.0 and s.far(-10.0) == 0.0


# ================================================================ the session
class Room:
    def __init__(self, said="computer", itself=True, **sounds):
        self.now, self.texts, self.entries, self.states, self.recognised = 100.0, [], [], [], []
        self.desk, self.model = Desk(), Model(said)
        self.sounds = Sounds(**sounds)
        self.sense = Sense(self.model, NS(now=lambda: self.sounds), clock=lambda: self.now)
        self.s = LiveSession({}, self.desk, self.states.append, self.entries.append, NoMic(), Hears(), self.recognise, None, clock=lambda: self.now, threads=False,
                             sense=self.sense)
        assert self.s.start(True, itself=itself) and self.s.itself == itself

    def recognise(self, sound):
        self.recognised.append(len(sound) / RATE)
        return " ".join(self.texts[int(v) - 1000] for v in np.unique(np.abs(sound[np.abs(sound) > 50])))

    def play(self, value, seconds):
        for _ in range(round(seconds / S)):
            self.now += S
            self.s.feed(np.full(BLOCK, value, np.int16))

    def say(self, text, seconds=1.5, quiet=1.0):
        self.texts.append(text)
        self.play(1000 + len(self.texts) - 1, seconds)
        self.play(1, quiet)
        return self

    @property
    def did(self):
        return [(k, w) for k, w, _ in self.desk.did]

    @property
    def offers(self):
        return [e.deed.text for e in self.entries if e.deed is not None and e.deed.offer]


def test_an_order_without_the_name_is_done_and_talk_leaves_no_trace(caplog):
    r = Room()
    with caplog.at_level(logging.DEBUG):
        r.say("Öffne den Rechner.")
        assert r.did == [("command", "Öffne den Rechner.")] and r.entries[-1].heard.guessed
        shown = len(r.entries)
        r.say("Das hat die Nachbarin gestern auch gesagt.")
    assert len(r.did) == 1 and len(r.entries) == shown and r.model.asked == [] and not r.s._recent
    assert "Nachbarin" not in caplog.text and "Rechner" not in caplog.text


def test_it_stays_with_the_name_unless_it_was_chosen():
    r = Room(itself=False)
    r.say("Öffne den Rechner.")
    assert r.did == [] and r.entries == [] and r.model.asked == []


def test_maybe_is_a_question_and_a_yes_does_it():
    r = Room()
    r.say("Mach den Tab zu.", quiet=2.0)
    assert r.offers == ["Mach den Tab zu?"] and r.did == []
    r.say("Ja.", 0.5)
    assert r.did == [("command", "Mach den Tab zu.")]


def test_a_yes_to_somebody_else_does_nothing():
    r = Room()
    r.say("Mach den Tab zu.", quiet=0.7).say("Ja.", 0.5)       # nobody has read the question so soon
    assert len(r.offers) == 1
    r.say("Lösch die Mail.", quiet=2.0).say("Ja.", 0.5)         # in a talk it is the other one who says yes
    assert r.did == [] and len(r.offers) == 2
    r.now += 60
    r.say("Lösch die Mail.", quiet=2.0).say("Und was kochen wir heute Abend?", quiet=2.0).say("Ja, gerne.", 0.6)
    assert r.did == [] and len(r.offers) == 3
    r.now += 60
    r.say("Lösch die Mail.")
    r.now += 9
    r.say("Ja.", 0.5)
    assert r.did == []


def test_a_yes_with_the_name_counts_in_a_talk_too():
    r = Room()
    r.say("Und dann ist er einfach gegangen.").say("Mach den Tab zu.").say("Brepper, ja.")
    assert [w for _, w in r.did] == ["Mach den Tab zu."]


def test_the_button_counts_also_when_somebody_talks_in_between():
    r = Room()
    r.say("Mach den Tab zu.").say("Und was kochen wir heute Abend?")
    r.s.reply(True)
    assert [k for k, _ in r.did] == ["command"]
    r.now += 60
    r.say("Lösch die Mail.")
    r.s.reply(False)
    assert len(r.did) == 1 and len(r.offers) == 2 and r.desk.answers == []


def test_what_would_go_to_the_cloud_waits_for_a_yes():
    r = Room()
    r.desk.outside = lambda heard: heard.kind == "do"
    r.say("Zeig mir mal ein paar günstige Klempner.", quiet=2.0)
    assert r.did == [] and len(r.offers) == 1
    r.say("Ja.", 0.5)
    assert len(r.did) == 1 and not r.entries[-1].heard.guessed


def test_a_guess_does_not_open_the_way_for_the_next_one():
    r = Room()
    r.say("Geh mal in den Explorer.").say("Lösch da alles raus.").say("Dann starte den PC neu.")
    assert len(r.did) <= 1 and all(k != "do" or "Explorer" in w for k, w in r.did)


def test_a_question_after_a_guess_takes_no_yes_from_a_talk():
    for between, counts in ((None, True), ("Das hat die Nachbarin gestern auch gesagt.", False)):
        r = Room()
        r.desk.result = Deed(True, "Which one?", asks=True)
        r.say("Öffne den Rechner.")
        r.desk.asks = True
        if between:
            r.say(between)
        r.say("Ja.", 0.5)
        assert r.desk.answers == ([True] if counts else []), between


def test_not_for_you_takes_it_back_and_makes_it_stricter():
    r = Room()
    r.say("Öffne den Rechner.").say("Nein, das war nicht für dich.")
    assert r.desk.undone == ["command"] and r.entries[-1].undone and r.sense.strict
    r.now += 60
    r.say("Öffne den Editor.")
    assert len(r.did) == 1 and r.offers == ["Öffne den Editor?"]


def test_in_a_talk_it_asks_and_after_a_while_it_obeys_again():
    r = Room()
    r.say("Und dann ist er einfach gegangen.").say("Öffne den Rechner.")
    assert r.did == [] and r.offers == ["Öffne den Rechner?"]
    r.now += 60
    r.say("Öffne den Rechner.")
    assert len(r.did) == 1


def test_a_voice_from_the_next_room_is_not_a_talk():
    r = Room()
    r.sense._loud = [0.0, 0.0, 0.0]                         # the person at the computer is much louder than what is played here
    r.say("Und dann ist er einfach gegangen.")
    assert r.s._talk_at < 0
    r.sense._loud = []
    r.say("Und dann ist er einfach gegangen.")
    assert r.s._talk_at > 0


def test_a_long_talk_is_only_looked_through_for_the_name_and_counts_as_talk():
    r = Room()
    r.say("Das hat die Nachbarin gestern auch gesagt.")
    r.say("Als ich damals in der Stadt war, da haben wir immer", 8.0)
    assert r.model.asked == [] and max(r.recognised) < 4.3
    r.say("Als ich in der Stadt war, da haben wir immer", 5.0, 0).say("Öffne den Rechner.", 1.5)
    assert r.did == [] and r.offers == []                   # an order in the middle of a talk without a pause: its beginning is gone
    r.now += 60                                             # after a quiet time it is heard to its end: the order may come last
    r.say("Ich kann das nicht lesen, zeig die Seite größer.", 5.0)
    assert r.recognised[-1] > 4.0 and len(r.offers) == 1
    r.say("Und dann ist er einfach gegangen.")
    r.s._offer = None
    r.entries.clear()
    r.say("Öffne den Rechner.")
    assert r.did == [] and len(r.offers) == 1


def test_the_name_still_works_and_opens_the_way_for_the_next_sentence():
    r = Room(said="either", call="zoom")
    r.say("Brepper, öffne den Rechner.").say("Mach den Tab zu.")
    assert len(r.did) == 1 and r.s.call == "zoom"           # a call: only the name
    r.sounds = Sounds()
    r.say("Brepper, öffne den Rechner.").say("Such im Internet nach einem Klempner.")
    assert len(r.did) == 3


def test_the_microphone_can_be_closed_with_a_word():
    r = Room()
    r.say("Mikrofon aus.")
    assert r.s.paused and r.s.on
    r = Room()
    r.say("Brepper, das war's.")                            # there is no session to end
    assert r.s.on and not r.s.paused


def test_half_an_order_waits_for_the_rest():
    r = Room()
    r.say("Öffne bitte mal den", 1.0, 2.0).say("Rechner.", 0.6)
    assert [w for _, w in r.did] == ["Öffne bitte mal den Rechner."]


def test_its_own_voice_is_not_an_order():
    r = Room()
    r.desk.talks = True
    r.say("Öffne den Rechner.")                             # the loudspeaker says it
    r.desk.talks = False
    r.desk.echo = lambda words: "Editor" in words
    r.say("Öffne den Editor.")                              # or the microphone hears it a moment later
    assert r.did == [] and r.entries == []


# ================================================================ what Windows knows
def test_a_program_that_listens_or_plays(monkeypatch):
    monkeypatch.setattr(live_around.core, "IS_WINDOWS", True)
    monkeypatch.setattr(live_around, "_name", lambda pid: {1: "", 2: "zoom", 3: "spotify"}[pid])
    there = {live_around.CAPTURE: [(1, 0.5)], live_around.RENDER: [(1, 0.5), (3, 0.0)]}
    monkeypatch.setattr(live_around, "streams", lambda flow: there[flow])
    monkeypatch.setattr(live_around.pc_windows, "idle_seconds", lambda: 7.0)
    a = live_around.Around()
    assert a.now() == Sounds("", "", 7.0)                   # Brepper itself, and a program that is silent
    there.update({live_around.CAPTURE: [(1, 0.5), (2, 0.0)], live_around.RENDER: [(3, 0.2)]})
    assert a.now() == Sounds("", "", 7.0)                   # asked twice in a moment
    a._at = 0.0
    assert a.now() == Sounds("zoom", "spotify", 7.0)


def test_sounds_that_cannot_be_told_are_not_asked_for_all_day(monkeypatch):
    monkeypatch.setattr(live_around.core, "IS_WINDOWS", True)
    asked = []

    def fails(flow):
        asked.append(flow)
        raise OSError("no sound card")
    monkeypatch.setattr(live_around, "streams", fails)
    a = live_around.Around()
    for _ in range(10):
        a._at = 0.0
        assert a.now().call == "?"                          # there may be a call: only the name counts
    assert len(asked) == live_around.OFTEN_WRONG


def test_an_answer_without_a_form_does_not_put_the_model_off():
    class Odd:
        url = "http://127.0.0.1:1/v1"

        def json(self, *a, **k):
            raise ValueError("no usable JSON")
    j = live_judge.Judge({}, Odd())
    assert j.ask([], sense.FORM) == {} and j.there() and j.ready() is not None
