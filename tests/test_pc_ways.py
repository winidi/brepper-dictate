"""Ways that worked are kept, given as advice, and hold nothing of the person."""
import re
import json
import sqlite3

import pytest

import pc_agent
import pc_ways
from test_pc_agent import Desk, Model, Site, client, run, step, yes

MORE = [("click", "button", "Mehr"), ("click", "tab", "Benachrichtigungen"), ("click", "switch", "Newsletter")]


@pytest.fixture(autouse=True)
def file(tmp_path, monkeypatch):
    monkeypatch.setattr(pc_ways, "path", lambda: tmp_path / "ways" / "pc_ways.db")
    monkeypatch.setattr(pc_agent, "SETTLE_S", (0.0, 0.3))
    return tmp_path / "ways" / "pc_ways.db"


def ways(goal, steps=MORE, typed=(), place="shop.example"):
    return pc_ways.keep(place, goal, [pc_ways.step_of(*s, goal=goal) if len(s) < 4 else pc_ways.step_of(*s[:3], goal, s[3]) for s in steps], typed)


def test_the_next_task_like_it_is_told_the_way(file):
    assert not pc_ways.listed() and pc_ways.ask("shop.example", "Schalte den Newsletter aus") == (0, "") and not file.exists()
    assert ways("Schalte die Benachrichtigungen vom Newsletter aus")
    id_, way = pc_ways.ask("shop.example", "Schalt die Benachrichtigungen vom Newsletter an und dann aus")
    assert id_ and way == 'click button "Mehr" → click the tab the task names → click the switch the task names'
    assert pc_ways.ask("other.example", "Schalte die Benachrichtigungen vom Newsletter aus") == (0, "")
    for other in ("Leg das blaue Fahrrad in den Warenkorb", "Schalte den dunklen Modus aus", "Mach die Werbung aus"):
        assert pc_ways.ask("shop.example", other) == (0, "")
    assert pc_ways.listed()[0]["words"] == ["aus", "schal"] and pc_ways.listed()[0]["others"] == 2


def test_a_search_for_something_else_is_a_task_like_it():
    assert ways("Such im Menü nach Lampen und sortier nach Preis", [("click", "button", "Menü"), ("type", "field", "Suche", True), ("choose", "dropdown", "Sortieren")], ["Lampen"])
    assert pc_ways.ask("shop.example", "Such im Menü Gartenstühle und sortier sie nach dem Preis")[1] == \
        'click button "Menü" → type into field "Suche" and press Enter → choose in dropdown "Sortieren"'


def test_nothing_that_was_typed_or_names_somebody_is_kept(file):
    steps = [("click", "button", "Neu"), ("type", "field", "Nachricht an Gertrud Maier"), ("type", "field", "Betreff"), ("click", "listitem", "Gertrud Maier"),
             ("click", "button", "Senden")]
    assert ways("Schreib Gertrud Maier eine Nachricht, dass ich 20 Minuten später komme", steps, ["Ich komme 20 Minuten später", "Verspätung"])
    raw = re.sub(rb"#[0-9a-f]{8}", b"#", b"".join(p.read_bytes() for p in file.parent.iterdir()))    # (a fingerprint with a "20" in it is chance)
    for private in ("Gertrud", "Maier", "gertrud", "maier", "gertru", "Minuten", "20", "später", "Verspätung"):
        assert private.encode() not in raw
    assert pc_ways.listed()[0]["way"] == ['click button "Neu"', "type into the field the task names", 'type into field "Betreff"',
                                          "click the listitem the task names", 'click button "Senden"']


@pytest.mark.parametrize("theirs", [("click", "listitem", "Praxis Dr. Sommer"), ("click", "button", "Rechnung 4711"), ("click", "link", "x@example.org"),
                                    ("click", "link", "Bürgermeister tritt nach langem Streit zurück"), ("press", "keys", "a")])
def test_a_way_with_something_of_theirs_in_it_is_not_kept(theirs):
    assert not ways("Öffne das Menü und such die Liste", [("click", "button", "Menü"), theirs])
    assert pc_ways.listed() == []


def test_a_shorter_way_takes_the_place_of_a_longer_one():
    goal = "Schalte den Newsletter aus"
    ways(goal, MORE)
    ways(goal, MORE[1:])
    ways(goal, MORE)
    (one,) = pc_ways.listed()
    assert len(one["way"]) == 2 and one["times"] == 2


def test_a_way_that_does_not_help_is_forgotten():
    goal = "Schalte den Newsletter aus"
    ways(goal)
    id_, _ = pc_ways.ask("shop.example", goal)
    pc_ways.helped(id_, False)
    pc_ways.helped(id_, True)
    pc_ways.helped(id_, False)
    assert pc_ways.ask("shop.example", goal)[0] == id_
    pc_ways.helped(id_, False)
    assert pc_ways.ask("shop.example", goal) == (0, "") and pc_ways.listed() == []


def test_the_person_can_erase_them(file):
    for place in ("a.example", "b.example", "c.example"):
        ways("Schalte den Newsletter aus", place=place)
    first = pc_ways.listed()[0]
    assert pc_ways.clear(first["id"]) == 1 and pc_ways.clear(place="a.example") == 1 and len(pc_ways.listed()) == 1
    assert pc_ways.clear() == 1 and pc_ways.listed() == []
    assert b"Mehr" not in b"".join(p.read_bytes() for p in file.parent.iterdir())


# ---------------------------------------------------------------- in the agent
class Shop(Site):
    """Two clicks to a switch, and a way that leads nowhere."""

    def __init__(self):
        super().__init__(("button", "Mehr"), ("button", "Hilfe"), url="https://www.shop.example/konto")
        self.on = self.done

    def done(self, op, a):
        name = self.parts[a["number"] - 1][1] if op == "click" else ""
        if name == "Mehr":
            self.parts = [("button", "Mehr"), ("button", "Hilfe"), ("tab", "Nachrichten")]
        elif name == "Nachrichten":
            self.parts = [("button", "Mehr"), ("button", "Hilfe"), ("tab", "Nachrichten"), ("switch", "Newsletter", "checked")]
        elif name == "Newsletter":
            self.words = "Newsletter ist aus"
        elif name == "Hilfe":
            self.parts = [("button", "Mehr zur Hilfe"), ("button", "Schließen")]
        elif name == "Schließen":
            self.parts = [("button", "Mehr"), ("button", "Hilfe")]


GOAL = "Schalte den Newsletter aus"
WAY = [step("click", 2), step("click", 2), step("click", 1), step("click", 3), step("click", 4), step("done", text="Newsletter ist aus")]


def turn(checks, goal=GOAL, steps=WAY, desk=None, **cfg):
    m = Model([dict(s) for s in steps], checks)
    c = client(m, desk or Desk([], bridge=Shop()), **{"pc_learn": True, **cfg})
    run(c, goal, answer="once")
    return c, m


def test_a_task_that_was_proved_leaves_its_way_without_the_detour():
    c, m = turn([yes("Newsletter ist aus")])
    assert c.outcome == "done" and "done here before" not in "".join(m.asked)
    (one,) = pc_ways.listed()
    assert one["place"] == "shop.example" and one["way"] == ['click button "Mehr"', 'click tab "Nachrichten"', "click the switch the task names"]
    c, m = turn([yes("Newsletter ist aus")], "Schalt bitte den Newsletter aus")
    assert 'done here before this way: click button \'Mehr\'' in m.asked[0].replace('"', "'")


def test_without_a_proof_or_when_switched_off_nothing_is_kept():
    c, _ = turn([], steps=WAY + [step("done")] * 3)
    assert c.outcome == "unsure" and pc_ways.listed() == []
    c, _ = turn([yes("Newsletter ist aus")], pc_learn=False)
    assert c.outcome == "done" and pc_ways.listed() == []


def test_nothing_is_kept_of_a_place_it_keeps_out_of(file):
    turn([yes("Newsletter ist aus")], pc_never="shop.example")
    assert not file.exists()


def test_a_broken_file_does_not_stop_a_task(file):
    file.parent.mkdir(parents=True)
    file.write_bytes(b"no database at all" * 100)
    c, _ = turn([yes("Newsletter ist aus")])
    assert c.outcome == "done"


def test_a_way_that_did_not_help_counts_against_it():
    turn([yes("Newsletter ist aus")])
    for _ in range(2):
        c, _ = turn([], steps=[step("click", 1)] + [step("stop", 0, "Hier geht es nicht weiter.")] * 4)
        assert c.outcome == "gave up"
    assert pc_ways.listed() == []


@pytest.mark.parametrize("goal, private", [
    ("Notiz: Zahnarzt am Montag", True), ("Trag das Kennwort sommer2024 ein und speicher", True), ("Trag die IBAN aus dem Brief ein", True),
    ("Schalte unter Konto den Newsletter aus", False)])
def test_of_a_note_or_a_password_nothing_is_kept_not_even_a_fingerprint(goal, private):
    assert pc_agent._Trail(goal, True).on is not private


def test_what_was_typed_into_a_form_is_in_no_file(tmp_path):
    at = tmp_path / "ways.db"
    steps = [pc_ways.step_of("type", "field", "Name", "Trag Petra Lang ein"), pc_ways.step_of("click", "button", "Petra Lang speichern", "Trag Petra Lang ein"),
             pc_ways.step_of("click", "button", "Speichern", "Trag Petra Lang ein")]
    assert pc_ways.keep("example.org", "Trag bei Name Petra Lang ein und speicher das", steps, ["Petra Lang"], where=at)
    raw = at.read_bytes().lower()
    assert b"petra" not in raw and b"lang" not in raw and b"speichern" in raw


def test_the_person_sees_the_ways_and_can_have_them_forgotten(file):
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    import do_settings
    dlg = do_settings.WaysDialog()
    assert not dlg.empty.isHidden() and dlg.list.isHidden() and not dlg.all_btn.isEnabled()
    ways("Schalte den Newsletter aus")
    ways("Exportiere den Kalender", [("click", "button", "Datei"), ("click", "menuitem", "Exportieren")], place="kalender.exe")
    dlg.fill()
    texts = [dlg.list.item(i).text() for i in range(dlg.list.count())]
    assert len(texts) == 2 and any("Datei ›" in t and "kalender.exe" in t for t in texts) and dlg.empty.isHidden()
    dlg.list.setCurrentRow(0)
    dlg.one_btn.click()
    assert dlg.list.count() == 1 == len(pc_ways.listed())
    dlg.all_btn.click()
    assert not pc_ways.listed() and not dlg.empty.isHidden()
    app.processEvents()
