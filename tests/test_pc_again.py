"""A page of before comes up again: out of an open tab, or out of Recall, with the passage marked (pc_again.py)."""
from types import SimpleNamespace as NS

import bot
import pc_again
import pc_agent
import pytest
import recall_agent
import recall_show
from test_pc_agent import Desk, Model, Site, client, run, step

TABS = [{"tab": 5, "title": "Schnäppchen & Deals: mydealz", "url": "https://www.mydealz.de/", "active": False},
        {"tab": 6, "title": "Chat / X", "url": "https://x.com/chat", "active": True},
        {"tab": 7, "title": "Einstellungen", "url": "brave://settings", "active": False}]


class Tabs(Site):
    def __init__(self, tabs=TABS, **kw):
        super().__init__(("button", "Los"), **kw)
        self.tabs, self.activated = tabs, []

    def call(self, op, timeout=10, **a):
        if op == "tabs":
            return {"tabs": self.tabs}
        if op == "activate":
            self.activated.append(a["tab"])
            return {"tab": a["tab"]}
        return super().call(op, timeout, **a)


class Knows(Model):
    """Answers the question about pages of before, and keeps what it was asked."""

    def __init__(self, *found, quote="", **kw):
        super().__init__(**kw)
        self.found, self.quote, self.before = list(found), quote, []

    def json(self, messages, schema, max_tokens=0, timeout=None, tries=2):
        if schema is pc_again.SCHEMA:
            self.before.append(messages[-1]["content"])
            return dict({"wish": "", "what": "no", "tab": 0, "place": False, "more": False}, **(self.found.pop(0) if self.found else {}))
        if schema is pc_again.SPOT_SCHEMA:
            return {"quote": self.quote}
        return super().json(messages, schema, max_tokens, timeout, tries)


@pytest.fixture(autouse=True)
def no_browser(monkeypatch):
    monkeypatch.setattr(recall_show, "_let_browser_forward", lambda: None)
    monkeypatch.setattr(recall_show, "open_in_browser", lambda url: pytest.fail("the person's own browser"))


@pytest.fixture
def remembers(monkeypatch):
    """Recall, as it answers: (what it says, what became of the page)."""
    seen = NS(asked=[], says=["Das war auf mydealz.de.", bot.Cards([{"type": "recall_found", "hits": []}])], how="exact")

    class Fake:
        def __init__(self, cfg, service, model=None, front=None):
            self.trace, self.response_id, self.must_open, self.line_of = {}, "recall:1", False, None

        def stream(self, messages, previous=""):
            seen.asked.append((pc_agent.said_last(messages), self.must_open))
            seen.line = self.line_of and self.line_of("Lampe\nPreis: 39,99 €\nVersand gratis")
            self.trace["how"] = seen.how
            yield from seen.says

        def cancel(self):
            pass
    monkeypatch.setattr(recall_agent, "RecallClient", Fake)
    return seen


def at(model, site, recall=False):
    c = client(model, Desk([], bridge=site), recall_enabled=recall)
    c.service = NS(store=object() if recall else None, bridge=site)
    c.desk.is_browser = lambda w: True
    return c


def test_words_that_can_mean_a_page_of_before():
    for said in ("Kannst du mir die Schnäppchenseite wieder aufrufen?", "Kannst du mir die Schnäppchenseite aufsuchen?", "Wechsel zum Tab mit der Rechnung", "Bring up the deals page again",
                 "Ich hab irgendwo ein Licht für Monitore gesehen, öffne das"):
        assert pc_again.maybe(said), said
    for said in ("Öffne den Rechner und rechne 19 Prozent von 1249", "Mach das Fenster groß", "Schreib Petra, dass ich später komme"):
        assert not pc_again.maybe(said), said


def test_an_open_tab_comes_to_the_front():
    site, m = Tabs(), Knows({"what": "tab", "tab": 1})
    c = at(m, site)
    text, _ = run(c, "Kannst du mir die Schnäppchenseite wieder aufrufen?")
    assert site.activated == [5] and "mydealz" in text and c.outcome == "answered" and m.asked == []
    assert "Schnäppchen" in m.before[0] and "(in front)" in m.before[0] and "brave://" not in m.before[0]


def test_a_number_that_is_no_tab_brings_nothing_up():
    for n in (0, 9, -1, None, "1"):
        site, m = Tabs(), Knows({"what": "tab", "tab": n}, steps=[step("stop", text="nichts")] * 4)
        run(at(m, site), "Ruf die Seite mit den Schuhen wieder auf")
        assert site.activated == [] and m.asked


def test_the_page_in_front_is_left_to_the_usual_way():
    site, m = Tabs(), Knows({"what": "tab", "tab": 2}, steps=[step("stop", text="nichts")] * 4)
    run(at(m, site), "Zeig mir den Chat wieder an")
    assert site.activated == [] and m.asked


def test_recall_opens_what_no_tab_has(remembers):
    site, m = Tabs(), Knows({"what": "seen", "place": True}, quote="Preis: 39,99 €")
    c = at(m, site, recall=True)
    said = "Ich hab irgendwo ein Licht gesehen, öffne das und markier den Preis"
    text, pieces = run(c, said)
    assert remembers.asked == [(said, True)] and "mydealz.de" in text and any(isinstance(p, bot.Cards) for p in pieces)
    assert c.outcome == "answered" and m.asked == [] and site.activated == []
    assert remembers.line == "Preis: 39,99 €"                           # and that line is the one to mark


def test_only_a_line_that_stands_there_is_marked(remembers):
    run(at(Knows({"what": "seen", "place": True}, quote="Preis: 49,99 €"), Tabs(), recall=True), "Ich hab irgendwo ein Licht gesehen, markier den Preis")
    assert remembers.line == ""
    run(at(Knows({"what": "seen"}), Tabs(), recall=True), "Ich hab irgendwo ein Licht gesehen, öffne das")
    assert remembers.line is None                                       # no place asked for: Recall's own passage


def test_where_did_i_read_that_is_told_and_opens_nothing(remembers):
    m = Knows({"what": "seen", "place": True})
    c = at(m, Tabs(), recall=True)
    run(c, "Wo hab ich das mit den Milben gelesen?")
    assert m.before == [] and remembers.asked == [("Wo hab ich das mit den Milben gelesen?", False)]
    run(at(m, Tabs(), recall=True), "Zeig mir, wo ich das mit den Milben gelesen habe")
    assert m.before and remembers.asked[-1][1] is True


def test_a_place_on_a_page_is_asked_of_recall_before_the_tab(remembers):
    site, m = Tabs(), Knows({"what": "tab", "tab": 1, "place": True})
    run(at(m, site, recall=True), "Zeig mir auf der Schnäppchenseite nochmal, wo der Preis stand")
    assert len(remembers.asked) == 1 and site.activated == []


def test_which_one_is_a_question_that_waits(remembers):
    remembers.how = None
    c = at(Knows({"what": "seen"}), Tabs(), recall=True)
    run(c, "Öffne die Seite, die ich gestern gelesen habe")
    assert c.outcome == "asked" and pc_agent._talks[c.response_id].recall == "recall:1"


def test_nothing_found_goes_the_usual_way_and_says_nothing_of_it(remembers):
    remembers.how, remembers.says = None, ["Dazu habe ich nichts gefunden."]
    m = Knows({"what": "seen"}, steps=[step("stop", text="Das kenne ich nicht.")] * 4)
    text, _ = run(at(m, Tabs(), recall=True), "Öffne den Artikel über Bienen, den ich gelesen habe")
    assert m.asked and "nichts gefunden" not in text


def test_what_is_left_of_the_task_is_done_there():
    site, m = Tabs(), Knows({"what": "tab", "tab": 1, "more": True}, steps=[step("click", 1), step("stop", text="fertig")] + [step("stop", text="fertig")] * 3)
    run(at(m, site), "Hol die Schnäppchenseite wieder nach vorne und klick auf Los")
    assert site.activated == [5] and "is in front now" in m.asked[0] and ("click", 1, "") in site.did


def test_a_place_on_an_open_page_without_recall_is_marked(monkeypatch):
    shown = []
    monkeypatch.setattr(recall_show, "show", lambda hit, bridge=None: (shown.append(hit), recall_show.Shown("exact", hit["url"], "Die Stelle ist markiert."))[1])
    site = Tabs(text="Monitorlicht\nJetzt für 39,99 € bei Xiaomi\nVersand gratis")
    text, _ = run(at(Knows({"what": "tab", "tab": 1, "place": True}, quote="Jetzt für 39,99 € bei Xiaomi"), site), "Geh wieder auf die Schnäppchenseite und zeig mir die Zeile mit dem Preis")
    assert site.activated == [5] and shown[0]["quote"] == "Jetzt für 39,99 € bei Xiaomi" and "markiert" in text
    shown.clear()
    text, _ = run(at(Knows({"what": "tab", "tab": 1, "place": True}, quote="Steht da gar nicht"), site), "Geh wieder auf die Schnäppchenseite und zeig mir die Zeile mit dem Preis")
    assert shown == [] and "not find that place" in text


def test_a_place_on_the_page_in_front_is_really_marked(monkeypatch):
    shown, how = [], ["exact"]
    monkeypatch.setattr(recall_show, "show", lambda hit, bridge=None: (shown.append(hit["quote"]), recall_show.Shown(how[0], hit["url"], "Die Stelle ist markiert."))[1])
    site = Tabs(text="Milben\nSie sind 0,1 bis 0,5 mm groß.")
    said, there = "Ruf den Chat nochmal auf und markier, wie groß die sind", {"what": "tab", "tab": 2, "place": True}
    c = at(Knows(there, quote="Sie sind 0,1 bis 0,5 mm groß."), site)
    text, _ = run(c, said)
    assert shown == ["Sie sind 0,1 bis 0,5 mm groß."] and shown[0] in text and "markiert" in text
    assert site.activated == [] and c.outcome == "answered" and "in front" not in text
    for quote, how[0] in (("", "exact"), ("Sie sind 0,1 bis 0,5 mm groß.", "gone")):        # not to be marked: the usual way
        m = Knows(there, quote=quote, steps=[step("stop", text="nichts")] * 4)
        text, _ = run(at(m, site), said)
        assert m.asked and "markiert" not in text


def test_a_line_on_this_page_is_marked_though_it_is_no_page_of_before(monkeypatch):
    shown = []
    monkeypatch.setattr(recall_show, "show", lambda hit, bridge=None: (shown.append(hit["quote"]), recall_show.Shown("exact", hit["url"], "Die Stelle ist markiert."))[1])
    site = Tabs(text="Milben\nIhr Kot löst Allergien aus.")
    for said in ("Markier mir hier die Stelle, wo was von Allergien steht", "Zeig mir, wo steht, dass Allergien kommen"):
        shown.clear()
        text, _ = run(at(Knows({"what": "no"}, quote="Ihr Kot löst Allergien aus."), site), said)
        assert shown == ["Ihr Kot löst Allergien aus."] and "markiert" in text and site.activated == []
    shown.clear()                                                       # another program is in front: not the page behind it
    m = Knows({"what": "no"}, quote="Ihr Kot löst Allergien aus.", steps=[step("stop", text="nichts")] * 4)
    c = at(m, site)
    c.desk.is_browser = lambda w: False
    run(c, "Markier mir hier die Stelle, wo was von Allergien steht")
    assert shown == [] and m.asked
    for said in ("Markier die Mail als gelesen, wo Petra steht", "Zeig mir, wo die Einstellungen sind", "Markiere die dritte Zeile"):
        assert not pc_again.HERE.search(said), said


def test_a_cloud_model_hears_of_no_private_tab():
    m = Knows({"what": "no"}, steps=[step("stop", text="nichts")] * 4)
    m.cloud, m.allows, m.may_see = True, lambda url="", title="", program="": "mydealz" not in url, lambda *a: None
    run(at(m, Tabs()), "Ruf die Schnäppchenseite wieder auf")
    assert m.before and "mydealz" not in m.before[0] and all("mydealz" not in a for a in m.asked)


def test_tabs_that_fit_the_task_are_named_to_the_model():
    m = Knows(steps=[step("stop", text="nichts")] * 4)
    run(at(m, Tabs()), "Vergleich die Schnäppchen mit dem Chat")
    assert '"Schnäppchen & Deals: mydealz" (' in m.asked[0]
    m = Knows(steps=[step("stop", text="nichts")] * 4)
    run(at(m, Tabs()), "Trag Mika als Namen ein")
    assert "Tabs open" not in m.asked[0]


def test_words_that_go_on_with_the_last_task():
    for said in ("Und jetzt mal drei.", "Nein, die andere", "Die zweite bitte", "Mach das rückgängig", "Ja, nimm die erste"):
        assert pc_agent.goes_on(said), said
    for said in ("Öffne den Rechner", "Schau mal, was in der Ukraine los ist", "Und wo kann ich hier meine Einstellungen sehen?", "Nein"):
        assert not pc_agent.goes_on(said), said


def test_a_new_task_is_no_answer_to_the_question_before():
    class Says(Model):
        def json(self, messages, schema, **kw):
            return {"answers": False} if schema is pc_agent.ANSWERS_SCHEMA else super().json(messages, schema, **kw)
    m = Says([step("ask", text="Welche Seite?")])
    c = client(m, Desk([("button", "Los", "")]))
    run(c, "Öffne etwas Schönes")
    m.steps = [step("stop", text="nichts")] * 4
    m.asked.clear()
    run(client(m, Desk([("button", "Los", "")])), "Schreib bitte Petra, dass es später wird", previous=c.response_id)
    assert "Task of the person: Schreib bitte Petra" in m.asked[0]


@pytest.mark.parametrize("said, maybe", [("Und wann war die nochmal?", False), ("Worum geht es in der sechsten Mail?", False), ("Wie viel kostet das heute?", False), ("Wie hieß die Seite nochmal?", True), ("Was stand vorhin im Tab?", True),
                                         ("Geh nochmal zurück zu der Seite mit dem Rezept", True), ("Wie hieß der Artikel, den ich gestern gelesen habe?", True), ("Zeig mir das nochmal", True)])
def test_a_fact_asked_for_is_no_page_to_bring_back(said, maybe):
    assert pc_again.maybe(said) is maybe
