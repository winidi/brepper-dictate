"""live_judge.py with a model that says what the test tells it."""
import pytest

import live_judge
from live_judge import Judge
from live_words import Heard, Moment

OPEN = Heard("Den Vertrag habe ich gestern unterschrieben.", "write", "Den Vertrag habe ich gestern unterschrieben.", sure=False, why="open")


class Model:
    url = "http://127.0.0.1:1/v1"

    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def json(self, messages, schema, **k):
        self.asked.append(messages)
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a


@pytest.mark.parametrize("said, kind, sure", [
    ({"for": "text", "sure": "yes"}, "write", True), ({"for": "people", "sure": "yes"}, "other", True), ({"for": "task", "sure": "no"}, "do", False),
    ({"for": "note", "sure": "yes"}, "note", True), ({"for": "nonsense", "sure": "yes"}, "write", False), ({}, "write", False), (None, "write", False)])
def test_what_the_word_of_the_model_is_worth(said, kind, sure):
    h = Judge({}, Model(said)).settle(OPEN, Moment(field=True))
    assert (h.kind, h.sure) == (kind, sure)


def test_text_needs_a_field():
    assert not Judge({}, Model({"for": "text", "sure": "yes"})).settle(OPEN, Moment(field=False)).sure


def test_a_model_that_does_not_answer_is_left_alone_for_a_while(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(live_judge.time, "monotonic", lambda: now[0])
    m = Model(OSError("no"), {"for": "text", "sure": "yes"})
    j = Judge({}, m)
    assert j.settle(OPEN, Moment(field=True)) == OPEN
    assert j.settle(OPEN, Moment(field=True)) == OPEN and len(m.asked) == 1
    now[0] += 4
    assert j.settle(OPEN, Moment(field=True)).sure


def test_three_words_only_the_model_takes_for_a_task_are_shown_first():
    m = Model(*[{"for": "task", "sure": "yes"}] * 2)
    j = Judge({}, m)
    short, longer = (Heard(t, words=t) for t in ("Nean last mal.", "Such mir einen Flug nach Rom."))
    assert not j.settle(short, Moment()).sure and j.settle(longer, Moment()).sure


def test_a_model_on_the_internet_is_never_asked(monkeypatch):
    import local_model
    far = Model({"for": "text", "sure": "yes"})
    far.url = "https://api.example.com/v1"
    seen = []
    monkeypatch.setattr(local_model, "for_config", lambda cfg, *a, **k: seen.append(cfg) or far)
    j = Judge({"assist_allow_remote": True, "assist_where": "cloud"})
    assert j.settle(OPEN, Moment(field=True)) == OPEN and far.asked == []
    assert seen[0]["assist_allow_remote"] is False and seen[0]["assist_where"] == "here"


def test_only_the_sentence_and_the_place_are_told():
    m = Model({"for": "text", "sure": "yes"})
    Judge({}, m).settle(OPEN, Moment(field=True, app="Outlook"), (("eins", "note"), ("zwei", "write"), ("drei", "other")))
    told = m.asked[0][1]["content"]
    assert "Outlook" in told and "zwei" in told and "drei" in told and "eins" not in told


@pytest.mark.parametrize("said, means", [("Brepper", "to"), ("a person", "about"), ("unclear", ""), (None, "")])
def test_who_is_spoken_to(said, means):
    m = Model({"listener": said} if said else None)
    assert Judge({}, m).called("Brepper öffnet dann den Rechner.") == means
    assert "Brepper öffnet dann den Rechner." in m.asked[0][-1]["content"] and len(m.asked[0]) == 2      # nothing else is told
