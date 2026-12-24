"""What was said before is understood in another window too (earlier.py), and an answer has a short part and the rest."""
import types

import bot
import earlier
import pc_agent
import pytest
import recall_agent
from test_pc_agent import Desk, Model, client, run, step

pytestmark = pytest.mark.usefixtures("remembers_turns")


class Links(Model):
    """The model of test_pc_agent.py that also says what words go on with."""

    def __init__(self, *found, **kw):
        super().__init__(**kw)
        self.found, self.asked_before = list(found), []

    def json(self, messages, schema, max_tokens=0, timeout=None, tries=2):
        if schema is earlier.SCHEMA:
            self.asked_before.append(messages[-1]["content"])
            found = self.found.pop(0) if self.found else (0, "")
            if isinstance(found, Exception):
                raise found
            return {"before": found[0], "meant": found[1]}
        return super().json(messages, schema, max_tokens, timeout, tries)


def desk():
    return Desk([("button", "Mal", ""), ("button", "Los", "")])


DONE = [step("click", 1), step("done", text="Der Rechner zeigt 1.500.")]


def first(m, said="Rechne dreißig mal fünfzig im Taschenrechner"):
    c = client(m, desk())
    run(c, said)
    return c


def test_the_first_words_ask_nothing_of_before():
    m = Links(steps=list(DONE))
    first(m)
    assert m.asked_before == [] and len(earlier.lately()) == 1


def test_words_in_a_new_window_go_on_with_the_last_task():
    m = Links((1, "Rechne im Taschenrechner das Ergebnis 1.500 mal drei"), steps=list(DONE) + [step("done", text="4.500")] * 3)
    first(m)
    n = len(m.asked)
    c = client(m, desk())
    run(c, "Und jetzt mal drei")
    assert "dreißig mal fünfzig" in m.asked_before[0] and "They say now: Und jetzt mal drei" in m.asked_before[0]
    assert "Task of the person: Rechne im Taschenrechner das Ergebnis 1.500 mal drei" in m.asked[n]
    assert "Earlier in this conversation: they said: Rechne dreißig mal fünfzig" in m.asked[n]
    kept = earlier.lately()[-1]
    assert kept.said == "Und jetzt mal drei" and kept.meant.startswith("Rechne im Taschenrechner")


def test_a_task_of_its_own_hears_nothing_of_before():
    m = Links((0, ""), steps=list(DONE) + [step("done", text="offen")] * 3)
    first(m)
    n = len(m.asked)
    run(client(m, desk()), "Leg einen Termin für Freitag an")
    assert len(m.asked_before) == 1 and "Task of the person: Leg einen Termin" in m.asked[n]
    assert "Earlier in this conversation" not in m.asked[n] and "dreißig" not in m.asked[n]


@pytest.mark.parametrize("found", [(7, "Unsinn"), (-1, "Unsinn"), ("1", "Unsinn"), (True, "Unsinn"), RuntimeError("no answer")])
def test_a_useless_answer_leaves_the_words_as_they_are(found):
    m = Links(found if isinstance(found, Exception) else found, steps=list(DONE) + [step("done", text="offen")] * 3)
    first(m)
    n = len(m.asked)
    run(client(m, desk()), "Leg einen Termin für Freitag an")
    assert "Task of the person: Leg einen Termin" in m.asked[n] and "Unsinn" not in m.asked[n]


def test_the_answer_to_a_question_is_one_in_a_new_window_too():
    m = Links((1, "Öffne die Datei alt.txt"), steps=[step("ask", text="Welche Datei?")])
    c = first(m, "Öffne die Datei")
    assert c.outcome == "asked"
    m.steps = [step("done", text="offen")] * 3
    m.asked.clear()
    run(client(m, desk()), "Die alte Datei mit Namen alt, bitte")
    assert "You asked: Welche Datei?" in m.asked[0] and "The person answered: Die alte Datei mit Namen alt, bitte" in m.asked[0]


def test_only_the_last_ten_of_the_last_half_hour(monkeypatch):
    for i in range(14):
        earlier.keep(f"Satz {i}", "ok")
    assert [t.said for t in earlier.lately()] == [f"Satz {i}" for i in range(4, 14)]
    now = earlier.time.monotonic()
    monkeypatch.setattr(earlier.time, "monotonic", lambda: now + earlier.WITHIN_S + 1)
    assert earlier.lately() == []


def test_a_cloud_model_hears_only_of_its_own_turns():
    earlier.keep("Wie viel ist auf meinem Konto?", "1.200 Euro", where="Sparkasse")
    earlier.keep("Wie hoch ist der Berg?", "5.895 Meter", cloud=True)
    assert [t.said for t in earlier.lately(cloud=True)] == ["Wie hoch ist der Berg?"] and len(earlier.lately()) == 2


def test_the_list_says_where_it_was_and_is_not_endless():
    earlier.keep("Lies das vor " * 60, "lang " * 200, where="Der Spiegel")
    text = earlier.listed(earlier.lately())
    assert "(in front then: \"Der Spiegel\")" in text and len(text) < 700


# --- an answer in two parts ---------------------------------------------------------

def parts(*pieces):
    p = pc_agent._Parts()
    return [x for piece in pieces for x in p(piece)]


@pytest.mark.parametrize("pieces, lead, rest", [
    (("Ja, das geht.\n\nDu musst nur den Namen nennen.",), "Ja, das geht.", "Du musst nur den Namen nennen."),
    (("Ja, das", " geht.\n", "\n", "Du musst ", "nur.\n\nMehr."), "Ja, das geht.", "Du musst nur.\n\nMehr."),
    (("\n\nJa, das geht.", "\n \n- eins\n- zwei"), "Ja, das geht.", "- eins\n- zwei")])
def test_the_first_empty_line_begins_the_details(pieces, lead, rest):
    out = parts(*pieces)
    at = next(i for i, x in enumerate(out) if isinstance(x, bot.More))
    assert "".join(out[:at]) == lead and "".join(out[at + 1:]) == rest and "".join(out) == f"{lead}\n\n{rest}"


@pytest.mark.parametrize("pieces", [("Sie heizt.\n\n\\n\n\nSie kühlt auch.",), ("Sie heizt.", "\n\n", "\\n", "\n\n", "Sie kühlt", " auch."), ("Sie heizt.\n\n", "\\", "n\n", "Sie kühlt auch."), ("Sie heizt.\n\n\\\nSie kühlt auch.",), ("Sie heizt.\n\n\\", "\nSie kühlt auch.")])
def test_a_line_break_written_out_in_letters_is_not_shown(pieces):
    assert "".join(parts(*pieces)) == "Sie heizt.\n\nSie kühlt auch."


def test_a_path_keeps_its_backslashes():
    assert "".join(parts("Unter C:\\", "neu\\n liegt es.\n\nC:\\n ", "auch.")) == "Unter C:\\neu\\n liegt es.\n\nC:\\n auch."


def test_a_talk_may_go_on_whatever_is_on_the_screen():
    earlier.keep("Wie lange fliegt man nach New York?", "Acht bis neun Stunden.", where="Posteingang", known=True)
    text = earlier.listed(earlier.lately())
    assert "a talk, not about their screen" in text and "Posteingang" not in text


def test_an_answer_of_one_part_has_no_details():
    for pieces in (("Ja.",), ("Ja, das geht.", "\n\n"), ("Erste Zeile\nzweite Zeile",)):
        assert not any(isinstance(x, bot.More) for x in parts(*pieces))


# --- Recall -------------------------------------------------------------------------

def test_recall_takes_up_the_question_from_another_window(monkeypatch):
    c = recall_agent.RecallClient({}, types.SimpleNamespace(store=None, bridge=None), Links((1, "Was kostet das Licht für Monitore?")))
    assert c._from_before("Was kostet die?") == ("Was kostet die?", None)       # nothing was said before
    earlier.keep("Welche Lampe ist gut?", "Das Licht für Monitore.", "pc:1")
    assert c._from_before("Was kostet die?") == ("Was kostet das Licht für Monitore?", None)
    state = recall_agent.State("Wo war das Licht?", "de")
    state.shown = [{}, {}]
    earlier.keep("Wo war das Licht?", "Auf mydealz.de.", recall_agent._remember(state), "recall")
    assert c._from_before("Öffne die zweite") == ("Öffne die zweite", state)    # needs no model
    c._llm.found = [(2, "Was kostet das Licht?")]
    assert c._from_before("Und was kostet das?") == ("Und was kostet das?", state)      # its own words, Recall knows the rest
    c._llm.found = [(0, "")]
    assert c._from_before("Wo hab ich das mit den Bienen gelesen?") == ("Wo hab ich das mit den Bienen gelesen?", None)


def test_what_was_done_before_is_not_done_again():
    m = Links((1, "Schreib Butter auf die Einkaufsliste"), steps=list(DONE) + [step("done", text="Butter steht drauf")] * 3)
    first(m, "Schreib Brot auf die Einkaufsliste")
    n = len(m.asked)
    run(client(m, desk()), "Und Butter.")
    assert 'word for word: "Und Butter."' in m.asked[n] and "do not do it again" in m.asked[n]


def test_what_is_in_the_cart_now_is_what_is_ordered():
    """The cart was changed by hand since: it is not filled again as it was asked for before."""
    m = Links((1, "Bestell zwei Kaffee und eine Milch"), steps=list(DONE) + [step("done", text="weiter gehe ich nicht")] * 3)
    first(m, "Pack zwei Kaffee und eine Milch in den Warenkorb")
    n = len(m.asked)
    run(client(m, desk()), "Ok, dann bestell das jetzt")
    assert "Task of the person: Ok, dann bestell das jetzt" in m.asked[n] and "zwei Kaffee" not in m.asked[n]


def test_words_that_begin_with_and_are_said_to_go_on_with_the_last_request():
    m = Links((1, "Trag nächste Woche Freitag um zehn Zahnreinigung ein"), (0, ""), steps=list(DONE) + [step("done", text="steht drin")] * 6)
    first(m, "Trag nächste Woche Donnerstag Friseur ein")
    run(client(m, desk()), "Und am Freitag um zehn Zahnreinigung.")
    run(client(m, desk()), "Leg einen Termin für Freitag an")
    assert 'begins with "Und"' in m.asked_before[0] and "request 1, the last one" in m.asked_before[0] and "begins with" not in m.asked_before[1]


def test_the_same_words_once_more_go_on_with_nothing():
    """Somebody says it again because it did not work: that is the task itself, and no model is asked what it goes on with."""
    m = Links((1, "etwas anderes"), steps=list(DONE) * 2)
    first(m)
    c = client(m, desk())
    run(c, "Rechne dreißig mal fünfzig im Taschenrechner!")
    assert m.asked_before == []


def page_client(items, url="https://blog.example/a", title="Artikel A"):
    c = client(Model(), desk())
    view = pc_agent.View(kind="page", title=title, url=url, items=items, lines=[i.name for i in items])
    return c, view


def test_a_page_that_was_only_to_be_opened_is_the_end_of_it(monkeypatch):
    c, view = page_client([pc_agent.Item(1, "heading", "Artikel A")])
    monkeypatch.setattr(c, "_proved", lambda *a, **kw: (True, "Der Artikel ist offen.", ""))
    assert c._there_already("Öffne den zweiten Artikel", [], [], view) == ""                       # nothing was done yet
    c.steps.append(("click", "Artikel A", "now on the page Artikel A"))
    assert c._there_already("Öffne den zweiten Artikel", [], [], view) == "Der Artikel ist offen." and c.outcome == "done"
    c.steps.insert(0, ("type", "Name", "typed"))
    assert c._there_already("Öffne den zweiten Artikel", [], [], view) == ""                       # there was more to it than going there


def test_the_words_of_a_question_that_stand_on_the_page_are_about_it(monkeypatch):
    c, _ = page_client([])
    monkeypatch.setattr(c, "_front_text", lambda: "Kassenbon\nBrot 2,49\nMilch 1,19\nKäse 3,20\nSumme 6,88")
    assert c._stands_there("Was kosten Brot, Milch und Käse zusammen?") and not c._stands_there("Wie viele Einwohner hat Portugal?")


def test_the_link_to_the_next_month_is_scrolled_to_once():
    import pc_figures
    c, view = page_client([pc_agent.Item(1, "link", "Impressum")], "https://kalender.example/1")
    c._asks = "Wie viele Termine hab ich im Januar und Februar?"
    c._leads, c._tally = {"Februar": view.url}, (None, types.SimpleNamespace(missing="Februar"))
    assert pc_figures.way_on(c, view) == "Februar" and pc_figures.way_on(c, view) == ""            # (it was led there already)
    c._led.clear()
    view.items.append(pc_agent.Item(2, "link", "Februar"))
    assert pc_figures.way_on(c, view) == ""                                                        # it is in sight: the model sees it itself


def test_the_end_names_no_figure_the_model_made_up(monkeypatch):
    c, view = page_client([pc_agent.Item(1, "heading", "12 offene Rechnungen")])
    for says, told in (("Von den 12 Rechnungen ließ sich keine öffnen.", "Von den 12"), ("Erst 37 von ihnen sind erledigt.", "Kein Weg")):
        monkeypatch.setattr(c._model, "chat", lambda *a, says=says, **kw: says)
        assert told in c._why_not("Bezahl alle Rechnungen", ["clicked"], view, "Kein Weg führt weiter.")
