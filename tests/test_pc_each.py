"""The same thing for many entries: the program keeps the list, learns the steps with the first one and repeats them (pc_each.py)."""
from types import SimpleNamespace as NS

import pc_each
import pytest
import reckon
from pc_agent import Item, View

GOAL = "Setz bei allen Kunden aus Bremen das Zahlungsziel auf 30 Tage und speichere jeden einzeln."
PEOPLE = [("Ahlers KG", "Verden"), ("Behrens", "Bremen"), ("Cordes", "Kiel"), ("Evers", "Bremen"), ("Flat 30", "Bremen"), ("Voss", "Bremen")]


@pytest.mark.parametrize("goal, yes", [(GOAL, True), ("Hak alle Aufgaben von Anna ab", True), ("Archive every mail from Tom", True), ("Lösch jede Rechnung", True), ("Setz es bei Cordes auf 7 Tage", False),
                                       ("Mach alles aus", False), ("Erinnere mich alle 3 Tage", False), ("Zeig mir das alle paar Minuten", False), ("Mach das jeden Tag", False)])
def test_which_tasks_are_about_many(goal, yes):
    assert pc_each.meant(goal) is yes


class App:
    """A list on the left, a form on the right, each one saved by itself. forgets: it does not keep what was saved."""
    def __init__(self, people=PEOPLE, forgets=False, terms=None):
        self.terms = {n: "14" for n, _ in people} | (terms or {})
        self.people, self.forgets, self.on, self.field, self.saved = people, forgets, None, "", []
        self.late, self.slow, self.old = 0, False, ("", "")

    def view(self):
        name, field = self.old if self.late else (self.on or "", self.field)
        rows = [Item(i, "option", f"{n} · {o}", ["selected"] if n == self.on else []) for i, (n, o) in enumerate(self.people, 1)]
        form = [Item(90, "field", "Zahlungsziel", [f'holds "{field}"'] if field else ["empty"], ref=NS(value=field)), Item(92, "field", "Name", [f'holds "{name}"'], ref=NS(value=name)), Item(91, "button", "Speichern", [])]
        return View("page", "Chrome", "Kunden", 1, "https://buch.example/kunden", items=rows + form, lines=["Kunden", *(f"- {n} · {o}" for n, o in self.people), f"Auf: {self.on}", "Zahlungsziel"])

    def do(self, step):
        view = self.view()
        item = view.item(step["number"]) if step["number"] else None
        if item is not None and item.role == "option":
            self.old, self.late = (self.on, self.field), 2 if self.slow and self.on else 0
            self.on = item.name.split(" · ")[0]
            self.field = self.terms[self.on]
        elif item is not None and item.name == "Zahlungsziel":
            self.field = step["text"]
        elif item is not None and item.name == "Speichern":
            self.saved.append(self.on)
            if not self.forgets:
                self.terms[self.on] = self.field
        return view, item, self.view()


def each_for(app, goal=GOAL, where=("Ort", "is", "Bremen")):
    def ask(messages, schema, max_tokens=0):
        return {"do": "count", "calculation": "", "column": "", "where": [dict(column=where[0], how=where[1], value=where[2])], "unit": "", "missing": ""}

    def holds(view, item, text):
        return item is not None and app.field == text
    def has_it(item, text):
        return getattr(item.ref, "value", "") == text
    agent = NS(_has_it=has_it, _wait=lambda f, *a: f(*a), _page_text=lambda: "\n".join(app.view().lines), _ask_model=ask, _check=lambda: None, _pause=lambda s: app.late and setattr(app, "late", app.late - 1), _holds=holds)
    return pc_each.Each(agent, goal)


def step(action, number, text=""):
    return {"action": action, "number": number, "text": text, "enter": False}


def by_the_model(each, app, *steps):
    for s in steps:
        view, item, after = app.do(s)
        each.went(s, item, view, after, "")


def go_on(each, app, most=200):
    """What the working loop does: the program's steps, one after the other."""
    n = 0
    while (s := each.next(app.view())) is not None and n < most:
        n += 1
        view = app.view()
        item = view.item(s["number"]) if s["number"] else None
        if s["action"] == "wait":
            each.went(s, None, view, app.view(), "")
            continue
        assert not app.late or item is None or item.role == "option", "it wrote into the form of the one before"
        if s["action"] == "type" and app.field == s["text"]:
            each.went(s, item, view, view, held=True)
            continue
        before = (app.on, app.field, dict(app.terms))
        view, item, after = app.do(s)
        each.went(s, item, view, after, "", same=before == (app.on, app.field, dict(app.terms)))
    return n


def test_the_first_one_is_the_recipe_and_the_program_does_the_others():
    app = App(terms={"Voss": "30"})
    each = each_for(app)
    told = each.begin(app.view())
    assert "4 of them: Behrens; Evers; Flat 30; Voss" in told and not each.running
    by_the_model(each, app, step("click", 2), step("type", 90, "30"), step("click", 91))
    assert each.closes(app.view()) == "" and each.running
    go_on(each, app)
    assert app.terms == {"Ahlers KG": "14", "Cordes": "14", "Behrens": "30", "Evers": "30", "Flat 30": "30", "Voss": "30"}
    assert each.is_all() and [each.name(e) for e in each.did] == ["Behrens", "Evers", "Flat 30"] and [each.name(e) for e in each.had] == ["Voss"]
    assert "3" in each.over() and "Voss" in each.over()


def test_a_form_that_still_shows_the_one_before_is_waited_for():
    app = App()
    app.slow = True                             # the window draws the next customer a moment later
    each = each_for(app)
    each.begin(app.view())
    by_the_model(each, app, step("click", 2), step("type", 90, "30"), step("click", 91))
    each.closes(app.view())
    go_on(each, app)
    assert [n for n, t in app.terms.items() if t == "30"] == ["Behrens", "Evers", "Flat 30", "Voss"] and not each.had and each.is_all()


def test_nothing_is_repeated_before_something_was_changed_and_saved():
    app = App()
    each = each_for(app)
    each.begin(app.view())
    by_the_model(each, app, step("click", 2), step("click", 91))
    assert "Nothing was changed" in each.closes(app.view()) and not each.running            # (it had only opened and saved it)
    by_the_model(each, app, step("type", 90, "30"))
    each.recipe = [s for s in each.recipe if s["name"] != "Speichern"]
    assert "not kept yet" in each.closes(app.view()) and not each.running


def test_a_change_that_is_not_kept_is_not_done_to_all_of_them():
    app = App(forgets=True)
    each = each_for(app)
    each.begin(app.view())
    by_the_model(each, app, step("click", 2), step("type", 90, "30"), step("click", 91))
    assert each.closes(app.view()) == ""
    go_on(each, app)
    assert app.saved == ["Behrens"] and not each.is_all() and "It was not kept" in each.gives_back()[1]


def test_what_was_not_said_is_not_repeated():
    app = App()
    each = each_for(app)
    each.begin(app.view())
    by_the_model(each, app, step("click", 2), step("type", 90, "45"), step("click", 91))
    assert each.closes(app.view()) is None and each.given_back and not each.running


def test_the_next_one_or_a_button_nobody_spoke_of_hands_over_to_the_program():
    app = App()
    each = each_for(app)
    each.begin(app.view())
    by_the_model(each, app, step("click", 2), step("type", 90, "30"))
    assert not each.strays(step("click", 91), app.view().item(91))              # saving belongs to it
    by_the_model(each, app, step("click", 91))
    assert each.strays(step("click", 4), app.view().item(4))                    # the model wants to go on with the next one
    assert not each.strays(step("click", 1), app.view().item(1))


def test_an_entry_that_does_not_work_is_told():
    app = App()
    each = each_for(app)
    each.begin(app.view())
    by_the_model(each, app, step("click", 2), step("type", 90, "30"), step("click", 91))
    each.closes(app.view())
    app.people = [p for p in PEOPLE if p[0] != "Evers"]                         # gone meanwhile
    go_on(each, app)
    history, note = each.gives_back()
    assert not each.is_all() and "Evers" in history and "Evers" in note and app.terms["Voss"] == "30"


def test_a_row_that_says_so_by_now_is_the_same_row():
    each = each_for(App())
    each.did = ["Flat 1 | Bremen | 14 Tage", "Fenster putzen Jens Archivieren"]
    each.goal = "Setz alle auf 30 Tage und archiviere sie"
    assert each._handled("Flat 1 | Bremen | 30 Tage") and each._handled("Fenster putzen Jens Archiviert")
    assert not each._handled("Flat 30 | Bremen | 14 Tage") and not each._handled("Flat 1 | Ulm | 14 Tage")


class Pages(App):
    """Boxes to tick on several pages, with "Next" and "Back". more: a button that loads more below instead. stuck: the button does nothing."""
    def __init__(self, people, size=4, more=False, stuck=False, back=True):
        super().__init__(people)
        self.size, self.more, self.stuck, self.back, self.page, self.ticked = size, more, stuck, back, 0, []

    def shown(self):
        return list(enumerate(self.people))[0 if self.more else self.page * self.size:(self.page + 1) * self.size]

    def view(self):
        end = (self.page + 1) * self.size >= len(self.people)
        items = [Item(i + 1, "checkbox", n, ["checked"] if i in self.ticked else ["not checked"], group=f"{n} {o}") for i, (n, o) in self.shown()]
        if self.more:
            items += [] if end else [Item(90, "button", "Mehr anzeigen", [])]
        else:
            items += ([Item(89, "button", "‹ Zurück", ["disabled"] if not self.page else [])] if self.back else []) + [Item(90, "button", "Weiter ›", ["disabled"] if end else [])]
        return View("page", "Chrome", "Aufgaben", 1, "https://buch.example/aufgaben", items=items, lines=["Aufgaben", "| Aufgabe | Ort", *(f"| {n} | {o}" for _, (n, o) in self.shown()), "Weiter ›"])

    def do(self, step):
        view = self.view()
        item = view.item(step["number"]) if step["number"] else None
        if item is not None and item.number == 90:
            self.page += not self.stuck
        elif item is not None and item.role == "checkbox":
            self.ticked.append(item.number - 1)
        return view, item, self.view()


JOBS = [("Heizung", "Bremen"), ("Post", "Kiel"), ("Reifen", "Bremen"), ("Fenster", "Bremen"), ("Post", "Kiel"), ("Lager", "Ulm"), ("Blumen", "Kiel"), ("Kasse", "Ulm"), ("Heizung", "Bremen"), ("Auto", "Bremen"), ("Müll", "Kiel")]


def ticks(app):
    each = each_for(app, "Hak alle Aufgaben aus Bremen ab")
    assert "3 of them" in each.begin(app.view())
    by_the_model(each, app, step("click", 1))
    assert each.closes(app.view()) == ""
    go_on(each, app)
    return each


@pytest.mark.parametrize("more", [False, True])
def test_the_program_turns_the_pages_of_the_list(more):
    """One page has none of them, and "Heizung" is there twice, on two pages: both are ticked."""
    app = Pages([*JOBS[:8], ("Heizung 2" if more else "Heizung", "Bremen"), *JOBS[9:]], more=more)
    each = ticks(app)
    assert sorted(app.ticked) == [0, 2, 3, 8, 9] and each.is_all() and "5" in each.over()


def test_a_next_page_that_does_not_come_is_told():
    app = Pages(JOBS, stuck=True)
    each = ticks(app)
    assert sorted(app.ticked) == [0, 2, 3] and not each.is_all() and "on this page of the list" in each.gives_back()[0]


def test_the_next_of_a_form_is_not_the_next_page():
    app = Pages(JOBS[:4] + [("x", "Bremen")] * 4, back=False)
    each = ticks(app)
    assert app.page == 0 and sorted(app.ticked) == [0, 2, 3]
