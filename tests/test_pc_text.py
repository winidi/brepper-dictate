"""Changing words in a text that stands there already (pc_text.py)."""
import contextlib
from types import SimpleNamespace as NS

import pytest

import doer
import pc_agent
import pc_text
import screen_hand
from pc_text import parse, places, wanted

NOTE = "Einkauf: Milch Brot und Eier"


def test_the_form():
    assert parse("und Eier => ") == ("und Eier", "", False) and parse('"Eier" -> "Käse"') == ("Eier", "Käse", False)
    assert parse("all: Montag => Dienstag") == ("Montag", "Dienstag", True)
    assert parse("Eier") is None and parse(" => Käse") is None


@pytest.mark.parametrize("value, old, new, after", [
    (NOTE, "und Eier", "", "Einkauf: Milch Brot"), (NOTE, "Eier", "Käse", "Einkauf: Milch Brot und Käse"), (NOTE, "Milch", "", "Einkauf: Brot und Eier"),
    (NOTE, "Einkauf:", "", "Milch Brot und Eier"), ("Brot\nEier\nMilch", "Eier", "", "Brot\nMilch"), ("Brot\nEier", "Eier", "", "Brot"), ("Eier", "Eier", "", ""),
    ("Eier\nMilch", "Eier", "", "Milch"), ("Rad und Radio", "Rad", "Bus", "Bus und Radio"), ("Milch, Brot, Eier.", ", Eier", "", "Milch, Brot."),
    ("Am Montag\nkommen alle", "Montag kommen", "Dienstag kommt", "Am Dienstag kommt alle"), ("a b c", "a", "", "b c"),
    (NOTE, "Eier", "", "Einkauf: Milch Brot"), ("Milch, Brot, Eier", "Eier", "", "Milch, Brot"), ("Eier und Milch", "Eier", "", "Milch"), ("Kauf: Eier, Milch", "Eier", "", "Kauf: Milch"),
    ("Milch, Eier und Brot", "Eier", "", "Milch und Brot"), ("Milch und Eier.\nBrot", "Eier", "", "Milch.\nBrot")])
def test_what_stands_there_afterwards(value, old, new, after):
    whole, passage, piece = wanted(value, old, new)
    assert whole == after and passage == passage.strip() and passage
    assert after in [value[:a] + piece + value[b:] for a, b in places(value, passage)]


def test_an_order_about_the_text_is_not_written_into_it():
    def why(text, goal):
        return pc_text.impossible(dict(action="change", number=1, text=text), pc_agent.Item(1, "field", "Text"), pc_agent.View(), goal)
    assert "taken out" in why("Eier => Eier doch nicht", "Die Eier doch nicht. Und wieder speichern.")
    assert not why("und Eier => ", "Die Eier doch nicht") and not why("Eier => Käse", "Doch keine Eier, lieber Käse")
    assert not why("Anna => Anna kommt doch nicht", "Schreib bei Anna: kommt doch nicht")
    assert why("Eier", "Die Eier weg")


def test_several_places():
    with pytest.raises(ValueError, match="2 times"):
        wanted("Montag und Montag", "Montag", "Dienstag")
    assert wanted("Montag und Montag früh", "Montag", "Dienstag", True)[0] == "Dienstag und Dienstag früh"
    assert wanted("am Rad, am Rad, am Ort", "am Rad,", "", True)[0] == "am Ort"
    with pytest.raises(ValueError, match="does not stand"):
        wanted(NOTE, "Käse", "")
    assert places("Radio Rad", "rad") == [(6, 9)]


# ---- in a window: marked, typed over, looked at, and taken back when it went another way

class Paper:
    """A document that keeps every state it was in. how: what it makes of typing."""

    def __init__(self, text, how="right", settable=True):
        self.was, self.how, self.settable, self.marked, self.did = [text], how, settable, None, []

    def turn(self):
        return contextlib.nullcontext()

    def holds(self, ref):
        return self.was[-1]

    def mark(self, ref, words, w):
        self.marked = self.was[-1].index(words), len(words)
        return "marked"

    def type_text(self, text, w):
        self.did.append(text)
        a, n = self.marked
        now = self.was[-1]
        self.was.append(now[:a] + text + now[a + n:] if self.how == "right" else now + text)
        return True

    def press(self, keys, w):
        self.did.append(keys)
        if keys == "ctrl+z":
            if len(self.was) > 1 and self.how != "no undo":
                self.was.pop()
            return True
        return self.type_text("", w)

    def act(self, ref, action, text):
        if not self.settable:
            return "type"
        self.was.append(text)
        return "value"


def change(paper, text):
    c = NS(desk=paper, _go_on=lambda: None, _own_words=lambda t: None, _spoilt="")
    item = pc_agent.Item(1, "field", "Text-Editor", ref=object())
    return pc_text.change(c, item, dict(action="change", number=1, text=text), pc_agent.View(kind="window")), c


def test_words_are_taken_out_and_nothing_else():
    paper = Paper(NOTE)
    how, _ = change(paper, "und Eier => ")
    assert paper.was[-1] == "Einkauf: Milch Brot" and how.startswith("changed; the text reads")


def test_a_program_that_only_adds_gets_the_whole_text():
    paper = Paper(NOTE, how="adds")
    how, _ = change(paper, "und Eier => ")
    assert how.startswith("changed") and paper.was[-1] == "Einkauf: Milch Brot"


def test_what_went_another_way_is_taken_back():
    paper = Paper(NOTE, how="adds", settable=False)
    how, c = change(paper, "Eier => Käse")
    assert how.startswith("failed") and "what it was before" in how and paper.was == [NOTE] and not c._spoilt
    paper = Paper(NOTE, how="no undo", settable=False)
    how, c = change(paper, "Eier => Käse")
    assert "tell the person" in how and c._spoilt


def test_words_that_are_not_there_change_nothing():
    paper = Paper(NOTE)
    assert change(paper, "Käse => ")[0].startswith("failed") and paper.did == [] and paper.was == [NOTE]


# ---- the hand: a field is read after it was filled

class Field:
    """A hand whose one field adds what is typed to what it holds."""
    pointer_model = False

    def __init__(self, text, adds=True):
        self.was, self.adds, self.fills = [text], adds, 0

    def call(self, op, wait=0, **args):
        if op == "keys" and args["keys"] == ["ctrl", "z"] and len(self.was) > 1:
            self.was.pop()
        return {"frame": {"jpeg": "abc"}, "ring": {"jpeg": "abc"}, "controls": {"lines": [f'[1] field "Text" (holds "{self.was[-1]}")']}, "settle": {"changed": True},
                "holds": {"text": self.was[-1]}}.get(op, {"how": "done"})

    def type(self, text):
        self.fills += 1
        self.was.append(self.was[-1] + text if self.adds else text)


def fill(field, *steps):
    planner = NS(next=lambda *a, it=iter(steps), **k: next(it, ("give_up", {"reason": "Geht nicht."})))
    return doer.run("Die Eier doch nicht", planner, field, field.type, NS(is_set=lambda: False))


def test_a_fill_that_only_added_is_taken_back_and_not_done_again():
    field = Field(NOTE)
    out = fill(field, *[("fill", {"number": 1, "text": "Einkauf: Milch Brot"})] * 13)
    assert field.was == [NOTE] and field.fills == 1 and out.status == "stuck"
    field = Field("alt", adds=False)
    out = fill(field, ("fill", {"number": 1, "text": "neu"}))
    assert field.was[-1] == "neu" and "not done" not in out.steps[0]


@pytest.mark.parametrize("now, text, before, right", [
    ("Berlin", "Berlin", "Bonn", True), ("2026-12-24", "24.12.2026", "", True), ("0171 234 567", "0171234567", "", True), (None, "x", "y", True),
    ("BonnBerlin", "Berlin", "Bonn", False), ("EierEier", "Eier", "", False), ("Bonn", "Berlin", "Bonn", False), ("Berlin, Deutschland", "Berlin", "", False),
    ("", "", "alt", True), ("alt", "", "alt", False)])
def test_did_the_field_take_it(now, text, before, right):
    assert doer.took(now, text, before) is right


def test_a_circle_has_equal_sides():
    assert doer.evenly({"shape": "circle"}, "") == "square" and doer.evenly({}, "Zeichne einen Kreis") == "square"
    assert doer.evenly({"say": "Rechteck zeichnen"}, "Mal einen Kreis und ein Rechteck") == "" and doer.evenly({}, "Zieh eine waagerechte Linie") == "line"
    assert screen_hand.evened((100, 100), (800, 400), "square") == (400, 400) and screen_hand.evened((800, 400), (100, 100), "square") == (500, 100)
    assert screen_hand.evened((0, 0), (500, 40), "line") == (500, 0) and screen_hand.evened((0, 0), (300, 200), "line") == (300, 200)


def test_an_order_to_draw_is_no_point():
    for words in ("Drag on the white canvas from the top left to the bottom right", "Draw a circle on the canvas"):
        assert doer.DRAWS.match(words), words
    for words in ('Drag the card "Login" onto the column "Done"', "Click the drawing tool", "Drag the slider to the right"):
        assert not doer.DRAWS.match(words), words


def test_clicks_that_change_nothing_end_soon():
    class Dead(Field):
        def call(self, op, wait=0, **args):
            self.fills += op == "click_share"
            return {"settle": {"changed": False}, "controls": {}}.get(op) or super().call(op, wait, **args) if op != "controls" else {}
    hand, names = Dead(""), iter("abcdefghijklmnopqrstuvwxyz")
    planner = NS(next=lambda *a, **k: ("point", {"instruction": f"Click the empty canvas area {next(names)}", "say": "In die Fläche klicken"}),
                 locate=lambda target, frame: (0.5, 0.5), confirm=lambda target, jpeg: False)
    out = doer.run("Schreib etwas", planner, hand, hand.type, NS(is_set=lambda: False))
    assert out.status == "stuck" and hand.fills == 2, out.steps
    assert "In die Fläche klicken" in out.summary


@pytest.mark.parametrize("old, new, after", [
    ("und Eier", "und", "Einkauf: Milch Brot"),
    ("Brot und Eier", "Brot", "Einkauf: Milch Brot"),
    ("Milch Brot", "Brot", "Einkauf: Brot und Eier"),
    ("Milch Brot", "Milch Käse", "Einkauf: Milch Käse und Eier"),
])
def test_words_named_on_both_sides_only_say_where(old, new, after):
    assert pc_text.wanted("Einkauf: Milch Brot und Eier", old, new)[0] == after


@pytest.mark.parametrize("text, each", [
    ("42 Platten => 24 Platten; Donnerstag => Dienstag; Straße 21 => Straße 12", ["42 Platten => 24 Platten", "Donnerstag => Dienstag", "Straße 21 => Straße 12"]),
    ("Montag => Dienstag\n8 Uhr => 9 Uhr\n", ["Montag => Dienstag", "8 Uhr => 9 Uhr"]),
    ("Montag => Dienstag", []), ("und Eier => ", []), ("Hallo; bis dann => Hallo; bis bald", []),
    ("a => b c => d", None), ("a => b; c; d => e", None)])
def test_several_changes_in_one_step_are_told_apart(text, each):
    assert pc_text.several(text) == each


@pytest.mark.parametrize("words, shape", [
    ("Mal einen roten Kreis.", "kreis"), ("Zeichne ein Rechteck", "rechteck"), ("Draw two circles and a square", ""), ("Schieb die Karte Kreis nach rechts", "")])
def test_one_shape_and_no_more(words, shape):
    assert doer.one_shape(words) == shape


@pytest.mark.parametrize("words, more", [
    ("Ziehe auf der Zeichenfläche von links oben nach rechts unten, um einen Kreis zu zeichnen.", False), ("Zieh nach rechts unten, um einen Kreis zu zeichnen, und lass dann die Maustaste los.", False),
    ("Zeichne einen Kreis und färbe ihn blau", True), ("Zeichne zwei Kreise", True)])
def test_is_the_one_shape_all_there_is_to_do(words, more):
    assert bool(doer.AND.search(words)) is more


def test_an_order_to_draw_given_to_point_becomes_a_stroke_on_the_canvas():
    asked_, paper = [], NS(box=lambda target, jpeg: asked_.append(target) or (0.1, 0.2, 0.9, 0.8))
    stroke = lambda words, goal="Mal einen Kreis": doer.as_stroke(words, goal, paper, "")
    assert stroke("Drag from the top left to the bottom right of the canvas to draw a circle.") == [[0.34, 0.35], [0.66, 0.65]]
    assert stroke("Ziehe langsam auf der Leinwand nach unten rechts, um den Kreis zu zeichnen.") and stroke("Draw a line on the canvas", "Zieh eine Linie")[0][1] == 0.5
    assert stroke("Click the Oval switch.") == [] and stroke('Drag the card "Login" onto the column "Done"') == []
    assert doer.as_stroke("Draw a circle on the canvas", "Mal einen Kreis", NS(box=lambda *a: None), "") == []


def test_the_drawn_shape_ends_the_task_of_the_hand():
    class Paper(Field):
        strokes = 0

        def call(self, op, wait=0, **args):
            if op == "drag":
                self.strokes += 1
                return {"how": "dragged"}
            return {"settle": {"changed": True}, "controls": {}}.get(op) or super().call(op, wait, **args) if op != "controls" else {}
    hand = Paper("")
    planner = NS(next=lambda *a, **k: ("point", {"instruction": "Drag from the top left to the bottom right of the canvas to draw a circle."}),
                 box=lambda *a: (0.0, 0.2, 1.0, 1.0), reached=lambda goal, history, frame: "Der Kreis ist da.", locate=lambda *a: None, confirm=lambda *a: True)
    out = doer.run("Ziehe auf der Leinwand, um einen Kreis zu zeichnen", planner, hand, hand.type, NS(is_set=lambda: False))
    assert (out.status, out.sure, hand.strokes) == ("done", True, 1), out.steps


def test_a_change_that_changes_nothing_leads_to_saving():
    def why(text, *names):
        items = [pc_agent.Item(1, "field", "Beginn")] + [pc_agent.Item(n, "button", name) for n, name in enumerate(names, 2)]
        return pc_text.impossible(dict(action="change", number=1, text=text), items[0], pc_agent.View(items=items), "Nee, lieber um vier")
    assert 'click [3] button "Speichern"' in why("16:00 => 16:00", "Abbrechen", "Speichern")
    assert "say done" in why("16:00 => 16:00", "Abbrechen") and "say done" in why("a => a\nb => b", "Jetzt kaufen")
    assert not why("15:00 => 16:00", "Speichern") and not why("a => a\nb => c", "Speichern")


# ---- a letter of LibreOffice: its text can be read, and is no control

class Letter(Paper):
    def __init__(self, text, how="right"):
        super().__init__(text, how)

    def text_of(self, w):
        return self.was[-1]

    def turn(self):
        return contextlib.nullcontext()

    def mark(self, ref, words, w):
        self.marked = words

    def type_text(self, text, w):
        self.did.append(text)
        got = {"right": text, "corrects": text.replace("gilt", "Gilt")}[self.how]
        self.was.append(self.was[-1].replace(self.marked, got, 1) if self.marked else self.was[-1].replace("|", got))
        self.marked = None
        return True

    def press(self, keys, w):
        self.did.append(keys)
        if keys == "ctrl+z" and len(self.was) > 1:
            self.was.pop()
        elif keys == "delete":
            self.was.append(self.was[-1].replace(self.marked, "", 1))
        elif keys == "enter":
            self.was.append(self.was[-1].replace("Euro.", "Euro.\n|", 1))
        return True


OFFER = "Der Preis beträgt 3.900 Euro.\nMit freundlichen Grüßen"


def in_letter(desk, text):
    client = NS(desk=desk, _go_on=lambda: None, _own_words=lambda t: None, _spoilt="")
    view = pc_agent.View(window="Brief", letter=True)
    assert pc_text.impossible(dict(action="change", number=0, text=text), None, view) == ""
    return pc_text.change(client, None, dict(text=text), view)


def test_in_a_letter_words_are_marked_and_typed_over():
    desk = Letter(OFFER)
    assert in_letter(desk, "3.900 => 4.200").startswith("changed") and desk.was[-1] == OFFER.replace("3.900", "4.200")
    desk = Letter(OFFER)
    assert in_letter(desk, "Der Preis beträgt 3.900 Euro. => Der Preis beträgt 3.900 Euro.\nEs gilt bis Januar.").startswith("changed")
    assert desk.was[-1] == "Der Preis beträgt 3.900 Euro.\nEs gilt bis Januar.\nMit freundlichen Grüßen"


def test_in_a_letter_nothing_is_touched_when_the_place_is_not_clear():
    desk = Letter("Frau Müller und Familie Müller")
    assert "stands there 2 times" in in_letter(desk, "Müller => Schneider") and desk.did == [] and desk.marked is None
    assert "does not stand there" in in_letter(desk, "Meier => Schneider") and desk.did == []


def test_a_sentence_goes_with_its_full_stop():
    text = "Gern bauen wir. Der Termin passt uns gut. Bis bald.\nGruß"
    assert wanted(text, "Der Termin passt uns gut.", ".")[0] == wanted(text, "Der Termin passt uns gut.", "")[0] == "Gern bauen wir. Bis bald.\nGruß"
    assert wanted("Er kommt, wenn es passt.", ", wenn es passt.", ".")[0] == "Er kommt."
    desk = Letter(text)
    assert in_letter(desk, "Der Termin passt uns gut. => .").startswith("changed") and desk.was[-1] == "Gern bauen wir. Bis bald.\nGruß"


def test_in_a_letter_what_went_another_way_is_taken_back():
    desk = Letter(OFFER, "corrects")
    assert "taken back" in in_letter(desk, "3.900 Euro => 3.900 Euro, das gilt")
    assert desk.was == [OFFER] and desk.did[-1] == "ctrl+z"
