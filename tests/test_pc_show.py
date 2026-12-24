"""Showing instead of doing, with a scripted model, a made-up window and a board
that only remembers what it was told to mark: what counts as such a question,
what gets marked, how a lesson goes on, and that nothing is ever clicked."""
import json
import threading
from types import SimpleNamespace as NS

import pytest

import bot
import i18n
import pc_agent
import pc_show as ps

CFG = {"pc_ask": "risky", "pc_pictures": True, "recall_enabled": False}


# ---------------------------------------------------------------- what was said

@pytest.mark.parametrize("said, kind, sure", [
    ("Zeig mir, wo ich hier drucken kann.", "where", True), ("Zeig mal wo die Schriftgröße ist", "where", True), ("Kannst du mir zeigen, wo die Lautstärke ist?", "where", True),
    ("Zeig mir den Knopf zum Speichern", "where", True), ("Zeig mir die Taste für Prozent", "where", True), ("Zeig mir, wie ich das ausdrucke", "how", True), ("Welcher Knopf schickt das ab?", "where", True), ("Wo ist der Speichern-Knopf?", "where", True), ("Wo muss ich klicken?", "where", True),
    ("Wo kann ich den Dunkelmodus einschalten?", "where", True), ("Wo ist die Suche?", "where", False), ("Wo ist mein Handy?", "where", False),
    ("Zeig mir, wie ich den Dunkelmodus einschalte", "how", True), ("Zeig mir bitte mal, wie man hier eine Tabelle einfügt", "how", True), ("Wie schalte ich den Dunkelmodus ein?", "how", False),
    ("Wie mache ich Pfannkuchen?", "how", False), ("Was bedeuten diese Knöpfe?", "what", True), ("Wofür ist dieses Symbol?", "what", True), ("Erklär mir diese Symbole oben", "what", True),
    ("Male einen Kreis um den Preis", "draw", True), ("Kreis den Preis ein", "draw", True), ("Mal mir einen Pfeil auf den Warenkorb", "draw", True),
    ("Show me where I can change the language", "where", True), ("Where is the save button?", "where", True), ("Where is Berlin?", "where", False),
    ("Show me how to turn on dark mode", "how", True), ("How do I export this?", "how", False), ("What do these buttons do?", "what", True), ("Circle the price", "draw", True)])
def test_what_asks_to_be_shown(said, kind, sure):
    ask = ps.match(said)
    assert ask is not None and ask.kind == kind
    assert ask.sure or not sure                 # a maybe may be taken for certain only where the test says so
    if not sure and "export" not in said:
        assert not ask.sure


@pytest.mark.parametrize("said", [
    "Zeig mir den Ordner Downloads", "Zeig mir das Rezept", "Zeig mir die Einstellungen", "Zeig mir den Rechner", "Zeig mir meine letzten Fotos", "Zeig mir das Wetter in Münster",
    "Zeig mir Bilder von Katzen", "Zeig mir den Kasten Bier im Angebot", "Show me the Downloads folder", "Wo hab ich das gelesen?", "Wo habe ich gestern den Artikel über Bienen gesehen?", "Where did I read that?", "Zeig mir, wo ich das gelesen habe", "Show me where I read that", "Zeig mir, wo ich gestern den Film gesehen hab", "Öffne den Rechner",
    "Wie spät ist es?", "Wie alt ist Angela Merkel?", "Wie viele Tage hat der Mai?", "Was ist die Hauptstadt von Peru?", "Was steht hier?", "Male ein Haus", "Schreib Petra, wo wir uns treffen",
    "Mach es lauter", "", "   "])
def test_what_does_not(said):
    assert ps.match(said) is None and not ps.takes(said)


def test_words_that_only_mean_something_while_showing(monkeypatch):
    assert ps.match("Mach du das") is None and ps.match("Danke") is None
    monkeypatch.setattr(ps, "_last", {"goal": "Zeig mir, wie ich drucke", "at": ps.time.monotonic(), "client": None})
    for said in ("Mach du das", "mach du", "Mach das bitte für mich", "Ach, mach du das bitte", "You do it", "Kannst du das bitte machen?"):
        assert ps.match(said).kind == "do", said
    assert ps.match("Mach das Fenster zu") is None
    monkeypatch.setattr(ps, "_showing", lambda: True)
    assert ps.match("Danke").kind == ps.match("Nimm die Markierung weg").kind == "off"


def test_what_is_said_about_showing_opens_nothing(monkeypatch):
    import pc_commands
    monkeypatch.setattr(pc_commands, "run", lambda *a: pytest.fail("something was opened"))
    assert pc_agent.instant(CFG, None, "Zeig mir, wo ich die Lautstärke finde") is None


# ---------------------------------------------------------------- a made-up window, a scripted model, a board that remembers

def one(act, number=0, say="", place="", text=""):
    return {"thought": "", "act": act, "number": number, "place": place, "say": say, "text": text}


class Model:
    sees, model = None, "scripted"

    def __init__(self, *steps, kind="do"):
        self.steps, self.kind, self.asked, self.pictures = list(steps), kind, [], 0

    def json(self, messages, schema, max_tokens=0, timeout=None, tries=2):
        c = messages[-1]["content"]
        if isinstance(c, list):
            self.pictures += 1
            c = next(p["text"] for p in c if p.get("type") == "text")
        self.asked.append(c)
        if schema is pc_agent.SORT_SCHEMA:
            return {"kind": self.kind}
        assert schema in (ps.ONE_SCHEMA, ps.MANY_SCHEMA), "asked for something else"
        return self.steps.pop(0)

    def stream(self, *a, **kw):
        yield "Eine Antwort."

    def may_see(self, url="", title="", program=""):
        return True

    def cancel(self):
        pass


class Shown(list):
    texts, dialog, document, scrolls = (), False, "", None


class Desk(pc_agent.Desk):
    def __init__(self, *names, clicks=None):
        super().__init__(None)
        self.w = NS(hwnd=77, pid=1, program="Testprogramm", exe="testapp", title="Testfenster", own=False, minimized=False, x=0, y=0, w=1000, h=800)
        self.names, self.clicks, self.state = [n if isinstance(n, tuple) else ("button", n) for n in names], clicks or {}, {}

    def instant(self, *a):
        return None

    def front(self):
        return self.w

    def window(self, hwnd):
        return self.w

    def windows(self):
        return [self.w]

    def is_browser(self, w):
        return False

    def page_ready(self, w):
        return False

    def controls(self, w):
        return Shown(NS(number=i, role=r, name=n, value="", group="", hint="", password=False, state=list(self.state.get(n, [])), rect=(20, 40 * i, 100, 30))
                     for i, (r, n) in enumerate(self.names, 1))

    def picture(self, w):
        return b"\xff\xd8jpeg"

    def text_of(self, w):
        return "Text"

    def act(self, *a, **k):
        raise AssertionError("it clicked")

    press = type_text = launch = activate = act


class Showing:
    def __init__(self, marks, seconds, legend):
        self.marks, self.seconds, self.legend, self.why, self.over = marks, seconds, legend, "", threading.Event()

    def end(self, why):
        self.why = why
        self.over.set()


class Board:
    """What is marked; the person is a function that is asked what they do with it."""

    def __init__(self, person=None):
        self.shown, self.person, self.now = [], person, None

    @property
    def showing(self):
        return self.now is not None and not self.now.over.is_set()

    def show(self, marks, seconds=0, legend=False, avoid=(), on_over=None):
        s = self.now = Showing(marks, seconds, legend)
        self.shown.append(s)
        if self.person and not seconds:
            why = self.person(marks[0].text)
            if why:
                s.end(why)
        return s

    def clear(self, why="cleared"):
        if self.now:
            self.now.end(why)

    @property
    def said(self):
        return [m.text for s in self.shown for m in s.marks]


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(pc_agent, "SETTLE_S", (0.0, 0.2))
    monkeypatch.setattr(ps, "LOOK_S", 0.03)
    monkeypatch.setattr(ps, "_window_area", lambda h: (0, 0, 1000, 800))
    monkeypatch.setattr(ps, "_pointer", lambda: None)
    monkeypatch.setattr(ps, "_last", {"goal": "", "at": 0.0, "client": None})
    monkeypatch.setattr(i18n, "_lang", "de")


def turn(monkeypatch, said, model, desk, person=None, cls=pc_agent.PcClient):
    b = Board(person)
    monkeypatch.setattr(ps, "_board", lambda: b)
    monkeypatch.setattr(ps, "_showing", lambda: b.showing)
    c = cls(CFG, None, front=77, model=model, desk=desk)
    text = "".join(p for p in c.stream([{"role": "user", "content": said}]) if isinstance(p, str))
    return b, c, text


def test_a_control_of_that_name_needs_no_model(monkeypatch):
    m = Model()
    b, c, text = turn(monkeypatch, "Wo ist der Drucken-Knopf?", m, Desk("Speichern", "Drucken", "Teilen"))
    assert not m.asked and len(b.shown) == 1 and b.shown[0].marks[0].rect == (20, 80, 100, 30)
    assert "Drucken" in text and c.outcome == "answered" and b.shown[0].seconds > 3


def test_two_of_that_name_are_left_to_the_model(monkeypatch):
    m = Model(one("here", 3, "Das ist der untere."))
    b, _, text = turn(monkeypatch, "Wo ist der Drucken-Knopf unten?", m, Desk("Drucken", "Teilen", "Drucken"))
    assert len(m.asked) == 1 and b.shown[0].marks[0].rect[1] == 120 and text == "Das ist der untere."


def test_the_place_of_the_controls_is_told(monkeypatch):
    m = Model(one("here", 1, "Hier."))
    turn(monkeypatch, "Zeig mir, wo ich das sichern kann", m, Desk("Speichern", "Drucken"))
    assert '[1] button "Speichern" @70,69' in m.asked[0]


def test_what_is_nothing_on_a_screen_goes_the_usual_way(monkeypatch):
    m = Model(one("no"), kind="talk")
    b, _, text = turn(monkeypatch, "Wo ist mein Handy?", m, Desk("Speichern", "Drucken"))
    assert not b.shown and text == "Eine Antwort."


@pytest.mark.parametrize("said", ["Zeig mir, wo die nächste Tankstelle ist", "Zeig mir, wie man Pfannkuchen macht"])
def test_nor_is_what_only_sounds_like_it(monkeypatch, said):
    m = Model(one("no"), kind="talk")
    b, _, text = turn(monkeypatch, said, m, Desk("Speichern", "Drucken"))
    assert not b.shown and text == "Eine Antwort." and not m.steps


def test_a_certain_question_is_looked_for_with_a_picture_and_then_said_to_be_missing(monkeypatch):
    m = Model(one("no"), one("no"))
    b, c, text = turn(monkeypatch, "Zeig mir den Knopf mit dem Zahnrad", m, Desk(*[f"Knopf {i}" for i in range(9)]))
    assert not b.shown and m.pictures == 1 and c.outcome == "gave up" and text


def test_several_at_once_have_numbers_and_one_list(monkeypatch):
    m = Model({"thought": "", "act": "no", "marks": [{"number": n, "place": "", "say": f"**Satz** {n}"} for n in (1, 2, 3)]})
    b, _, text = turn(monkeypatch, "Was bedeuten diese Knöpfe?", m, Desk("A1", "B1", "C1"))
    s = b.shown[0]
    assert [x.number for x in s.marks] == [1, 2, 3] and s.legend and s.marks[1].text == "Satz 2" and text.startswith("1. Satz 1\n2.") and m.pictures == 1


def test_a_circle_has_no_words(monkeypatch):
    b, _, _ = turn(monkeypatch, "Kreis den Knopf Drucken ein", Model(), Desk("Speichern", "Drucken"))
    assert b.shown[0].marks[0].kind == "circle" and b.shown[0].marks[0].text == ""


def lesson(desk):
    """The person clicks what is marked; the window becomes what the click makes of it."""
    def person(text):
        name = next((n for _, n in desk.names if f"„{n}“" in text or f"“{n}”" in text), None)
        if name in desk.clicks:
            desk.clicks[name](desk)
        return "click"
    return person


def settings():
    d = Desk("Menü", "Neu")
    d.clicks = {"Menü": lambda d: setattr(d, "names", [("button", "Menü"), ("menu item", "Einstellungen")]),
                "Einstellungen": lambda d: setattr(d, "names", [("switch", "Dunkelmodus")]), "Dunkelmodus": lambda d: d.state.update(Dunkelmodus=["checked"])}
    return d


def test_a_lesson_goes_step_by_step(monkeypatch):
    d = settings()
    m = Model(one("click", 1, "Klick auf „Menü“."), one("click", 2, "Jetzt auf „Einstellungen“."), one("click", 1, "Schalte „Dunkelmodus“ ein."), one("done", text="checked"))
    b, c, text = turn(monkeypatch, "Zeig mir, wie ich den Dunkelmodus einschalte", m, d, lesson(d))
    assert b.said == ["Klick auf „Menü“.", "Jetzt auf „Einstellungen“.", "Schalte „Dunkelmodus“ ein."] and c.outcome == "done" and text
    assert 'to click "Menü": they did' in m.asked[1] and "checked" in m.asked[3] and all(s.seconds == 0 for s in b.shown)


def test_where_something_behind_a_menu_is_shown_by_the_way_there(monkeypatch):
    d = settings()
    m = Model(one("click", 1, "Klick auf „Menü“."), one("here", 2, "Hier sind sie."))
    b, c, text = turn(monkeypatch, "Zeig mir, wo die Einstellungen sind", m, d, lesson(d))
    assert b.said == ["Klick auf „Menü“.", "Hier sind sie."] and b.shown[-1].seconds > 3 and text == "Hier sind sie." and c.outcome == "answered"


def test_esc_ends_a_lesson_and_it_can_go_on(monkeypatch):
    m = Model(one("click", 1, "Klick auf „Menü“."))
    b, c, _ = turn(monkeypatch, "Zeig mir, wie ich den Dunkelmodus einschalte", m, settings(), lambda text: "esc")
    assert c.outcome == "stopped" and not b.showing
    d = settings()
    c2 = pc_agent.PcClient(CFG, None, front=77, model=Model(one("done", text="checked")), desk=d)
    assert "".join(p for p in c2.stream([{"role": "user", "content": "Weiter"}], previous=c.response_id) if isinstance(p, str)) and c2.outcome == "done"


def test_a_click_that_does_nothing_is_not_asked_for_for_ever(monkeypatch):
    m = Model(*[one("click", 2, "Klick auf „Neu“.")] * 9)
    b, c, text = turn(monkeypatch, "Zeig mir, wie ich etwas Neues anlege", m, settings(), lambda text: "click")
    assert len(b.shown) == 3 and c.outcome == "gave up" and text


def test_no_ring_stays_behind_when_the_turn_is_broken_off(monkeypatch):
    b = Board()
    monkeypatch.setattr(ps, "_board", lambda: b)
    c = pc_agent.PcClient(CFG, None, front=77, model=Model(one("click", 1, "Klick auf „Menü“.")), desk=settings())
    threading.Timer(0.3, c.cancel).start()
    with pytest.raises(RuntimeError):
        list(c.stream([{"role": "user", "content": "Zeig mir, wie ich den Dunkelmodus einschalte"}]))
    assert len(b.shown) == 1 and not b.showing


def test_a_dropdown_waits_for_the_choice(monkeypatch):
    d = Desk(("combobox", "Format"), "Speichern")
    d.state["Format"] = ['holds "PDF"']

    def person(text):
        threading.Timer(0.25, lambda: d.state.update(Format=['holds "Word"'])).start()
        return "click"
    m = Model(one("click", 1, "Wähle bei „Format“ Word."), one("done", text="Word"))
    _, c, _ = turn(monkeypatch, "Zeig mir, wie ich das als Word speichere", m, d, person)
    assert c.outcome == "done" and "they chose an entry" in m.asked[1] and 'holds "Word"' in m.asked[1]


def test_you_do_it(monkeypatch):
    d, goals = settings(), []

    def do(self, goal, talk, only_look=False):
        goals.append(goal)
        yield "Erledigt."
    monkeypatch.setattr(pc_agent.PcClient, "_do", do)
    turn(monkeypatch, "Zeig mir, wie ich den Dunkelmodus einschalte", Model(one("click", 1, "Klick auf „Menü“.")), d, lambda text: "esc")
    _, _, text = turn(monkeypatch, "Mach du das bitte", Model(), d)
    assert goals and goals[0].startswith("Zeig mir, wie ich den Dunkelmodus einschalte") and text == "Erledigt."


def test_a_warning_stands_beside_what_costs_money(monkeypatch):
    b, _, _ = turn(monkeypatch, "Zeig mir den Knopf Jetzt kaufen", Model(one("here", 2, "Hier.")), Desk("In den Korb", "Jetzt kaufen"))
    assert b.shown[0].marks[0].hint


def test_a_client_that_only_shows(monkeypatch):
    m = Model(one("here", 1, "Hier."))
    b, _, _ = turn(monkeypatch, "Speichern unter anderem Namen", m, Desk("Speichern", "Drucken"), cls=ps.ShowClient)
    assert len(b.shown) == 1


# ---------------------------------------------------------------- where things are

def test_a_control_scrolled_out_of_its_window_is_not_marked():
    assert ps.clipped((10, 790, 100, 30), (0, 0, 1000, 800)) is None
    assert ps.clipped((10, 780, 100, 30), (0, 0, 1000, 800)) == (10, 780, 100, 20)
    assert ps.clipped((10, 10, 100, 30), None) == (10, 10, 100, 30)


@pytest.mark.parametrize("dpr", [1.0, 1.25, 1.5])
def test_the_page_is_where_the_browser_draws_it(monkeypatch, dpr):
    w = NS(hwnd=5, x=200, y=100, w=1240, h=860)
    v = pc_agent.View(kind="page", hwnd=5, window=w, page={"vw": 1000, "vh": 600, "dpr": dpr, "screen": None})
    drawn = (208, 187, round(1000 * dpr), round(600 * dpr))
    monkeypatch.setattr(ps, "_page_windows", lambda h: [(0, 0, 40, 40), drawn])
    item = pc_agent.Item(1, "button", "Kaufen", box=(500, 300, 80, 20))
    assert ps.page_area(v) == (208, 187, dpr)
    assert ps.rect_of(item, v) == (round(208 + 460 * dpr), round(187 + 290 * dpr), round(80 * dpr), round(20 * dpr))
    item.box = (500, 900, 80, 20)               # further down on the page
    assert ps.rect_of(item, v) is None


def test_it_goes_to_the_words_of_a_page_itself(monkeypatch):
    """The model says "scroll" for something that stands further down: Brepper asks the page for it."""
    asked = []
    d = Desk()
    d.bridge = NS(connected=lambda: True, call=lambda op, **kw: asked.append((op, kw.get("text"))) or {"at": {"x": 500, "y": 300, "w": 200, "h": 40}})
    view = pc_agent.View(kind="page", title="Laden", url="https://laden.example/", window=d.w, hwnd=77, lines=["Beschreibung", "Bewertung schreiben"], page={"vw": 1000, "vh": 700, "dpr": 1.0},
                         items=[pc_agent.Item(1, "link", "Decken", box=(50, 20, 60, 20))])
    monkeypatch.setattr(pc_agent.PcClient, "_look_at", lambda self, tries=3: view)
    monkeypatch.setattr(ps, "_page_windows", lambda h: [(0, 100, 1000, 700)])
    monkeypatch.setattr(ps, "_only_words", lambda hwnd, rect, words: rect)
    monkeypatch.setattr(ps, "follow_picture", lambda *a: None)
    b, c, _ = turn(monkeypatch, "Zeig mir, wo ich eine Bewertung schreiben kann", Model(one("scroll", 0, "Scroll nach unten zu „Bewertung schreiben“.", text="down")), d)
    assert [a for a in asked if a[0] != "hold"] == [("where", "Bewertung schreiben")] and b.shown[0].marks[0].rect == (400, 380, 200, 40) and c.outcome == "answered"


def test_the_words_in_a_box_are_read_with_room_around_it(monkeypatch):
    import win_ocr
    parts = []
    monkeypatch.setattr(win_ocr, "grab", lambda h: NS(part=lambda r: parts.append(r)))
    monkeypatch.setattr(win_ocr, "read", lambda p: ["lines"])
    monkeypatch.setattr(win_ocr, "find", lambda words, lines, least: [(1.0, (110, 60, 90, 20), "89,90 €"), (0.9, (110, 105, 90, 20), "89,90 €")])
    assert ps._only_words(5, (100, 100, 600, 30), "89,90 €") == (110, 105, 90, 20) and parts == [(60, 60, 680, 110)]       # not the one above the box
    assert ps._only_words(5, (105, 100, 100, 30), "89,90 €") == (105, 100, 100, 30)         # a link: its own box fits better than what was read
    monkeypatch.setattr(win_ocr, "find", lambda *a: [])
    assert ps._only_words(5, (100, 100, 600, 30), "89,90 €") == (100, 100, 600, 30)


@pytest.mark.parametrize("said, ui, language", [
    ("Show me how to turn on dark mode", "en", "English"), ("Show me how to turn on dark mode", "de", "English"), ("How do I export this?", "de", "English"),
    ("Draw a circle around the price", "de", "English"), ("Zeig mir, wie ich den Dunkelmodus einschalte", "en", "German"), ("Wo ist die Suche?", "en", "German"),
    ("Kreis den Preis ein", "en", "German"), ("Was bedeuten diese Knöpfe?", "en", "German")])
def test_the_model_is_told_the_language_by_its_name(monkeypatch, said, ui, language):
    """Left to find it out by itself, it answered most English questions in German."""
    monkeypatch.setattr(i18n, "_lang", ui)
    m = Model({"act": "here", "marks": [{"number": 1, "place": "", "say": "x"}]} if said.startswith("Was") else one("here", 1, "x"))
    turn(monkeypatch, said, m, Desk("Mehr", "Settings"), lambda text: "esc")
    assert m.asked[0].splitlines()[-1].startswith(f'Write "say" in {language}')
    assert not any(w in rules for rules in (ps.RULES, ps.MANY) for w in ("German", "Strg", '"du"', "Sie"))


def test_a_lesson_does_not_go_in_circles(monkeypatch):
    """Language, back, language, back …: on a screen that was there before the model hears where they went from it."""
    rooms = {"": ("Sprache", "Ton"), "Sprache": ("Deutsch", "Zurück"), "Ton": ("Untertitel", "Musik")}
    d, room = Desk(*rooms[""]), [""]

    def person(text):
        to = next(n for n in ("Sprache", "Zurück", "Ton", "Untertitel") if n in text)
        room[0] = "" if to == "Zurück" else to if to in rooms else room[0]
        d.names = [("button", n) for n in rooms[room[0]]]
        if to == "Untertitel":
            d.state["Untertitel"] = ["on"]
        return "click"
    m = Model(one("click", 1, "Klick auf Sprache."), one("click", 2, "Klick auf Zurück."), one("click", 1, "Klick auf Sprache."), one("click", 2, "Klick auf Ton."),
              one("click", 1, "Klick auf Untertitel."), one("done", 1, "Fertig.", text="an"))
    b, c, _ = turn(monkeypatch, "Zeig mir, wie ich die Untertitel einschalte", m, d, person)
    assert [t for t in b.said if t] == ["Klick auf „Sprache“.", "Klick auf „Zurück“.", "Klick auf „Ton“.", "Klick auf „Untertitel“."] and c.outcome == "done"
    assert "before" not in m.asked[0] and "before" not in m.asked[1] and 'went to "Sprache" from here' in m.asked[2] and "Not Sprache again" in m.asked[3]


@pytest.mark.parametrize("place, looked_for", [("89,90 €", "89,90 €"), ("89,90", "89,90"), ("@120,340 Preis", "Preis"), ("120,340", None)])
def test_a_price_is_no_place_on_the_picture(place, looked_for):
    asked = []
    d = Desk()
    d.bridge = NS(connected=lambda: True, call=lambda op, **kw: asked.append(kw.get("text")) or {})
    view = pc_agent.View(kind="page", window=d.w, hwnd=77, lines=["Wolldecke Nordlicht", "89,90 €"], page={"vw": 1000, "vh": 700, "dpr": 1.0})
    c = pc_agent.PcClient(CFG, None, front=77, model=Model(), desk=d)
    s = ps._Shows(c, ps.Ask("draw", "den Preis"), "Male einen Kreis um den Preis", None)
    s.painted = lambda *a: None
    assert s.spot(0, place, view) is None and asked == ([looked_for] if looked_for else [])


@pytest.mark.parametrize("what, say, there", [
    ("ich eine Bewertung schreiben kann", "Scrolle nach unten, um den Bereich für Bewertungen zu sehen.", "Bewertung schreiben"),
    ("der Link zum Datenschutz", "Ich scrolle nach unten zum Datenschutz-Link.", "Datenschutz"),
    ("wie man die Decke wäscht", "Scrolle nach unten zum Abschnitt Pflege.", "Pflege"),
    ("das Impressum", "Scrolle nach unten.", ""), ("der Mond", "Scrolle weiter nach unten auf der Seite.", "")])
def test_what_stands_further_down_is_found_by_what_was_asked_and_said(what, say, there):
    lines = ["Wolldecke Nordlicht", "Nach unten offen: die Preisliste", "Pflege: bei 30 Grad waschen", "Bewertung schreiben", "Datenschutz", "Zurück zur Seite der Decken"]
    assert ps._further_down(lines, what, "", say) == there


def test_the_sentence_of_the_model_is_made_plain():
    assert ps._plain('Klick auf **"Neu"** oben.') == "Klick auf „Neu“ oben."
    assert ps._plain("Klick auf 'Neu'.") == "Klick auf „Neu“." and ps._plain("Das war's") == "Das war's"
    assert ps._plain("Jetzt auf „Datei speichern") == "Jetzt auf „Datei speichern“."
    assert ps._named_in("Klick auf Neue Notiz.", "Neue Notiz") == "Klick auf „Neue Notiz“." and ps._named_in("Klick auf Neuerung.", "Neu") == "Klick auf Neuerung."


def test_progress_tells_every_step(monkeypatch):
    d = settings()
    b = Board(lesson(d))
    monkeypatch.setattr(ps, "_board", lambda: b)
    c = pc_agent.PcClient(CFG, None, front=77, model=Model(one("click", 1, "Klick auf „Menü“."), one("done", text="x")), desk=d)
    pieces = list(c.stream([{"role": "user", "content": "Zeig mir, wie ich das Menü öffne"}]))
    assert any(isinstance(p, bot.Progress) for p in pieces)


# ---------------------------------------------------------------- what may be looked at, and by whom

@pytest.fixture
def cloud(tmp_path):
    """The real cloud client, asking a provider that is made up on this computer."""
    import cloud_client
    import cloud_guard
    import cloud_models
    from fake_cloud import KEY, FakeCloud
    with FakeCloud() as f:
        p = cloud_models.PROVIDERS["anthropic"]
        f.model = cloud_client.CloudModel(cloud_models.Choice(p, f.base("anthropic"), p.model(p.quick), p.model(p.eyes), limit=1.0), KEY, {}, cloud_guard.Ledger(tmp_path / "spent.json"))
        f.said = lambda: json.dumps([r[2] for r in f.requests], ensure_ascii=False)
        yield f


def bank(*names):
    d = Desk(*names)
    d.w.title, d.w.program, d.w.exe = "Konto 4711 - Sparkasse", "StarMoney", "starmoney"
    return d


@pytest.mark.parametrize("said, refused", [("Zeig mir, wo der Knopf für eine Überweisung ist", True), ("Was bedeuten diese Knöpfe?", True), ("Zeig mir, wie ich hier etwas ausdrucke", True),
                                           ("Zeig mir, wie man Pfannkuchen macht", False)])
@pytest.mark.parametrize("loaded", [True, False])
def test_no_word_and_no_picture_of_a_private_window_goes_to_the_cloud(monkeypatch, cloud, said, refused, loaded):
    """Also when the window was looked at before it was known that a cloud model is asked."""
    cloud.answer = lambda messages, schema: "Eine Antwort." if not schema else json.dumps({"kind": "talk"} if "kind" in schema["properties"] else one("no"))
    monkeypatch.setattr(ps.local_model, "for_config", lambda *a, **k: cloud.model)
    monkeypatch.setattr(ps, "named", lambda *a: None)
    b, c, text = turn(monkeypatch, said, cloud.model if loaded else None, bank("Neuer Auftrag", "Umsätze"))
    out = cloud.said()
    assert not any(w in out for w in ("4711", "Sparkasse", "StarMoney", "Neuer Auftrag", "Umsätze", '"image"', "base64"))
    assert not b.shown and (c.outcome == "refused" and "nie an ein Cloud-Modell" in text if refused else text == "Eine Antwort.")


@pytest.mark.parametrize("said", ["Zeig mir, wo der Knopf für eine Überweisung ist", "Zeig mir, wie man Pfannkuchen macht", "Wie spät ist es in Lima?"])
@pytest.mark.parametrize("loaded", [True, False])
def test_nor_the_picture_of_one_that_only_paints_its_words(monkeypatch, cloud, said, loaded):
    """pc_agent sends a picture along with every question while such a window is in front."""
    cloud.answer = lambda messages, schema: "Eine Antwort." if not schema else json.dumps({"kind": "talk"} if "kind" in schema["properties"] else one("no"))
    monkeypatch.setattr(ps.local_model, "for_config", lambda *a, **k: cloud.model)
    d, taken = bank((pc_agent.PAINTED, "Neuer Auftrag"), (pc_agent.PAINTED, "Umsätze")), []
    d.picture = lambda w: taken.append(w.title) or b""
    turn(monkeypatch, said, cloud.model if loaded else None, d)
    assert cloud.requests and not taken and "Neuer Auftrag" not in cloud.said()


def test_a_window_that_turned_into_another_since_the_look_is_not_pictured(monkeypatch, cloud):
    """A game in the browser, then a bank in the same window: the old look does not count."""
    d = Desk((pc_agent.PAINTED, "Neues Spiel"))
    d.w.title, taken = "Hafen von Lübeck", []
    d.picture = lambda w: taken.append(w.title) or b""
    c = pc_agent.PcClient(CFG, None, front=77, model=cloud.model, desk=d)
    ask = [{"role": "user", "content": "x"}]
    c._look_at()
    c._with_painted(ask)
    assert taken == ["Hafen von Lübeck"]
    d.w = NS(**{**vars(d.w), "title": "Umsätze"})
    assert c._with_painted(ask) == ask and len(taken) == 1


def test_a_button_there_is_still_shown_by_its_name_without_a_model(monkeypatch, cloud):
    monkeypatch.setattr(ps.local_model, "for_config", lambda *a, **k: cloud.model)
    b, c, _ = turn(monkeypatch, "Wo ist der Umsätze-Knopf?", None, bank("Neuer Auftrag", "Umsätze"))
    assert not cloud.requests and b.shown[0].marks[0].rect[1] == 80 and c.outcome == "answered"


def test_of_a_program_to_keep_out_of_nothing_is_read_or_pictured(monkeypatch):
    d = Desk("Eintrag kopieren")
    d.w.title, d.w.program, d.w.exe = "Tresor", "KeePassXC", "keepassxc"
    d.controls = d.picture = lambda w: pytest.fail("it was looked at")
    monkeypatch.setattr("win_ocr.grab", lambda *a, **k: pytest.fail("a picture was taken"))
    b, c, text = turn(monkeypatch, "Zeig mir, wo ich das Kennwort kopiere", Model(one("no"), one("no")), d)
    assert not b.shown and c.outcome == "refused" and text == "Von KeePassXC lässt Brepper die Finger."


def test_of_a_bank_no_picture_is_taken_also_at_home(monkeypatch):
    monkeypatch.setattr("win_ocr.grab", lambda *a, **k: pytest.fail("a picture was taken"))
    d = bank("Neuer Auftrag", "Umsätze")
    d.picture = lambda w: pytest.fail("a picture was taken")
    m = Model(one("here", 0, "Dort.", "das kleine Haus"))
    b, c, _ = turn(monkeypatch, "Zeig mir, wo die Startseite ist", m, d)
    assert not m.pictures and not b.shown and c.outcome == "gave up"


@pytest.mark.parametrize("exe, title, painted", [("spiel", "Hafen von Lübeck", True), ("starmoney", "Konten", False), ("regedit", "Registrierungs-Editor", False)])
def test_words_are_read_off_pictures_only_where_one_may_be_taken(monkeypatch, exe, title, painted):
    import win_controls
    got = []
    monkeypatch.setattr(pc_agent, "WINDOWS", True)
    monkeypatch.setattr(win_controls, "controls", lambda hwnd, **k: got.append(k["painted"]) or [])
    pc_agent.Desk(None).controls(NS(hwnd=5, exe=exe, title=title))
    assert got == [painted]


@pytest.mark.parametrize("own, in_cloud, asked", [(True, True, True), (False, True, False), (False, False, True)])
def test_a_picture_off_the_screen_may_hold_another_window_and_stays_here(monkeypatch, own, in_cloud, asked):
    import win_ocr
    m, got = Model(), []
    m.cloud = in_cloud
    monkeypatch.setattr(win_ocr, "grab", lambda *a, **k: NS(own=own))
    monkeypatch.setattr(win_ocr, "locate", lambda pic, words, model=None, **k: got.append(model is not None))
    d = Desk("Neu")
    c = pc_agent.PcClient(CFG, None, front=77, model=m, desk=d)
    ps._Shows(c, ps.Ask("where", "Haus"), "Wo ist das Haus?", None).painted("Haus", pc_agent.View(kind="window", window=d.w, hwnd=77, app="testapp", title="Testfenster"))
    assert got == [asked]


def test_what_somebody_noted_is_a_question_for_recall():
    for said in ("Zeig mir, wo ich mir das notiert habe", "Zeig mir, wo ich das aufgeschrieben habe", "Show me where I noted that"):
        assert ps.match(said) is None, said
    assert ps.match("Wo kann ich hier die Notizen ausschalten?") is not None


# ---------------------------------------------------------------- their own emails
def mails(monkeypatch, said, *steps, way=("gmail", "Gmail"), tab=None, certain=True, here=False, comes=True):
    """What is told, and what happened to the browser, for somebody who reads their emails there."""
    import mail_draft
    import mail_ways
    import pc_again
    did, now = [], {"mail": here}
    w = way and mail_ways.Way(way[0], "Open in " + way[1], way[1], "open", False, "https://mail.example.com")
    monkeypatch.setattr(mail_ways, "mailbox", lambda client: (w, tab, certain))
    monkeypatch.setattr(mail_ways, "_start", lambda url, client: did.append(("opened", url)) or now.update(mail=comes) or "")
    monkeypatch.setattr(pc_again, "_to_front", lambda client, t: did.append(("front", t["tab"])) or now.update(mail=comes) or iter(()))
    monkeypatch.setattr(mail_draft, "mail_place", lambda url="", exe="": now["mail"] and bool(exe or url))
    m = Model(*steps)
    b, c, text = turn(monkeypatch, said, m, Desk("Posteingang", "Schreiben"), lambda text: "esc")
    return NS(text=text, did=did, asked=m.asked, shown=b.said, outcome=c.outcome)


@pytest.mark.parametrize("said", ["Kannst du mir zeigen, wie ich zu meinen Mails komme?", "Zeig mir, wo mein Postfach ist"])
def test_who_is_in_their_mailbox_already_is_told_so(monkeypatch, said):
    r = mails(monkeypatch, said, here=True)
    assert r.outcome == "answered" and "eingestellt" not in r.text and r.text.startswith(ps.tr("You are there already: this is your mailbox.")) and not r.asked and not r.did


@pytest.mark.parametrize("tab, did", [({"tab": 5, "url": "https://mail.example.com/"}, [("front", 5)]), (None, [("opened", "https://mail.example.com")])])
def test_their_mailbox_comes_to_the_front_and_they_are_told_where_they_are(monkeypatch, tab, did):
    import mail_draft
    page = NS(kind="page", url="https://mail.example.com/", window=NS(exe="chrome.exe"), hwnd=77, items=[], lines=[], signature=lambda cursor=True: "x")
    monkeypatch.setattr(pc_agent.PcClient, "_settle", lambda self, before, most=0.0: page)
    place = mail_draft.mail_place
    r = mails(monkeypatch, "Zeig mir mal, wie ich meine E-Mails lesen kann", tab=tab, here=False)
    assert place is not mail_draft.mail_place and r.did == did and r.outcome == "answered" and "Gmail" in r.text and "Outlook" not in r.text and not r.asked


def test_the_lesson_is_about_the_mailbox_they_use_not_about_outlook(monkeypatch):
    r = mails(monkeypatch, "Zeig mir mal, wie ich eine Mail lösche", one("click", 1, "Klick auf „Posteingang“."), here=True)
    assert "never name another mail program" in r.asked[0] and r.shown and not r.did


def test_what_is_only_windows_guess_is_told_as_one(monkeypatch):
    r = mails(monkeypatch, "Zeig mir, wie ich eine Mail lösche", one("click", 2, "Klick auf „Schreiben“."), way=("classic", "Outlook"), certain=False)
    assert "it is not known where they read theirs" in r.asked[0] and not r.did


def test_nobody_knows_where_they_read_their_emails(monkeypatch):
    r = mails(monkeypatch, "Zeig mir, wie ich meine E-Mails lesen kann", way=None, certain=False)
    assert r.outcome == "asked" and "Gmail" in r.text and not r.asked and not r.did


def test_a_mail_program_they_name_is_the_one_they_mean(monkeypatch):
    r = mails(monkeypatch, "Zeig mir, wie ich in Outlook eine Mail lösche", one("click", 1, "Klick auf „Posteingang“."))
    assert "Their mailbox" not in r.asked[0] and "They read their emails" not in r.asked[0] and not r.did


def test_where_the_emails_are_read(monkeypatch):
    import mail_ways
    import pc_again
    tabs = []
    monkeypatch.setattr(pc_again, "open_tabs", lambda client: tabs)
    monkeypatch.setattr(mail_ways, "program", lambda: mail_ways.Way("classic", "", "Outlook"))
    here = lambda **cfg: mail_ways.mailbox(NS(cfg=cfg))     # noqa: E731
    assert here()[0].name == "Outlook" and here()[2] is False
    tabs += [{"url": "https://example.com/", "tab": 1, "active": True}, {"url": "https://mail.google.com/mail/u/0/#inbox", "tab": 2}]
    way, tab, certain = here()
    assert (way.id, tab["tab"], certain) == ("gmail", 2, True)
    way, tab, certain = here(pc_wishes="Ich lese meine Mails in GMX")
    assert (way.id, tab, certain) == ("gmx", None, True)
