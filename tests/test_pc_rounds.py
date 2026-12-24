"""Does a task get on, or does it go round in circles (pc_rounds.py)? After a test by a person: words marked, made bold,
marked again and made plain again, a menu opened and closed, twelve clicks in twenty seconds until they stopped it."""
import pytest

import pc_agent
import pc_rounds
from test_pc_agent import Desk, Model, client, quick, run, step, yes  # noqa: F401  (quick: a fixture)

LOOK = "its words look like this: "


def view(*lines, bold=False, saved=False, buttons=("Fett", "Liste")):
    items = [pc_agent.Item(1, "textbox", "Nachricht", ['holds "Hallo Oliver"'] + [LOOK + 'bold: "Hallo Oliver"'] * bold)]
    items += [pc_agent.Item(n, "button", b, []) for n, b in enumerate(buttons, 2)]
    return pc_agent.View(kind="page", url="https://mail.example.com/#neu", items=items, lines=[*lines, *["Entwurf gespeichert 12:44"] * saved])


def clicked(n, told="the screen changed"):
    return [("click", f'clicked button "{n}"', told)]


def test_bold_on_and_off_is_a_circle_whatever_else_blinks():
    steps, r = [], pc_rounds.Rounds("mach das fett", view())
    counts = []
    for i in range(1, 12):
        steps += clicked("Fett")
        counts.append(r.look(view(bold=i % 2 == 1, saved=i % 3 == 0), steps))
    assert counts[0] == 0 and counts[-1] >= pc_rounds.END - 2 and counts == sorted(counts) or max(counts) >= pc_rounds.CHECK


def test_twenty_things_put_away_one_by_one_are_no_circle():
    names = [f"Rechnung {i}" for i in range(20)]
    r, steps = pc_rounds.Rounds("lösch die alten Rechnungen", view(*names)), []
    for i in range(1, 21):
        steps += clicked("Löschen")
        assert r.look(view(*names[i:]), steps) == 0


def test_a_counter_gets_on_and_what_only_looks_does_not_count():
    r, steps = pc_rounds.Rounds("zwölf Stück", view("1 Stück")), []
    for i in range(2, 13):
        steps += clicked("Mehr")
        assert r.look(view(f"{i} Stück"), steps) == 0
    for what in ("read", "wait", "scroll", "mark"):
        steps.append((what, "", ""))
        assert r.look(view("12 Stück"), steps) == 0
    steps += clicked("Karte", "the picture in the window changed, none of its words")
    assert r.look(view("12 Stück"), steps) == 0


def test_drawing_changes_no_word_and_gets_on_all_the_same():
    r, steps = pc_rounds.Rounds("Zeichne zwei Kästchen und verbinde sie", view()), []
    for _ in range(6):
        steps += [*clicked("Rechteck"), ("hand", "Zeichne ein Rechteck", "done: gezeichnet"), ("hand step", "drag", "dragged; the screen changed")]
        assert r.look(view(), steps) == 0
    for i in range(1, 4):
        steps.append(("hand", "Zeichne ein Rechteck", "stuck: "))
        assert r.look(view(), steps) == i


def test_the_time_of_day_is_nothing_new():
    r, steps = pc_rounds.Rounds("x", view("Gespeichert um 12:43")), []
    for i in range(1, 4):
        steps += clicked("Liste")
        assert r.look(view(f"Gespeichert um 12:4{3 + i}"), steps) == i


def button(name):
    return pc_agent.Item(2, "button", name, [])


def test_marked_words_get_the_same_look_once():
    r, steps = pc_rounds.Rounds("mach die Überschrift fett", view()), []

    def do(action, item=None, text="", told=""):
        s = step(action, item.number if item else 0, text)
        why = r.again(s, item, steps)
        if not why:
            r.went(s, item, told)
            steps.append((action, text, told))
            r.look(view(), steps)
        return why
    assert not do("mark", text="Hallo Oliver", told='marked "Hallo Oliver"')
    assert "marked already" in do("mark", text="Hallo Oliver")
    assert not do("click", button("Fett (Strg+B)"), told="the marked words are bold now")
    assert not do("mark", text="Hallo Oliver", told='marked "Hallo Oliver"')
    assert "take it back" in do("click", button("Fett (Strg+B)"))
    assert not do("click", button("Kursiv (Strg+I)"), told="the marked words are bold, italic now")      # another look is fine
    assert not do("mark", text="Ruth", told='marked "Ruth"') and not do("click", button("Fett (Strg+B)"), told="the marked words are bold now")       # so are other words


def test_taking_it_back_is_fine_when_that_is_the_task():
    r = pc_rounds.Rounds("mach das nicht mehr fett", view())
    r.went(step("mark", text="Hallo"), None, 'marked "Hallo"')
    r.went(step("press", text="ctrl+b"), None, "the marked words are bold now")
    assert not r.again(step("press", text="ctrl+b"), None, [])


def test_words_that_are_not_there_are_not_looked_for_again_and_the_next_place_is():
    r = pc_rounds.Rounds("mach x fett", view())
    r.went(step("mark", text="Hallo Ovliver"), None, 'failed: "Hallo Ovliver" does not stand there.')
    assert "exactly" in r.again(step("mark", text="Hallo Ovliver"), None, [])
    r.went(step("mark", text="Dienstag"), None, 'marked "Dienstag" (place 1 of 2; mark it again for the next one)')
    assert not r.again(step("mark", text="Dienstag"), None, [])


def flips(name):
    def click(d):
        part = next(p for p in d.parts if p["name"] == name)
        part["value"] = "" if part["value"] else "auf"
    return click


def test_the_whole_loop_ends_and_says_so():
    """Three switches by turns: never the same step on the same screen twice in a row, and never anything new."""
    names = ["Ansicht", "Filter", "Anordnung"]
    desk = Desk([("button", n, "") for n in names], clicks={n: flips(n) for n in names})
    m = Model([step("click", 1 + i % 3) for i in range(60)], said="Hier ist kein Weg dahin.")
    c = client(m, desk)
    text, _ = run(c, "Stell das um")
    assert c.outcome == "gave up" and "kein Weg" in text and len(desk.did) <= 3 + 3 + pc_rounds.END
    assert any("that is a circle" in a for a in m.asked)


def test_a_circle_around_a_finished_task_is_done():
    names = ["Ansicht", "Filter", "Anordnung"]
    desk = Desk([("button", n, "") for n in names], clicks={n: flips(n) for n in names}, text="Dunkles Design ist an")
    c = client(Model([step("click", 1 + i % 3) for i in range(60)], [yes("Dunkles Design ist an", "Das dunkle Design ist an.")]), desk)
    text, _ = run(c, "Mach das dunkle Design an")
    assert c.outcome == "done" and text == "Das dunkle Design ist an."


@pytest.mark.parametrize("name, once", [("Fett (Strg+B)", True), ("Aufzählungsliste", True), ("Mehr", False)])
def test_a_plan_does_not_press_bold_twice(name, once):
    v = pc_agent.View(items=[pc_agent.Item(1, "button", name, []), pc_agent.Item(2, "button", "Weiter", [])])
    c = client(Model([]), Desk([]))
    again = {**step("click", 1), "then": []}
    planned = c._planned({**step("click", 1), "then": [dict(again), dict(again)]}, v, "mach das")
    assert len(planned) == (0 if once else 2)


MARKED = [("mark", 'marked "Webseiten"', "marked")]


@pytest.mark.parametrize("goal, looks, left", [
    ("Mach die Überschrift fett und größer und die Punkte als Aufzählung", 'bullet list: "Fragen"', ["fett", "größer"]),
    ("Mach die Überschrift fett und größer und die Punkte als Aufzählung", 'bold, larger: "Neu"; bullet list: "Fragen"', []),
    ("Mach das Wort Webseiten rot", 'bold: "Webseiten ist red"', ["rot"]),         # what the words say is no colour
    ("Mach das Wort Webseiten rot", 'red: "Webseiten"', []),
    ("Make the title bold", 'heading: "News"', []),
    ("Mach die Überschrift nicht mehr fett", "", []), ("Entferne die rote Farbe", "", []),
    ("Schreib: \u201eDas ist fett gedruckt\u201c", "", []),
    ("Markiere den Satz mit dem Termin", "", [])])
def test_the_program_looks_itself_whether_the_words_are_dressed(goal, looks, left):
    v = view()
    v.items[0].state[1:] = [LOOK + looks] * bool(looks)
    assert pc_rounds.unstyled(goal, v, MARKED) == left
    assert pc_rounds.unstyled(goal, v, []) == []                # nothing was marked: the task is another one


def test_done_is_not_taken_at_once_while_the_heading_is_plain(monkeypatch):
    monkeypatch.setattr(pc_rounds, "unstyled", lambda goal, view, steps: ["fett"])
    c = client(Model([step("click", number=1), step("done", text="Fertig, fett"), step("done", text="Fertig, fett")], [yes("Fertig, fett")]), Desk([("button", "Fett", "")], text="Fertig, fett"))
    run(c, "Mach die Überschrift fett")
    told = [s for s in c.steps if s[0] == "done" and "no word in the text looks like that" in s[2]]
    assert len(told) == 1 and c.outcome == "done"               # said once; who says it again may be right
