"""live_session.py without a microphone, a model or threads: blocks whose
loudness says which sentence they are, a voice detector that hears every
block that is not silent, and a clock that goes with the sound."""
import logging
import threading
import time

import numpy as np
import pytest

import core
import live_session as ls
import pc_utterances
from live_session import BLOCK, RATE, Deed, Host, LiveSession, Where

S = BLOCK / RATE                    # seconds in a block


@pytest.fixture(autouse=True)
def computer(monkeypatch):
    pc_utterances.invent(monkeypatch)


class Hears:
    """The voice detector: on after 0.1 s of sound, off after 0.1 s of silence, as Silero is set."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.run = 0
        self.on = False

    def __call__(self, block):
        loud = bool(np.abs(block).max() > 50)
        self.run = 0 if loud == self.on else self.run + 1
        if self.run >= 3:
            self.on, self.run = loud, 0
        return self.on


class Desk(Host):
    """Notes down what it is told to do."""

    def __init__(self):
        self.did, self.answers, self.stops, self.hushed = [], [], 0, 0
        self.recording = self.talks = self.asks = self.busy_with = self.is_locked = False
        self.place = Where(field=True, app="Outlook", window=7)
        self.undone, self.result = [], None

    def busy(self):
        return self.recording

    def locked(self):
        return self.is_locked

    def front(self):
        return self.place.window

    def where(self, front=None):
        return self.place

    def question(self):
        return self.asks

    def answer(self, yes, text):
        self.answers.append(yes)
        self.asks = False
        return Deed(True, "ok")

    def do(self, heard, where):
        self.did.append((heard.kind, heard.words, where.window))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result or Deed(True, "done", undo=lambda: self.undone.append(heard.kind) or True)

    def interrupt(self):
        self.stops += 1
        self.talks = self.busy_with = False

    def hush(self):
        self.hushed += 1
        self.talks = False

    def speaking(self):
        return self.talks

    def working(self):
        return self.busy_with


class NoMic:
    def __init__(self):
        self.opened = self.closed = 0

    def open(self):
        self.opened += 1

    def close(self):
        self.closed += 1

    def read(self, timeout=0.5):
        time.sleep(0.01)
        return None


class Room:
    """A session and somebody who talks to it."""

    def __init__(self, always=False, judge=None, **cfg):
        self.now, self.texts, self.decoded = 100.0, [], []
        self.desk, self.states, self.entries, self.mic = Desk(), [], [], NoMic()
        self.s = LiveSession(cfg, self.desk, self.states.append, self.entries.append, self.mic, Hears(), self.recognise, judge,
                             clock=lambda: self.now, threads=False)
        assert self.s.start(always)

    def recognise(self, sound):
        loud = np.unique(np.abs(sound[np.abs(sound) > 50]))
        self.decoded.append(len(sound) / RATE)
        return " ".join(self.texts[int(v) - 1000] for v in loud)

    def play(self, value, seconds):
        for _ in range(round(seconds / S)):
            self.now += S
            self.s.feed(np.full(BLOCK, value, np.int16))

    def quiet(self, seconds=1.0):
        self.play(1, seconds)

    def say(self, text, seconds=1.5, quiet=1.0):
        self.texts.append(text)
        self.play(1000 + len(self.texts) - 1, seconds)
        self.quiet(quiet)
        return self

    @property
    def did(self):
        return [(k, w) for k, w, _ in self.desk.did]


# ================================================================ hearing
def test_a_sentence_is_taken_after_the_pause_and_done():
    r = Room()
    r.quiet(2)
    r.say("Mach lauter.", quiet=0.5)
    assert r.did == []
    r.quiet(0.3)
    assert r.did == [("command", "Mach lauter.")]
    assert "hearing" in r.states and r.s.state == "listening"


def test_an_open_word_waits_longer():
    r = Room()
    r.say("Öffne bitte mal den", quiet=1.2)
    assert r.did == []
    r.texts.append("Rechner.")
    r.play(1001, 1.0)
    r.quiet(1.0)
    assert r.did == [("command", "Öffne bitte mal den Rechner.")]


def test_half_a_sentence_is_not_done_and_waits_for_the_other_half():
    r = Room()
    r.say("Brepper, öffne bitte mal den.", quiet=3)
    assert r.did == [] and not r.entries[-1].heard.sure
    r.say("Rechner.")
    assert r.did == [("command", "öffne bitte mal den Rechner.")]
    r.say("Brepper, öffne bitte mal den.", quiet=ls.JOIN_S + 3)
    r.say("Mach lauter.")
    assert len(r.did) == 2 and r.did[-1] == ("command", "Mach lauter.")


def test_a_short_pause_does_not_cut():
    r = Room()
    r.texts += ["Notiz:", "Milch kaufen."]
    r.play(1000, 0.8)
    r.quiet(0.45)
    r.play(1001, 0.8)
    r.quiet(1)
    assert r.did == [("note", "Milch kaufen.")]


def test_the_sound_from_before_the_voice_is_kept():
    r = Room()
    r.quiet(3)
    r.say("Mach lauter.", seconds=1.0)
    assert 1.0 + 0.8 < r.decoded[0] < 1.0 + 1.0 + 0.5        # a second before, the pause behind


def test_a_cough_is_nothing():
    r = Room()
    r.say("Mach lauter.", seconds=0.16)
    r.quiet(2)
    assert r.did == [] and r.decoded == []


def test_the_end_of_the_sentence_before_is_not_heard_twice():
    r = Room()
    r.say("Mach lauter.", quiet=0.8).say("Mach leiser.", quiet=1)
    assert [w for _k, w in r.did] == ["Mach lauter.", "Mach leiser."]
    assert 1.5 + 0.6 < r.decoded[1] < 1.5 + 0.8 + 0.5        # the quiet between them, and nothing from before that


def test_nothing_is_kept_but_the_last_second():
    r = Room()
    r.quiet(60)
    assert len(r.s.ear.before) * S < 1.1 and r.s.ear.piece is None
    r.say("Mach lauter.", quiet=2)
    assert r.s.ear.piece is None and len(r.s.ear.before) * S < 1.1


def test_somebody_who_never_pauses_is_cut():
    r = Room()
    r.texts.append("Schreib: Ein langer Satz ohne Ende")
    r.play(1000, 40)
    assert r.decoded and max(r.decoded) <= ls.LONGEST_S
    assert len(r.s.ear.piece.blocks) * S < 20
    r.quiet(1.5)
    assert len(r.did) == 2


def test_whoever_says_the_name_again_begins_anew():
    r = Room()
    r.say("Brepper, öffne bitte mal den", quiet=2)
    r.say("Brepper, please open the", quiet=2)
    assert r.did == []
    r.say("Brepper, mach lauter.")
    assert r.did == [("command", "mach lauter.")]


# ================================================================ single words
class Model:
    """Hears words only among words, like the real one."""

    def __init__(self, single=""):
        self.single, self.lengths = single, []

    def __call__(self, sound):
        self.lengths.append(len(sound))
        head = "Also gut, ich sage es dir jetzt."
        before = len(ls.ShortWords(None)._sound())
        return head if len(sound) == before else head + " nein." if len(sound) > before + 1000 else self.single


@pytest.mark.parametrize("lang", ["de", "en"])
def test_the_sentences_before_short_words_are_there(lang):
    sound = ls.ShortWords(None, lang)._sound()
    assert sound.dtype == np.int16 and 1.0 < len(sound) / RATE < 2.0 and np.abs(sound).max() > 3000


def test_a_single_word_is_heard_behind_a_sentence():
    m = Model()
    hear = ls.ShortWords(m)
    assert hear(np.ones(RATE, np.int16)) == "Nein."
    assert len(m.lengths) == 2                      # the sentence itself once, then both


def test_a_sentence_that_is_heard_differently_is_not_taken_for_their_words():
    said = iter(["Also gut, ich sage es dir jetzt.", "Also gut, ich sag es dir. Nein.", "Nein!"])
    assert ls.ShortWords(lambda sound: next(said))(np.ones(RATE, np.int16)) == "Nein!"


def test_a_longer_sentence_goes_alone_and_behind_only_when_nothing_came():
    said = iter(["Öffne den Editor."])
    assert ls.ShortWords(lambda sound: next(said))(np.ones(3 * RATE, np.int16)) == "Öffne den Editor."
    said = iter(["", "Also gut, ich sage es dir jetzt.", "Also gut, ich sage es dir jetzt. Öffne den Editor."])
    assert ls.ShortWords(lambda sound: next(said))(np.ones(3 * RATE, np.int16)) == "Öffne den Editor."
    assert ls.ShortWords(lambda sound: "")(np.ones(9 * RATE, np.int16)) == ""


# ================================================================ always ready
def test_without_the_name_nothing_is_kept_shown_or_logged(caplog):
    r = Room(always=True)
    with caplog.at_level(logging.DEBUG, logger=core.log.name):
        r.say("Hast du die Rechnung vom Klempner bezahlt?")
        r.say("Mach mal das Fenster zu.")
        r.say("Notiz: Milch kaufen.")
    assert r.did == [] and r.entries == [] and r.s.last is None and not r.s._recent
    assert "Klempner" not in caplog.text and "hearing" not in r.states


def test_after_a_command_the_room_goes_on_talking():
    """Always ready, every sentence needs the name; in a session the next one does not."""
    for always in (True, False):
        r = Room(always=always, judge=Says("write"))
        r.say("Brepper, mach lauter.")
        r.say("Den Termin am Donnerstag kann ich gerne wahrnehmen.")
        assert [k for k, _ in r.did] == ["command"] + ([] if always else ["write"])


def test_always_ready_an_answer_needs_no_name_and_nothing_else_counts():
    r = Room(always=True, judge=Says("write"))
    r.desk.asks = True
    r.s.asked()
    r.say("Der Klempner kommt am Dienstag um acht.")
    assert r.desk.answers == [] and r.did == [] and r.entries == []
    r.say("Ja, bitte.")
    assert r.desk.answers == [True]
    r.desk.asks = True
    r.quiet(ls.YES_S + 1)
    r.say("Ja, genau.")
    assert r.desk.answers == [True]


def test_always_ready_dictation_goes_on_until_the_word():
    r = Room(always=True)
    r.say("Brepper, Diktat ein.")
    r.say("Der Klempner kommt am Dienstag um acht.")
    r.quiet(20)
    r.say("Danach streichen wir den Flur.")
    r.say("Brepper, Diktat aus.")
    r.say("Hast du schon gegessen?")
    assert [(k, w) for k, w in r.did] == [("write", "Der Klempner kommt am Dienstag um acht."), ("write", "Danach streichen wir den Flur.")]


def test_the_name_alone_and_then_the_wish():
    r = Room(always=True)
    r.say("Brepper?")
    assert r.entries[-1].heard.kind == "name" and r.did == []
    r.say("Öffne den Rechner.")
    assert r.did == [("command", "Öffne den Rechner.")]


def test_a_long_talk_is_looked_through_for_the_name_and_let_go():
    r = Room(always=True)
    r.say("Und dann hat er gesagt, dass er das alles nicht so gemeint hat.", seconds=20)
    assert max(r.decoded) <= ls.PEEK_S + ls.OVERLAP_S + 0.1 and sum(r.decoded) < 20 * 1.5
    assert r.entries == [] and r.did == []
    r.say("Brepper, notier bitte: Rückruf bei Herrn Lindner.", seconds=6)
    assert r.did == [("note", "Rückruf bei Herrn Lindner.")]


def test_the_name_is_found_after_a_long_talk_without_a_pause():
    r = Room(always=True)
    r.say("Das kann ich dir jetzt auch nicht sagen.", seconds=11, quiet=0)
    r.say("Brepper, öffne den Rechner.", seconds=4)
    assert r.did == [("command", "öffne den Rechner.")]
    r.say("Und dann hat er gesagt, dass er das alles nicht so gemeint hat.", seconds=25, quiet=0).say("Brepper, öffne den Rechner.", seconds=4)
    assert len(r.did) == 2 and max(r.decoded) < ls.KEEP_S + 7.5     # not all of it: what was looked through is gone after a while


def test_the_recognition_is_told_the_name(monkeypatch):
    import local_stt
    told = []

    class Rec:
        sure = 0.9

        def transcribe(self, sound, hints=()):
            told.append(tuple(hints))
            return "Brepper, öffne den Rechner."
    monkeypatch.setattr(local_stt, "model_installed", lambda *a: True)
    monkeypatch.setattr(local_stt, "get_recognizer", lambda threads: Rec())
    monkeypatch.setattr(local_stt, "_hinted", False)
    monkeypatch.setattr(local_stt, "_current", local_stt._current)
    words = ls.recogniser({"provider": next(k for k, p in core.PROVIDERS.items() if p.get("is_local"))})(np.full(RATE * 4, 900, np.int16))
    assert words == "Brepper, öffne den Rechner." and words.sure == 0.9
    assert local_stt._hinted and set(told) == {(ls.NAME,)} and ls.NAME[0] == "Brepper"


def test_a_dog_called_pepper_is_not_brepper():
    """Told to expect "Brepper", the recognition makes one out of it from across the room; asked without that, it does not."""
    for plain, done in (("Pepper, mach mal lauter.", 0), ("Bretter, mach mal lauter.", 1)):
        r = Room(always=True)
        hear = r.s._recognise
        r.s._recognise = lambda sound: hear(sound)
        r.s._recognise.plain = lambda sound: plain
        r.say("Brepper, mach mal lauter.")
        assert len(r.did) == done and len(r.entries) >= 1 and (done or r.entries[-1].deed.offer)


def test_the_name_after_an_order_asks_and_then_listens():
    r = Room(always=True)
    r.say("Öffne den Rechner. Brepper.", quiet=2).say("Ja.")
    assert r.did == [("command", "Öffne den Rechner.")]
    r = Room(always=True)                                           # the television, and somebody who calls Brepper
    r.say("Öffne den Rechner. Brepper.", quiet=2).say("Mach mal lauter.")
    assert r.did == [("command", "Mach mal lauter.")]


@pytest.mark.parametrize("always", [True, False])
@pytest.mark.parametrize("pause", [0.9, 3.0])
def test_what_to_write_may_come_after_a_breath(always, pause):
    r = Room(always=always)
    r.say("Brepper, schreib.", quiet=pause).say("Vielen Dank für Ihre schnelle Antwort.", quiet=3)
    assert r.did == [("write", "Vielen Dank für Ihre schnelle Antwort.")]


def test_a_long_order_with_the_name_at_its_end_is_heard_as_a_whole():
    r = Room(always=True)
    r.recognise = r.s._recognise = lambda sound: "Such mir bitte die Bilder vom letzten Sommer heraus, Brepper." if len(sound) / RATE > 5 else "vom letzten Sommer heraus, Brepper."
    r.say("...", seconds=7)
    assert r.did == [("do", "Such mir bitte die Bilder vom letzten Sommer heraus")]


class Loud(Room):
    """Here the loudness says two things: which sentence (the last two digits), and how near somebody is."""

    def recognise(self, sound):
        self.decoded.append(len(sound) / RATE)
        values = [int(v) for v in np.abs(sound[::BLOCK]) if v > 50]
        return " ".join(self.texts[v % 100] for v in dict.fromkeys(values) if values.count(v) > 3)      # a tenth of a second is no word

    def say(self, text, seconds=1.5, quiet=0.0, loud=1000):
        self.texts += [] if text in self.texts else [text]
        self.play(loud + self.texts.index(text), seconds)
        self.quiet(quiet)
        return self


TV = "Der Minister sprach von einem soliden Plan."


@pytest.mark.parametrize("tv, person", [(200, 1500), (500, 3000)])
def test_a_television_that_never_stops_does_not_hide_the_order(tv, person):
    r = Loud(always=True)
    r.say(TV, 8, loud=tv).say("Brepper, öffne den Rechner.", 2, loud=person).say(TV, 3, loud=tv)
    assert r.did == [("command", "öffne den Rechner.")]             # done while the television goes on
    r.say(TV, 60, loud=tv)
    assert len(r.did) == 1 and r.s.on
    p = r.s.ear.piece                                               # ... for hours, and it is not collected
    assert len(p.blocks) * S < ls.KEEP_S + 2 * ls.PEEK_S and len(p.levels) <= 1000


def test_the_television_goes_on_after_a_quiet_moment():
    r = Loud(always=True)
    r.say(TV, 5, quiet=1.0, loud=300).say("Brepper, öffne den Rechner.", 2, loud=3000).say(TV, 2, loud=300)
    assert r.did == [("command", "öffne den Rechner.")]


def test_who_begins_softly_over_the_television_is_heard_from_the_first_word():
    r = Loud(always=True)
    r.say(TV, 4, loud=300).say("Kannst du, Brepper,", 0.4, loud=600).say("mal den Rechner öffnen?", 2, loud=3000).say(TV, 2, loud=300)
    assert r.did == [("command", "Kannst du mal den Rechner öffnen?")]


def test_somebody_who_gets_quieter_is_not_cut_off():
    """Only when there was a voice in the background."""
    r = Loud(always=True)
    r.quiet(2)
    r.say("Brepper, öffne den Rechner.", 1.5, loud=5000).say("Nein, den Editor.", 1.5, quiet=1, loud=800)
    assert r.decoded[-1] > 3.5                                      # one piece, heard as a whole


def test_a_sentence_about_it_is_not_for_it():
    for said, done, shown in (("about", 0, 0), ("to", 0, 1), ("", 0, 0)):
        r = Room(always=True, judge=Says(called=said))
        r.say("Brepper öffnet dann den Rechner.")
        assert len(r.did) == done and len(r.entries) == shown and r.s.judge.asked == ["Brepper öffnet dann den Rechner."]
        assert all(e.deed.offer for e in r.entries)                 # a small question, and no deed whatever the model says


def test_what_the_rules_leave_open_the_model_decides():
    for said, done, shown in (("to", 1, 0), ("about", 0, 0), ("", 0, 1)):
        r = Room(always=True, judge=Says(called=said))
        r.say("Brepper, die Schrift ist mir zu klein.")
        assert len(r.did) == done and sum(e.deed is not None and e.deed.offer for e in r.entries) == shown
    r = Room(always=True)                                           # without a model: asked back
    r.say("Brepper, die Schrift ist mir zu klein.", quiet=3).say("Ja.")
    assert r.did == [("do", "die Schrift ist mir zu klein.")]


def test_the_name_heard_for_certain_in_the_first_half_counts():
    """The whole sentence is heard anew, and then the name may come out as "Bretter"."""
    r = Room(always=True)
    r.s._recognise = lambda sound: "Brepper!" if len(sound) / RATE < 2.6 else "Bretter, öffne den Rechner."
    r.say("...", 0.8, quiet=0.4).say("...", 1.5)
    assert r.did == [("command", "öffne den Rechner.")]


@pytest.mark.parametrize("whole", ["Öffne den Rechner.", "Jeppe, öffne den Rechner.", "Weber, öffne den Rechner."])
def test_a_name_only_the_first_look_heard_is_asked_back(whole):
    """With a television on, "Jeppe" by itself was heard as "Brepper" and the whole sentence right: nothing is done on that."""
    r = Room(always=True)
    r.s._recognise = lambda sound: "Brepper." if len(sound) / RATE < 1.7 else whole
    r.say("...", 0.8, quiet=0.4).say("...", 3.5)
    assert r.did == [] and all(e.deed.offer for e in r.entries)
    assert len(r.entries) == (whole == "Öffne den Rechner.")        # the lost name gets the small question


def test_what_only_sounds_like_the_name_is_asked_back():
    r = Room(always=True)
    r.say("Pepper, mach mal lauter.", quiet=2).say("Ja.")           # it was the dog, and somebody answers somebody
    assert r.did == [] and r.entries[-1].deed.offer
    r.say("Pepper, mach mal lauter.", quiet=2).say("Brepper, ja.")
    assert r.did == [("command", "mach mal lauter.")]
    r = Room(always=True)
    r.say("Pepper, mach mal lauter.")
    r.say("Der Pepper hat schon wieder Hunger.").say("Pepper, der Ball liegt da.")
    assert r.did == [] and len(r.entries) == 1


def test_its_own_voice_does_not_call_it():
    r = Room(always=True)
    r.desk.echo = lambda words: "Rechner" in words
    r.say("Brepper, öffne den Rechner.")
    assert r.did == [] and r.entries == []


# ================================================================ sorting it out
class Says:
    """A judge that knows one answer."""

    def __init__(self, kind="", sure=True, called=""):
        self.kind, self.sure, self.asked, self.said = kind, sure, [], called

    def called(self, words):
        self.asked.append(words)
        return self.said

    def settle(self, heard, moment, before=()):
        from dataclasses import replace
        self.asked.append(heard.text)
        return replace(heard, kind=self.kind, sure=self.sure, why="model")


def test_what_nobody_is_sure_of_is_shown_and_not_done():
    r = Room()
    r.say("Den Vertrag habe ich gestern unterschrieben.")
    assert r.did == [] and not r.entries[-1].heard.sure and r.entries[-1].deed is None


def test_the_model_is_asked_only_for_the_rest():
    judge = Says("write")
    r = Room(judge=judge)
    r.say("Mach lauter.")
    r.say("Den Vertrag habe ich gestern unterschrieben.")
    assert judge.asked == ["Den Vertrag habe ich gestern unterschrieben."]
    assert r.did[-1] == ("write", "Den Vertrag habe ich gestern unterschrieben.")


def test_a_window_the_person_began_to_speak_in():
    r = Room()
    r.texts.append("Schreib: Hallo zusammen.")
    r.play(1000, 1.0)
    r.desk.place = Where(field=True, app="Chrome", window=99)          # another window comes to the front meanwhile
    r.quiet(1)
    assert r.desk.did[0][2] == 7


# ================================================================ corrections
def test_no_that_was_a_note():
    r = Room(judge=Says("write"))
    r.say("Der Klempner kommt am Dienstag um acht.")
    r.say("Nein, das war eine Notiz.")
    assert r.desk.undone == ["write"]
    assert r.did == [("write", "Der Klempner kommt am Dienstag um acht."), ("note", "Der Klempner kommt am Dienstag um acht.")]


def test_that_should_go_in_there():
    r = Room()
    r.say("Notiz: die Rechnung liegt im Anhang.")
    r.say("Nein, das sollte da rein.")
    assert r.desk.undone == ["note"] and r.did[-1] == ("write", "Die Rechnung liegt im Anhang.")


def test_not_for_you_takes_it_back():
    r = Room(judge=Says("write"))
    r.say("Der Klempner kommt am Dienstag um acht.")
    r.say("Das war nicht für dich.")
    assert r.desk.undone == ["write"] and len(r.did) == 1 and r.entries[-1].undone
    r.say("Das war nicht für dich.")
    assert r.desk.undone == ["write"]                       # once is enough


def test_what_was_left_alone_can_still_be_put_in():
    r = Room()
    r.say("Der Klempner kommt am Dienstag um acht.")
    assert r.did == []
    r.say("Schreib das rein.")
    assert r.did == [("write", "Der Klempner kommt am Dienstag um acht.")]


def test_a_correction_after_a_while_means_nothing():
    r = Room()
    r.say("Notiz: Milch kaufen.")
    r.quiet(ls.FIX_S + 1)
    r.say("Das war nicht für dich.")
    assert r.desk.undone == []


def test_the_buttons_of_the_sign():
    r = Room()
    r.say("Der Klempner kommt am Dienstag um acht.")
    r.s.change("note")
    assert r.did == [("note", "Der Klempner kommt am Dienstag um acht.")]
    r.s.take_back()
    assert r.desk.undone == ["note"] and r.entries[-1].undone


def test_a_command_again():
    r = Room()
    r.say("Scroll runter.")
    r.say("Noch ein Stück.")
    assert r.did == [("command", "Scroll runter."), ("command", "Scroll runter.")]


# ================================================================ stop, yes, the end
def test_stop_does_not_wait_for_the_pause():
    r = Room()
    r.say("Stopp!", seconds=0.5, quiet=0.5)
    assert r.desk.stops == 1 and r.s.on


def test_stop_empties_the_line():
    r = Room()
    jobs = []
    r.s._put = lambda line, job: jobs.append(job) if line is r.s._deeds else job()
    r.say("Mach lauter.")
    r.say("Notiz: Milch kaufen.")
    r.say("Stopp!")
    for job in jobs:
        job()
    assert r.did == [] and r.desk.stops == 1


def test_stop_without_the_name_only_when_there_is_something_to_stop():
    r = Room(always=True)
    r.say("Stopp!")
    assert r.desk.stops == 0
    r.desk.busy_with = True
    r.say("Stopp!")
    assert r.desk.stops == 1


def test_yes_and_no():
    r = Room()
    r.desk.asks = True
    r.s.asked()
    r.say("Ja, mach das.")
    assert r.desk.answers == [True] and r.did == []
    r.desk.asks = True
    r.quiet(ls.YES_S + 1)
    r.say("Ja.")
    assert r.desk.answers == [True]                         # too long ago: it may be a yes to somebody else
    r.say("Brepper, ja.")
    assert r.desk.answers == [True, True]


def test_no_and_what_to_do_instead():
    """To the window that asks, with all its words; but only when it was meant for Brepper."""
    r = Room(judge=Says("do"))
    r.desk.asks, r.desk.refuses = True, lambda text: text.startswith("Nein")
    r.say("Nein, an Tom statt an Tina.")
    assert r.desk.answers == [False] and r.did == []
    r = Room(judge=Says("other"))
    r.desk.asks, r.desk.refuses = True, lambda text: text.startswith("Nein")
    r.say("Nein, ich komme heute später nach Hause.")
    assert r.desk.answers == [] and r.did == []


def test_that_was_all():
    r = Room()
    r.say("Das war's, danke.")
    assert not r.s.on and r.s.ended == "said" and r.mic.closed == 1 and r.states[-1] == "off"


def test_it_ends_by_itself_after_silence_but_not_always_ready():
    for always in (False, True):
        r = Room(always=always, live_idle_min=5)
        r.say("Brepper, mach lauter.")
        r.quiet(200)
        r.s._look_around(r.now)
        assert r.s.on
        r.quiet(120)
        r.s._look_around(r.now)
        assert r.s.on is always
        assert always or r.s.ended == "idle"


def test_a_locked_computer_does_not_listen():
    r = Room(always=True)
    r.desk.is_locked = True
    r.s._look_around(r.now)
    assert not r.s.on and r.s.ended == "locked"


# ================================================================ the microphone is shared
def test_the_hotkey_goes_first():
    r = Room()
    r.texts.append("Das hier ist ein Diktat mit der Taste.")
    r.play(1000, 0.5)
    r.desk.recording = True
    r.play(1000, 2)
    assert r.s.state == "held"
    r.desk.recording = False
    r.quiet(1)
    assert r.did == [] and r.decoded == [] and r.s.state == "listening"
    r.say("Mach lauter.")
    assert r.did == [("command", "Mach lauter.")]
    assert r.mic.opened == 1 and r.mic.closed == 0          # its own stream is left as it is


@pytest.mark.parametrize("headset", [False, True])
def test_its_own_voice(headset):
    r = Room(live_headset=headset)
    r.desk.talks = True
    r.texts.append("Mach lauter.")
    r.play(1000, 1.0)
    if headset:
        assert r.desk.hushed == 1                           # they speak: it is quiet
        r.quiet(1)
        assert r.did == [("command", "Mach lauter.")]
    else:
        r.desk.talks = False
        r.s.spoke()
        r.quiet(1)
        assert r.decoded == [] and r.did == []              # the loudspeaker was heard, nobody else


def test_pause_closes_the_microphone():
    r = Room()
    r.s.pause()
    assert r.s.state == "paused" and r.mic.closed == 1
    r.say("Mach lauter.")
    assert r.did == []
    assert r.s.resume() and r.mic.opened == 2 and r.s.state == "listening"
    r.say("Mach lauter.")
    assert len(r.did) == 1


def test_a_microphone_that_gives_only_zeros_is_told():
    r = Room()
    r.play(0, ls.SILENT_S + 1)
    assert r.s.silent
    r.quiet(0.2)
    assert not r.s.silent


def test_no_microphone_is_a_sentence():
    class Broken(NoMic):
        def open(self):
            raise OSError("no device")
    s = LiveSession({}, Desk(), source=Broken(), voice=Hears(), recognise=lambda x: "", threads=False)
    assert not s.start() and "no device" in s.error and not s.on


# ================================================================ dictation, tasks, trouble
def test_dictation_by_voice():
    r = Room()
    r.say("Diktat.")
    assert r.s.dictating
    r.say("Mach den Tab zu.")
    assert r.did == [("write", "Mach den Tab zu.")]
    r.say("Stopp.")
    assert not r.s.dictating


def test_dictation_does_not_follow_into_another_window():
    r = Room()
    r.say("Diktat.")
    r.desk.place = Where(field=True, app="WhatsApp", window=8)
    r.say("Das ist nur für mich.")
    assert r.did == [] and not r.s.dictating


def test_a_password_field_gets_nothing():
    r = Room(judge=Says("write", sure=False))
    r.desk.place = Where(field=True, app="Chrome", window=7, secret=True)
    r.say("Der Klempner kommt am Dienstag.")
    assert r.did == []


def test_a_task_that_goes_on():
    r = Room()
    r.desk.result = Deed(True, "", running=True)
    r.say("Klick auf den blauen Knopf.")
    assert r.s.state == "doing"
    r.quiet(3)
    assert r.s.state == "doing"
    r.s.finished()
    assert r.s.state == "listening"


def test_a_deed_that_fails_is_said_and_the_session_goes_on():
    r = Room()
    r.desk.result = RuntimeError("No local model answers.")
    r.say("Klick auf den blauen Knopf.")
    assert r.entries[-1].deed.text == "No local model answers." and not r.entries[-1].deed.ok
    r.desk.result = ValueError("secret words")
    r.say("Klick auf den roten Knopf.")
    assert r.entries[-1].deed.text == "That did not work."
    assert r.s.on


def test_nothing_touches_the_disk(monkeypatch, tmp_path):
    monkeypatch.setattr(core, "keep_failed_audio", lambda a: pytest.fail("a session is never recorded"))
    monkeypatch.setenv("DICTATE_KEEP_TAKES", "1")
    before = sorted(core.DATA_DIR.rglob("*")) if core.DATA_DIR.exists() else []
    r = Room()
    r.say("Mach lauter.")
    r.say("")
    assert (sorted(core.DATA_DIR.rglob("*")) if core.DATA_DIR.exists() else []) == before


def test_the_words_are_never_logged(caplog):
    with caplog.at_level(logging.DEBUG, logger=core.log.name):
        r = Room()
        r.say("Notiz: der Geheimcode ist sieben.")
        r.say("Quatsch mit Soße.")
    assert "Geheimcode" not in caplog.text and "Soße" not in caplog.text and "note" in caplog.text


def test_with_threads_from_the_first_block_to_the_deed():
    """The same with the real threads and a real clock: the sentence arrives, and stop() ends every thread."""
    class Plays(NoMic):
        def __init__(self):
            super().__init__()
            self.blocks = [np.full(BLOCK, v, np.int16) for v, n in ((1, 10), (1000, 40), (1, 60)) for _ in range(n)]

        def read(self, timeout=0.5):
            time.sleep(0.002)
            return self.blocks.pop(0) if self.blocks else None
    desk, done = Desk(), threading.Event()
    s = LiveSession({}, desk, on_entry=lambda e: e.deed and done.set(), source=Plays(), voice=Hears(), recognise=lambda x: "Mach lauter.")
    assert s.start()
    assert done.wait(5) and desk.did[0][0] == "command"
    workers = list(s._workers)
    s.stop()
    for t in workers:
        t.join(2)
        assert not t.is_alive()
