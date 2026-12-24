"""Windows of programs side by side (pc_rows.py): which are meant, where they go, and back again."""
from dataclasses import replace
from types import SimpleNamespace as NS

import pc_agent
import pc_open
import pc_rows
import pytest
from test_pc_agent import Desk, Model, Site, client, run, step


def win(n, program, exe="", minimized=False):
    return NS(hwnd=n, program=program, exe=exe or program.lower(), app_id="", title=program, minimized=minimized, own=False, pid=n, path="")


class Knows(Model):
    def __init__(self, **found):
        super().__init__()
        self.found, self.asked = found, []

    def json(self, messages, schema, max_tokens=0, timeout=None, tries=2):
        if schema is pc_rows.SCHEMA:
            self.asked.append(messages[-1]["content"])
            return {"what": "arrange", "all": False, "programs": [], "missing": [], "fresh": 0, **self.found}
        return super().json(messages, schema, max_tokens, timeout, tries)


@pytest.fixture
def screen(monkeypatch):
    s = NS(all=[win(1, "Rechner"), win(2, "Editor"), win(3, "Rechner"), win(4, "Rechner"), win(5, "Spotify", minimized=True)], at={}, up=[], down=[], back=[], one=False, opens=[])
    pw = pc_rows.pw
    monkeypatch.setattr(pw, "windows", lambda own=False: list(s.all))
    monkeypatch.setattr(pw, "snap", lambda w, part, beside=None: s.at.__setitem__(w.hwnd, part) or True)
    monkeypatch.setattr(pw, "activate", lambda w: s.up.append(w.hwnd) or True)
    monkeypatch.setattr(pw, "minimize", lambda w: s.down.append(w.hwnd) or True)
    monkeypatch.setattr(pw, "placement", lambda w: f"was {w.hwnd}")
    monkeypatch.setattr(pw, "place", lambda w, p: s.back.append((w.hwnd, p)) or True)
    monkeypatch.setattr(pw, "is_open", lambda w: True)
    monkeypatch.setattr(pw, "screen_size", lambda w: (2560, 1400, 1.0))

    def launch(target, *a, **k):
        assert target.new and target.window is None
        s.opens.append(target.name)
        w = s.all[0] if s.one else win(10 + len(s.opens), target.name)
        if not s.one:
            s.all.insert(0, w)
        return pc_open.Opened(True, "", w)
    monkeypatch.setattr(pc_open, "launch", launch)
    monkeypatch.setattr(pc_open, "find", lambda name, kinds=None, new=False: [pc_open.Match(.99, pc_open.Target("program", name, "x"))])
    pc_rows._last.clear()
    monkeypatch.setattr(pc_rows, "_laid", [], raising=False)
    yield s
    pc_rows._last.clear()


def say(model, words):
    c = client(model, Desk([], bridge=Site()))
    out = "".join(p for p in run(c, words) if isinstance(p, str))
    return c, out


def test_the_ones_that_are_open_are_put_side_by_side_and_back(screen):
    m = Knows(programs=[1])
    c, out = say(m, "Ich habe drei Taschenrechner auf, die liegen übereinander, leg die nebeneinander")
    assert c.outcome == "answered" and "3" in out and "Rechner" in out
    assert "1. Rechner: 3" in m.asked[0] and screen.opens == []
    assert screen.at == {1: (0, 0, 1 / 3, 1), 3: (1 / 3, 0, 1 / 3, 1), 4: (2 / 3, 0, 1 / 3, 1)}
    assert screen.up == [4, 3, 1]                   # all in front, the first one on top
    say(m, "Mach das wieder rückgängig")
    assert screen.back == [(1, "was 1"), (3, "was 3"), (4, "was 4")] and len(m.asked) == 1


def test_as_many_as_were_asked_for_are_opened(screen):
    c, out = say(Knows(what="open", programs=[1], fresh=4), "Öffne vier Taschenrechner")
    assert screen.opens == ["Rechner"] * 4 and sorted(screen.at) == [11, 12, 13, 14] and "4" in out


def test_a_program_with_one_window_says_so(screen):
    screen.one = True
    screen.all.insert(0, win(5, "Spotify"))
    c, out = say(Knows(what="open", programs=[2], fresh=2), "Öffne zwei Spotify")
    assert c.outcome == "gave up" and "one window" in out and screen.at == {}


def test_every_window_and_several_programs(screen):
    say(Knows(all=True), "Leg alle Fenster nebeneinander")
    assert sorted(screen.at) == [1, 2, 3, 4]        # not the minimized one
    screen.at.clear()
    say(Knows(programs=[1, 2], missing=["Paint"], fresh=1), "Rechner, Editor und Paint nebeneinander")
    assert sorted(screen.at) == [1, 2, 11] and screen.opens == ["Paint"]


def test_one_window_alone_is_told(screen):
    c, out = say(Knows(programs=[2]), "Leg die Editoren nebeneinander")
    assert "Only one window" in out and screen.at == {}


@pytest.mark.parametrize("words", ["Was ist Bluetooth?", "Mach das Fenster zu", "Öffne Word", "Schreib ihr, dass ich komme", "Mach zurück"])
def test_other_words_cost_nothing(screen, words):
    assert not pc_rows.maybe(words) and not pc_rows._back(words)


def test_other_things_side_by_side_go_the_usual_way(screen):
    m = Knows(what="no")
    say(m, "Setz die beiden Bilder nebeneinander")
    assert m.asked and screen.at == {}


@pytest.mark.parametrize("n, size, columns, rows", [(4, (2560, 1400), 4, 1), (4, (1366, 728), 3, 2), (5, (1920, 1040), 4, 2), (2, (1920, 1040), 2, 1), (6, (1280, 700), 3, 2)])
def test_the_screen_is_filled(n, size, columns, rows):
    parts = pc_rows.grid(n, *size)
    assert len(parts) == n and len({p[1] for p in parts}) == rows and sum(p[1] == 0 for p in parts) == columns
    assert abs(sum(w * h for _, _, w, h in parts) - 1) < 1e-6


# ---------------------------------------------------------------- which ones, after some were laid there already
def browsers(screen, *more):
    """The person's own browser window over the whole screen, and two laid side by side for them."""
    screen.all[:] = [win(20, "Brave"), win(21, "Brave"), win(1, "Brave"), win(2, "Editor"), *more]
    say(Knows(programs=[1], fresh=2, what="open"), "Öffne zwei Browser nebeneinander")
    two = sorted(screen.at)
    screen.at.clear(), screen.up.clear(), screen.opens.clear()
    return two


@pytest.mark.parametrize("found", [{"same": True}, {"all": True}, {"same": True, "programs": [1]}])
def test_those_are_the_ones_laid_there_before(screen, found):
    two = browsers(screen)
    say(Knows(**found), "Warum hast du das jetzt so groß gemacht? Ich wollte die nebeneinander haben.")
    assert sorted(screen.at) == two


def test_all_windows_are_all_of_them_even_then(screen):
    browsers(screen)
    say(Knows(all=True), "Leg alle Fenster nebeneinander")
    assert len(screen.at) == len(screen.all)


def test_the_model_is_told_what_lies_there(screen):
    browsers(screen)
    m = Knows(same=True)
    say(m, "Leg die wieder nebeneinander")
    assert "side by side" in m.asked[0] and "Brave, Brave" in m.asked[0]


def test_the_two_are_two_and_those_that_were_opened_for_it(screen):
    two = browsers(screen)
    say(Knows(all=True), "Leg alle Fenster nebeneinander")
    screen.at.clear()
    screen.all.sort(key=lambda w: w.hwnd == 20, reverse=True)       # their own one was used last
    c, out = say(Knows(programs=[1]), "Nein, ich wollte nur die beiden Browser nebeneinander haben.")
    assert sorted(screen.at) == two and "2" in out


@pytest.mark.parametrize("words, n", [
    ("Leg zwei Taschenrechner nebeneinander", 2), ("Put two calculators side by side", 2), ("Leg die 2 Taschenrechner nebeneinander", 2),
    ("Ich habe vier Taschenrechner auf, leg sie nebeneinander", 3),                     # there are only three
    ("Leg die Taschenrechner in zwei Reihen nebeneinander", 3), ("Leg die Taschenrechner nebeneinander", 3),
    ("Von den drei Taschenrechnern leg nur zwei nebeneinander", 2), ("Leg alle Taschenrechner auf dem zweiten Bildschirm nebeneinander", 3)])
def test_a_number_they_say_is_the_number_of_windows(screen, words, n):
    say(Knows(programs=[1]), words)
    assert len(screen.at) == n


def test_the_two_are_the_pair_they_know_when_no_program_is_heard(screen):
    two = browsers(screen)
    say(Knows(all=True), "Leg alle Fenster nebeneinander")
    screen.at.clear()
    say(Knows(same=True), "Lass nur die beiden da und minimier die anderen")
    assert sorted(screen.at) == two and sorted(screen.down) == [1, 2, 20, 21]


def test_one_is_open_and_two_are_wanted(screen):
    c, out = say(Knows(programs=[2]), "Leg mir zwei Editoren nebeneinander")
    assert screen.opens == ["Editor"] and sorted(screen.at) == [2, 11] and c.outcome == "answered"


def test_one_more_joins_those_that_lie_there(screen):
    two = browsers(screen)
    say(Knows(programs=[2]), "Leg den Editor auch noch daneben, alle drei nebeneinander")
    assert sorted(screen.at) == sorted([2, *two]) and screen.opens == []


@pytest.mark.parametrize("words", [
    "Ja, es sind ein paar zu viel, kannst du daraus drei Fenster machen, die anderen kannst du wieder minimieren.",
    "Nur drei Fenster, den Rest minimieren", "Keep three of them and minimize the others"])
def test_fewer_of_them_and_the_rest_goes_down(screen, words):
    screen.all[:] = [win(n, f"Programm {n}") for n in range(1, 7)] + [win(9, "Spotify", minimized=True)]
    say(Knows(all=True), "Leg alle meine Fenster nebeneinander")
    screen.at.clear()
    c, out = say(Knows(all=True), words)
    assert sorted(screen.at) == [1, 2, 3] and screen.down == [4, 5, 6] and c.outcome == "answered"
    say(Knows(), "Mach das wieder rückgängig")
    assert [h for h, _ in screen.back] == [1, 2, 3, 4, 5, 6]


def test_nothing_goes_down_that_nobody_wants_away(screen):
    say(Knows(programs=[1]), "Leg zwei Taschenrechner nebeneinander")
    assert screen.down == []


@pytest.mark.parametrize("words", ["Schließ die anderen drei Fenster", "Minimier das Fenster", "Drei Tomaten und den Rest Nudeln", "Ich nehme die drei anderen", "Minimier die anderen"])
def test_the_rest_alone_is_not_ours(words):
    assert not pc_rows.maybe(words)


# ---------------------------------------------------------------- where each one lies, for the steps after it
def test_each_one_knows_its_side(screen):
    browsers(screen)
    a, b = [w for w in screen.all if w.hwnd > 2 and w.hwnd not in (20, 21)][::-1]
    assert {pc_rows.side(a), pc_rows.side(b)} == {"left", "right"} and pc_rows.side(win(20, "Brave")) == ""
    big = win(a.hwnd, "Brave")
    big.maximized = True
    assert pc_rows.side(big) == ""                  # it fills the screen now


class Row(Desk):
    """Three windows of one program with the same title: their own one, and two side by side."""
    def __init__(self, front=11):
        super().__init__([("button", "Los", "")])
        self.all = [NS(hwnd=n, pid=1, program="Brave", exe="brave", title="Neuer Tab – Brave", own=False, minimized=False) for n in (20, 11, 12)]
        self.shown, self.went, self.opened = next(w for w in self.all if w.hwnd == front), [], []

    def front(self):
        return self.shown

    def window(self, hwnd):
        return next((w for w in self.all if w.hwnd == hwnd), self.shown)

    def windows(self):
        return [self.shown] + [w for w in self.all if w is not self.shown]

    def activate(self, w):
        self.went.append(w.hwnd)
        self.shown = w
        return True


@pytest.fixture
def row(monkeypatch):
    monkeypatch.setattr(pc_rows, "_laid", [])
    pc_rows.remember([NS(hwnd=11), NS(hwnd=12)], pc_rows.grid(2, 1920, 1040))
    return Row


@pytest.mark.parametrize("words, front, to", [
    ("Neuer Tab – Brave", 11, 12), ("Neuer Tab – Brave", 12, 11),            # the other one of the two, not the one in front, not the big one
    ("Neuer Tab – Brave (right)", 20, 12), ("Neuer Tab – Brave (left)", 20, 11), ("the right one", 20, 12), ("rechts", 11, 12), ("linker Browser", 12, 11)])
def test_switching_stays_with_the_ones_side_by_side(row, words, front, to):
    desk, m = row(front), Model([step("switch", 0, words), step("done")])
    run(client(m, desk), "Mach hier weiter")
    assert desk.went[:1] == [to]


def test_of_four_in_a_row_the_number_counts(monkeypatch):
    ws = [NS(hwnd=n, title="Neuer Tab – Brave", program="Brave", exe="brave", minimized=False) for n in (1, 2, 3, 4)]
    monkeypatch.setattr(pc_rows, "_laid", [])
    pc_rows.remember(ws, pc_rows.grid(4, 2560, 1400))
    assert [pc_rows.side(w) for w in ws] == ["left", "number 2 from the left", "number 3 from the left", "right"]
    assert pc_agent.best_window("Neuer Tab – Brave (number 3 from the left)", ws, ws[0]) is ws[2]
    title = "Ein sehr langer Titel, der in der Liste der Fenster für das Modell sicher gekürzt wird – Brave"
    text = pc_agent.screen_text(pc_agent.View(kind="window", title="x", others=[title + " (right)", "Notizen (alt)"]), "")
    assert '" (right)' in text and '"Notizen (alt)"' in text


def test_the_model_reads_which_is_left_and_which_is_right(row):
    m = Model([step("done")])
    run(client(m, row(11)), "Mach hier weiter")
    assert "left" in m.asked[0].split("in front:")[1].split("\n")[0] and '"Neuer Tab – Brave" (right)' in m.asked[0]


@pytest.mark.parametrize("words, told", [("Such im rechten Browser nach Äpfeln und im linken nach Birnen", True), ("Such nach Äpfeln", False)])
def test_which_window_it_is_in_is_said_when_they_name_a_side(row, words, told):
    m = Model([step("done")])
    run(client(m, row(11)), words)
    assert ("This is the LEFT window" in m.asked[0]) == told


# ---------------------------------------------------------------- another one of what is open
@pytest.mark.parametrize("words, name", [
    ("Kannst du noch ein Taschenrechner nebenbei öffnen, also nebenher und fünfzig mal 100 rechnen?", "Taschenrechner"),
    ("Kannst du noch einen Taschenrechner öffnen und 50 mal 100 rechnen?", "Taschenrechner"), ("Mach noch einen Taschenrechner daneben auf und rechne 5 mal 7", "Taschenrechner"),
    ("Öffne einen zweiten Taschenrechner und rechne 5 mal 7", "Taschenrechner"), ("Open a second calculator next to it and calculate 5 times 7", "calculator"),
    ("Could you open another calculator and work out 5 times 7", "calculator")])
def test_another_one_is_a_new_window(monkeypatch, words, name):
    asked = []

    def find(what, kinds=None, new=False):
        asked.append(what)
        return [pc_open.Match(.99, pc_open.Target("program", "Rechner", "calc", new=new))] if what == name else []
    monkeypatch.setattr(pc_open, "find", find)
    target, said = pc_open.another(words)
    assert target.name == "Rechner" and target.new and said == name


@pytest.mark.parametrize("words", ["Schreib noch einen Satz und öffne den Rechner", "Rechne noch ein Beispiel", "Öffne den Taschenrechner", "Mach noch einen Kaffee", "Was kostet noch ein Monitor?", "Stell noch eine Frage"])
def test_no_other_one_is_meant(monkeypatch, words):
    monkeypatch.setattr(pc_open, "find", lambda what, kinds=None, new=False: [pc_open.Match(.99, pc_open.Target("program", what, "x", new=new))])
    assert pc_open.another(words) is None


def test_a_word_that_only_sounds_like_a_program_opens_none(monkeypatch):
    monkeypatch.setattr(pc_open, "find", lambda what, kinds=None, new=False: [pc_open.Match(.82, pc_open.Target("program", "Brave", "x", new=new))])
    assert pc_open.another("Öffne noch einen Brief und lies ihn vor") is None


@pytest.mark.parametrize("words, beside", [("Kannst du noch einen Taschenrechner nebenbei öffnen und 50 mal 100 rechnen?", True), ("Öffne noch einen Taschenrechner und rechne 50 mal 100", False)])
def test_the_other_one_is_opened_first_and_laid_beside(monkeypatch, words, beside):
    class Two(Desk):
        laid, opens = None, 0

        def first_part(self, said):
            return pc_open.Target("program", "Testfenster", "calc", new=True), "Testfenster"

        def launch(self, target, front=True):
            self.opens += target.new
            self.old, self.w = self.w, NS(hwnd=78, pid=1, program="Testprogramm", exe="testapp", title="Testfenster", own=False, minimized=False)
            return pc_open.Opened(True, "Testfenster opened.", self.w)

        def beside(self, old, new):
            self.laid = old.hwnd, new.hwnd
    desk = Two([("button", "Testfenster", ""), ("field", "Anzeige", "")])       # the one that is open names itself
    run(client(Model([step("done")]), desk), words)
    assert desk.opens == 1 and desk.laid == ((77, 78) if beside else None)
