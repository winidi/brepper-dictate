"""A lesson: what the person can say while something is shown, what they can do instead of what was shown, and how it goes on.
The window, the model and the person are made up (test_pc_show.py)."""
import threading
import time
from types import SimpleNamespace as NS

import pytest

import lesson
import pc_agent
import pc_guard
import pc_show as ps
from test_pc_show import Desk, Model, one, quick, turn  # noqa: F401 — quick is a fixture

WANT = "Zeig mir, wie ich den Dunkelmodus einschalte"


@pytest.mark.parametrize("kind, said", [
    ("again", "Ich finde es nicht"), ("again", "Hm, das sehe ich nicht."), ("again", "Wo denn?"), ("again", "Zeig nochmal"), ("again", "Ich sehe keinen Pfeil"),
    ("again", "Wo soll ich klicken?"), ("again", "I can't find it"), ("again", "Show me again"),
    ("step", "Mach du das"), ("step", "Kannst du das bitte für mich machen?"), ("step", "Klick du drauf"), ("step", "You do it"), ("step", "Do it for me"),
    ("rest", "Mach du alles"), ("rest", "Mach du den Rest"), ("rest", "Finish it for me"),
    ("next", "Hab ich gemacht"), ("next", "Fertig"), ("next", "Und jetzt?"), ("next", "What now?"),
    ("nod", "Alles klar"), ("nod", "Moment mal"), ("nod", "Got it"),
    ("", "Öffne den Rechner"), ("", "Wo ist die Suche?"), ("", "Wo ist mein Handy?"), ("", "Mach das Licht aus"), ("", "Was ist das für ein Knopf?"), ("", "Mach mal einen Screenshot"),
    ("", "Zeig mir, wie ich drucke"), ("", "Stopp"), ("", ""), ("", "Schreib Anna, dass ich es nicht finde")])
def test_what_is_for_a_lesson(kind, said):
    assert lesson.heard(said) == kind


def test_without_a_lesson_nothing_is_taken():
    assert not lesson.teaching() and not lesson.remark("Ich finde es nicht") and not lesson.written("Ich finde es nicht", object())


def test_only_the_window_of_the_lesson_ends_it():
    told, client = [], object()
    one_ = NS(c=client, hear=lambda kind: told.append(kind) or True)
    lesson.begin(one_)
    try:
        assert not lesson.written("Wie wird das Wetter?", object()) and told == []
        assert lesson.written("Wo denn?", client) and told == ["again"]
        assert not lesson.written("Wie wird das Wetter?", client) and told[-1] == "end"
    finally:
        lesson.end(one_)
    assert not lesson.teaching()


@pytest.mark.parametrize("rect, words", [((900, 10, 50, 20), "Oben rechts"), ((10, 380, 50, 20), "Links"), ((480, 760, 40, 20), "Unten in der Mitte")])
def test_where_it_is_in_words(quick, rect, words):  # noqa: F811
    assert lesson.place_words(rect, (0, 0, 1000, 800)) == words
    assert lesson.place_words(rect, None) == "" == lesson.place_words(rect, (0, 0, 200, 100))


# ---------------------------------------------------------------- in a lesson

def pages(d, *lists):
    """A click by the person goes on to the next list of controls."""
    left = list(lists)

    def on():
        d.names = [n if isinstance(n, tuple) else ("button", n) for n in left.pop(0)]
    return on


def later(f, s=0.08):
    threading.Timer(s, f).start()


def test_i_cannot_find_it_shows_it_again_and_larger(monkeypatch):
    d = Desk("Menü", "Suche")
    on, n = pages(d, ["Hell", "Dunkel", "Zurück"]), []

    def person(text):
        n.append(text)
        if len(n) < 3:
            later(lambda: lesson.remark("Ich finde es nicht"))
            return None
        on()
        return "click"
    b, c, _ = turn(monkeypatch, WANT, Model(one("click", 1, "Klick auf „Menü“."), one("done", text="x")), d, person)
    bigs = [s.marks[0].big for s in b.shown]
    assert c.outcome == "done" and bigs == [1.0, ps.LARGER[1], ps.LARGER[2]] and all(s.marks[0].pointer for s in b.shown)
    assert "Oben links" in b.shown[1].marks[0].hint and len({s.marks[0].rect for s in b.shown}) == 1


def test_each_step_is_said_once_and_again_when_they_do_not_find_it(monkeypatch):
    d, said, n = Desk("Menü", "Suche"), [], []
    on = pages(d, ["Hell", "Dunkel", "Zurück"])
    make = pc_agent.PcClient.__init__

    def init(self, *a, **k):
        make(self, *a, **k)
        self.on_say = said.append
    monkeypatch.setattr(pc_agent.PcClient, "__init__", init)

    def person(text):
        n.append(text)
        if len(n) == 1:
            later(lambda: lesson.remark("Wo denn?"))
            return None
        on()
        return "click"
    turn(monkeypatch, WANT, Model(one("click", 1, "Klick auf „Menü“."), one("done", text="x")), d, person)
    assert said == ["Klick auf „Menü“.", "Oben links: Klick auf „Menü“."]


def test_nothing_done_for_a_while_it_is_shown_once_more_and_only_once(monkeypatch):
    monkeypatch.setattr(ps, "REMIND_S", 0.15)
    monkeypatch.setattr(ps, "PATIENCE_S", 0.6)
    b, c, text = turn(monkeypatch, WANT, Model(one("click", 1, "Klick auf „Menü“.")), Desk("Menü", "Suche"), lambda text: None)
    assert [s.marks[0].big for s in b.shown] == [1.0, ps.LARGER[1]] and c.outcome == "stopped" and "weiter" in text


def test_you_do_it_does_this_one_step_and_the_lesson_goes_on(monkeypatch):
    d, did, n = Desk("Menü", "Suche"), [], []
    on = pages(d, ["Hell", "Dunkel", "Zurück"], ["Hell", "Fertig", "Bild"])

    def act(self, step, item, view, talk, notes):
        did.append((step["action"], item.name))
        on()
        return "ok"
    monkeypatch.setattr(pc_agent.PcClient, "_act", act)

    def person(text):
        n.append(text)
        if len(n) == 1:
            later(lambda: lesson.remark("Mach du das"))
            return None
        on()
        return "click"
    m = Model(one("click", 1, "Klick auf „Menü“."), one("click", 2, "Klick auf „Dunkel“."), one("done", text="x"))
    _, c, _ = turn(monkeypatch, WANT, m, d, person)
    assert did == [("click", "Menü")] and c.outcome == "done" and len(n) == 2 and "Brepper did it for them" in m.asked[1]


def test_what_the_guard_forbids_stays_theirs(monkeypatch):
    d, n = Desk("Jetzt kaufen", "Suche"), []
    monkeypatch.setattr(pc_agent.PcClient, "_judge", lambda *a: pc_guard.Verdict(pc_guard.NEVER, "Kaufen", "Kaufen kannst nur du.", "buy"))

    def person(text):
        n.append(text)
        if len(n) == 1:
            later(lambda: lesson.remark("Mach du das"))
            return None
        return "esc"
    _, c, _ = turn(monkeypatch, WANT, Model(one("click", 1, "Klick auf „Jetzt kaufen“.")), d, person)       # (this desk raises when anything is clicked)
    assert len(n) == 2 and c.outcome == "stopped"


def test_the_rest_is_handed_over(monkeypatch):
    goals = []

    def do(self, goal, talk, only_look=False):
        goals.append(goal)
        yield "Erledigt."
    monkeypatch.setattr(pc_agent.PcClient, "_do", do)

    def person(text):
        later(lambda: lesson.remark("Mach du den Rest"))
    b, _, text = turn(monkeypatch, WANT, Model(one("click", 1, "Klick auf „Menü“.")), Desk("Menü", "Suche"), person)
    assert goals and goals[0].startswith(WANT) and text.endswith("Erledigt.") and not b.showing and not lesson.teaching()


def clicks_beside(b, on, at):
    """The person clicks somewhere else, and the window changes by it."""
    b.now.missed = [(*at, time.monotonic())]
    on()


def test_a_click_elsewhere_goes_on_from_there(monkeypatch):
    d, n = Desk("Menü", "Suche"), []
    on = pages(d, ["Suchen nach", "Zurück", "Leeren"], ["Hell", "Dunkel", "Ende"])
    boards = []
    show = ps._Shows.put

    def put(self, *a, **k):
        boards[:] = [ps._board()]
        return show(self, *a, **k)
    monkeypatch.setattr(ps._Shows, "put", put)

    def person(text):
        n.append(text)
        if len(n) == 1:
            later(lambda: clicks_beside(boards[0], on, (30, 90)))      # on "Suche"
            return None
        on()
        return "click"
    m = Model(one("click", 1, "Klick auf „Menü“."), one("click", 2, "Klick auf „Zurück“."), one("done", text="x"))
    _, c, _ = turn(monkeypatch, WANT, m, d, person)
    assert c.outcome == "done" and 'they clicked "Suche" instead' in m.asked[1] and "They were on this screen before" not in m.asked[1]


def test_a_field_that_is_gone_was_not_typed_into(monkeypatch):
    d, boards = Desk(("field", "Rufnummer"), "Service"), []
    on = pages(d, ["Hilfe", "Zurück"])
    show = ps._Shows.put

    def put(self, *a, **k):
        boards[:] = [ps._board()]
        return show(self, *a, **k)
    monkeypatch.setattr(ps._Shows, "put", put)
    m = Model(one("type", 1, "Gib hier deine „Rufnummer“ ein."), one("no"), one("no"))
    _, c, text = turn(monkeypatch, WANT, m, d, lambda text: later(lambda: clicks_beside(boards[0], on, (30, 90))))
    assert 'they clicked "Service" instead' in m.asked[1] and "they typed" not in m.asked[1] and c.outcome == "gave up"


def test_done_right_after_a_click_elsewhere_is_looked_at_twice(monkeypatch):
    d, boards = Desk("Menü", "Suche"), []
    on = pages(d, ["Hilfe", "Zurück", "Leeren"])
    show = ps._Shows.put

    def put(self, *a, **k):
        boards[:] = [ps._board()]
        return show(self, *a, **k)
    monkeypatch.setattr(ps._Shows, "put", put)

    def person(text):
        later(lambda: clicks_beside(boards[0], on, (30, 90)))
    m = Model(one("click", 1, "Klick auf „Menü“."), one("done", text="x"), one("done", text="x"))
    _, c, text = turn(monkeypatch, WANT, m, d, person)
    assert len(m.asked) == 3 and "Their last click was a different one" in m.asked[2] and c.outcome == "unsure" and "Schau mal" in text


def test_what_was_set_is_saved_before_it_is_done(monkeypatch):
    d = Desk("Darstellung", "Suche")
    on = pages(d, [("checkbox", "Dunkel"), "Änderungen speichern", "Zurück"], [("checkbox", "Dunkel"), "Gespeichert", "Zurück"])

    def person(text):
        if "„Dunkel“" in text:
            d.state["Dunkel"] = ["checked"]
        else:
            on()
        return "click"
    m = Model(one("click", 1, "Klick auf „Darstellung“."), one("click", 1, "Klick auf „Dunkel“."), one("done", text="x"), one("done", text="x"))
    b, c, _ = turn(monkeypatch, WANT, m, d, person)
    assert b.said[-1] == "Klick auf „Änderungen speichern“." and c.outcome == "done"


def test_a_save_button_that_was_always_there_is_only_mentioned(monkeypatch):
    d = Desk(("checkbox", "Dunkel"), "Speichern")

    def person(text):
        d.state["Dunkel"] = ["checked"]
        return "click"
    b, c, text = turn(monkeypatch, WANT, Model(one("click", 1, "Klick auf „Dunkel“."), one("done", text="x")), d, person)
    assert len(b.shown) == 1 and c.outcome == "done" and "„Speichern“" in text


def test_what_did_nothing_is_not_shown_again_at_once(monkeypatch):
    d, n = Desk("Menü", "Mehr", "Suche"), []
    on = pages(d, ["Hell", "Dunkel", "Zurück"])

    def person(text):
        n.append(text)
        if len(n) == 2:
            on()
        return "click"
    m = Model(one("click", 1, "Klick auf „Menü“."), one("click", 1, "Klick auf „Menü“."), one("click", 2, "Klick auf „Mehr“."), one("done", text="x"))
    _, c, _ = turn(monkeypatch, WANT, m, d, person)
    assert n == ["Klick auf „Menü“.", "Klick auf „Mehr“."] and "was clicked and nothing happened" in m.asked[2] and c.outcome == "done"


def test_back_on_the_way_the_same_step_comes_without_the_model(monkeypatch):
    d, n, boards = Desk("Menü", "Suche", "Mehr"), [], []
    on = pages(d, ["Hell", "Dunkel", "Ende"], ["Hilfe", "Zurück", "Leeren"], ["Menü", "Suche", "Mehr"], ["Hell", "Dunkel", "Ende"], ["Fertig", "Bild", "Ton"])
    show = ps._Shows.put

    def put(self, *a, **k):
        boards[:] = [ps._board()]
        return show(self, *a, **k)
    monkeypatch.setattr(ps._Shows, "put", put)

    def person(text):
        n.append(text)
        if len(n) == 2:
            later(lambda: clicks_beside(boards[0], on, (30, 130)))
            return None
        on()
        return "click"
    m = Model(one("click", 1, "Klick auf „Menü“."), one("click", 2, "Klick auf „Dunkel“."), one("click", 2, "Klick auf „Zurück“."), one("click", 2, "Klick auf „Dunkel“."), one("done", text="x"))
    _, c, _ = turn(monkeypatch, WANT, m, d, person)
    assert n == ["Klick auf „Menü“.", "Klick auf „Dunkel“.", "Klick auf „Zurück“.", "Klick auf „Menü“.", "Klick auf „Dunkel“."]
    assert len(m.asked) == 5 and c.outcome == "done"


def test_keys_that_were_pressed_are_noticed_though_nothing_changes(monkeypatch):
    asked, now = [], []
    monkeypatch.setattr(ps, "_holds", lambda keys: asked.append(keys) or (lambda: bool(now)))
    m = Model(one("press", 0, "Drücke Strg und Plus.", text="Ctrl++"), one("done", text="x"))
    _, c, _ = turn(monkeypatch, WANT, m, Desk("Menü", "Suche"), lambda text: later(lambda: now.append(1)))
    assert asked == ["Ctrl++"] and c.outcome == "done" and "they pressed it" in m.asked[1]


def test_nor_are_they_asked_for_twice_when_they_say_so(monkeypatch):
    monkeypatch.setattr(ps, "_holds", lambda keys: None)
    m = Model(one("press", 0, "Drücke Strg und Plus.", text="Ctrl++"), one("done", text="x"))
    b, c, _ = turn(monkeypatch, WANT, m, Desk("Menü", "Suche"), lambda text: later(lambda: lesson.remark("Hab ich gemacht")))
    assert len(b.shown) == 1 and c.outcome == "done"


def test_only_the_keys_that_were_named_are_looked_at(monkeypatch):
    import ctypes
    if not pc_agent.WINDOWS:
        pytest.skip("Windows")
    looked = []
    monkeypatch.setattr(ctypes, "windll", NS(user32=NS(GetAsyncKeyState=lambda k: looked.append(k) or (0x8000 if k in (0x11, 0x6B) else 0))))
    assert ps._holds("Ctrl++")() and set(looked) == {0x11, 0xBB, 0x6B}
    assert not ps._holds("Strg+P")() and ps._holds("die Leertaste und noch was") is None


def test_before_it_gives_up_it_asks_for_the_way_back(monkeypatch):
    d = Desk("Menü", "Suche")
    on = pages(d, ["Hilfe", "Zur Startseite", "Leeren"], ["Hell", "Dunkel", "Ende"])

    def person(text):
        on()
        return "click"
    m = Model(one("click", 1, "Klick auf „Menü“."), one("no"), one("click", 2, "Klick auf „Zur Startseite“."), one("done", text="x"))
    b, c, _ = turn(monkeypatch, WANT, m, d, person)
    assert b.said == ["Klick auf „Menü“.", "Klick auf „Zur Startseite“."] and "dead end" in m.asked[2] and c.outcome == "done"


def test_words_for_a_lesson_open_nothing(monkeypatch):
    told = []
    one_ = NS(c=None, hear=lambda kind: told.append(kind) or True)
    lesson.begin(one_)
    try:
        r = pc_agent.instant({"pc_enabled": True}, None, "Ich finde es nicht", 0)
    finally:
        lesson.end(one_)
    assert r is not None and r.ok and not r.text and told == ["again"]
