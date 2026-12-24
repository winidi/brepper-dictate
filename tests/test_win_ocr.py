"""Words on the picture of a window: what is made of what was read, and where
Windows' own recognition is there, the whole way on a drawn picture."""
from types import SimpleNamespace as NS

import numpy as np
import pytest

import pc_agent
import pc_guard
import win_ocr as o


def words(text, x, y, h=16, wide=9, gap=9):
    out = []
    for w in text.split():
        out.append(o.Word(w, (x, y, wide * len(w), h)))
        x += wide * len(w) + gap
    return out


def line(text, x=10, y=10, **kw):
    ws = words(text, x, y, **kw)
    return o.Line(ws, o.around(w.rect for w in ws))


def picture(w=400, h=300, left=100, top=50, dpi=96):
    return o.Picture(np.zeros((h, w, 4), np.uint8), left, top, dpi)


# ---------------------------------------------------------------- words

@pytest.mark.parametrize("a, b", [("Größe ändern", "grosse andern"), ("  OK! ", "ok"), ("Datei…", "datei")])
def test_fold(a, b):
    assert o.fold(a) == b


@pytest.mark.parametrize("name", ["Jetzt kauten", "Iöschen", "De1ete", "X", "›", "◆ ◆", "", "Abscnden"])
def test_what_may_be_misread_is_unclear(name):
    assert o.unclear(name)


@pytest.mark.parametrize("name", ["Kaufen", "Löschen", "Spielen", "Weiter", "OK", "7", "Laufen", "Wählen", "Datei speichern", "Play"])
def test_plain_words_are_clear(name):
    assert not o.unclear(name)


def test_a_line_is_cut_at_wide_gaps():
    ws = words("Datei", 10, 10) + words("Bearbeiten", 100, 10) + words("Alles auswählen", 260, 10)
    got = o.phrases([o.Line(ws, o.around(w.rect for w in ws))])
    assert [p.text for p in got] == ["Datei", "Bearbeiten", "Alles auswählen"]
    assert got[1].rect[0] == 100


def test_find_takes_a_slip_and_a_part_of_a_line():
    lines = [line("Spielstand löschen", y=10), line("Neues Spiel starten", y=50), line("Beenden", y=90)]
    assert o.find("Beenden", lines)[0][2] == "Beenden"
    assert o.find("Spielstand Iöschen", lines)[0][1][1] == 10
    x = o.find("Neues Spiel", lines)[0]
    assert x[1][0] == 10 and x[1][2] < lines[1].rect[2]
    assert not o.find("Kaffee", lines)


def test_two_readings_become_one():
    a, b = [line("LJ ntertitel", 10, 10), line("Musik", 10, 50)], [line("Untertitel", 10, 10), line("Ton", 10, 90)]
    got = {p.text: p.also for p in o._together(a, b)}
    assert set(got) == {"Untertitel", "Musik", "Ton"} and "LJ ntertitel" in got["Untertitel"]


# ---------------------------------------------------------------- when a window is read this way

def control(name, rect=(0, 0, 50, 20), role="button"):
    return NS(name=name, role=role, rect=rect)


class Controls(list):
    texts, document = (), ""

    def __init__(self, items=(), texts=(), document=""):
        super().__init__(items)
        self.texts, self.document = list(texts), document


def test_a_silent_window_is_read_and_a_speaking_one_is_not():
    assert o.nearly_nothing(Controls([control("Schließen"), control("Minimieren")]))
    assert not o.nearly_nothing(Controls([control(f"Knopf {i}") for i in range(8)]))
    assert not o.nearly_nothing(Controls([], ["Ein langer Text. " * 20]))
    assert not o.needed(Controls([control(f"Eintrag {i}") for i in range(61)]), 0, [])


def test_the_silent_middle_of_a_window():
    bar = [((x, 0, 90, 30), "menu item", "Datei") for x in range(0, 900, 90)]
    part = o.empty_part((0, 0, 900, 700), bar)
    assert part and part[1] >= 20 and part[2] * part[3] > 0.7 * 900 * 700
    assert o.empty_part((0, 0, 900, 700), bar + [((0, 30, 900, 670), "pane", "")])          # a drawing without a name says nothing
    rows = [((0, y, 900, 24), "list item", f"Zeile {y}") for y in range(30, 700, 24)]
    assert o.empty_part((0, 0, 900, 700), bar + rows) is None


def test_painted_words_become_controls(monkeypatch):
    import win_controls
    monkeypatch.setattr(o, "WINDOWS", True)
    monkeypatch.setattr(win_controls, "_rect", lambda h: (0, 0, 400, 300))
    monkeypatch.setattr(o, "grab", lambda h: picture())
    monkeypatch.setattr(o, "read", lambda p: [line("Neues Spiel", 100, 80), line("Eulenstein", 100, 20), line("x", 300, 20), line("Dies ist ein langer Satz der nichts zum Klicken ist und noch weiter geht", 100, 200)])
    c = Controls([control("Schließen")])
    assert o.fill(c, 1, [], "Eulenstein") == 1
    assert c[-1].role == o.ROLE == pc_agent.PAINTED and c[-1].name == "Neues Spiel" and c[-1]._ref is None
    assert len(c.texts) == 1


def test_no_reader_leaves_the_window_as_it_is(monkeypatch):
    import win_controls
    monkeypatch.setattr(o, "WINDOWS", True)
    monkeypatch.setattr(win_controls, "_rect", lambda h: (0, 0, 400, 300))
    monkeypatch.setattr(o, "grab", lambda h: picture())

    def none(_):
        raise o.NoReader("no language")
    monkeypatch.setattr(o, "read", none)
    c = Controls()
    assert o.fill(c, 1, []) == 0 and not c


def test_a_click_reads_the_place_again(monkeypatch):
    import win_controls
    pressed = []
    monkeypatch.setattr(o, "grab", lambda h: picture())
    monkeypatch.setattr(win_controls, "_run", lambda fn, s: fn(None))
    monkeypatch.setattr(win_controls, "_in_time", lambda *a: None)
    monkeypatch.setattr(win_controls, "_mouse_click", lambda c, button, times, cover: pressed.append((c.rect, button, times)))
    c = win_controls.Control(role=o.ROLE, name="Laden", rect=(150, 100, 60, 20), hwnd=1, _ref=None)
    monkeypatch.setattr(o, "read_once", lambda p, *a: [line("Laden", 152, 104)])
    assert o.act(c) == "mouse" and pressed == [((152, 104, 45, 16), "left", 1)]
    monkeypatch.setattr(o, "read_once", lambda p, *a: [line("Zurück", 152, 104)])
    with pytest.raises(win_controls.Changed):
        o.act(c)
    with pytest.raises(win_controls.ControlError):
        o.act(c, mouse=False)
    assert len(pressed) == 1


def test_the_guard_asks_about_words_that_may_be_misread():
    def level(name, hint=""):
        return pc_guard.judge({"action": "click", "text": "", "enter": False, "control": {"role": o.ROLE, "name": name, "state": [], "hint": hint}}, {"app": "game", "title": "Eulenstein"}).level
    assert level("Neues Spiel") == pc_guard.OK
    assert level("Jetzt kauten") != pc_guard.OK
    assert level("Jetzt kaufen") == level("Jetzt laufen", "Jetzt kaufen") != pc_guard.OK


# ---------------------------------------------------------------- the model's eye

class Eye:
    sees = True

    def __init__(self, *boxes):
        self.boxes, self.asked = list(boxes), 0

    def json(self, messages, schema, max_tokens=0, timeout=None):
        self.asked += 1
        b = self.boxes.pop(0) if self.boxes else None
        return {"there": b is not None, "bbox_2d": list(b or (0, 0, 0, 0))}


def test_the_eye_has_to_find_it_twice(monkeypatch):
    monkeypatch.setattr(o, "by_words", lambda *a: None)
    pic = picture(400, 300)
    f = o.locate(pic, "das Zahnrad", Eye((900, 0, 950, 60), (640, 0, 820, 200)))
    assert f.how == "eye" and f.sure and 440 < f.rect[0] < 500 and 50 <= f.rect[1] < 90
    assert o.locate(pic, "das Zahnrad", Eye((900, 0, 950, 60))) is None                     # never again: not there
    assert o.locate(pic, "das Zahnrad", Eye((0, 0, 1000, 1000))) is None                    # "the whole picture" is no answer
    assert o.locate(pic, "das Zahnrad", None) is None


def test_the_quarters_of_a_large_picture_are_looked_at(monkeypatch):
    monkeypatch.setattr(o, "by_words", lambda *a: None)
    eye = Eye(None, None, (100, 100, 150, 150), (400, 400, 600, 600))
    f = o.locate(picture(1200, 800, 0, 0), "das Haus", eye)
    assert f and eye.asked == 4 and f.rect[0] > 528


def test_words_that_stand_there_once_need_no_model():
    lines = [line("Speichern", 10, 10), line("Abbrechen", 200, 10)]
    f = o.locate(picture(), 'der Knopf "Speichern"', Eye(), lines)
    assert f.how == "words" and f.rect[0] == 10
    twice = lines + [line("Speichern", 10, 200)]
    f = o.locate(picture(400, 300, 0, 0), 'der untere Knopf "Speichern"', Eye((20, 660, 240, 730), (32, 650, 380, 723)), twice)
    assert f.rect[1] == 200 and f.how == "words"


# ---------------------------------------------------------------- the whole way

@pytest.mark.skipif(not o.available(), reason="no text recognition on this system")
@pytest.mark.parametrize("paper, ink", [("#ffffff", "#202020"), ("#14171f", "#e4e6ee")])
def test_a_drawn_window_is_read(paper, ink):
    from PyQt6.QtGui import QColor, QFont, QFontDatabase, QImage, QPainter
    from PyQt6.QtWidgets import QApplication        # never the smaller one: a later test that makes a widget would end the whole run
    app = QApplication.instance() or QApplication([])
    if not QFontDatabase.families():
        pytest.skip("no fonts")
    q = QImage(640, 300, QImage.Format.Format_RGB32)
    q.fill(QColor(paper))
    p = QPainter(q)
    f = QFont("Segoe UI")
    f.setPixelSize(16)
    p.setFont(f)
    p.setPen(QColor(ink))
    places = {"Neues Spiel": (40, 60), "Einstellungen": (40, 120), "Speichern": (400, 60)}
    for t, (x, y) in places.items():
        p.drawText(x, y, t)
    p.end()
    got = {o.fold(ln.text): ln.rect for ln in o.read(o.as_picture(q))}
    if not got:
        pytest.skip("the offscreen fonts draw nothing that can be read")
    for t, (x, y) in places.items():
        r = got[o.fold(t)]
        assert abs(r[0] - x) < 6 and y - 20 < r[1] < y
    assert app


@pytest.mark.parametrize("words, kind", [(("Radierer", "Pinsel"), "window"), ((), "page")])
def test_a_page_that_only_paints_is_read_from_its_picture(monkeypatch, words, kind):
    c = pc_agent.PcClient({}, desk=pc_agent.Desk(NS(connected=lambda: True)))
    w = NS(hwnd=5, title="Tafelbild – Chrome", exe="chrome", program="Chrome", kind="")
    for name, value in dict(front=lambda: w, windows=lambda: [w], page_ready=lambda w: True, same_page=lambda t, w: True, is_browser=lambda w: True).items():
        monkeypatch.setattr(c.desk, name, value)
    monkeypatch.setattr(c, "_page", lambda: pc_agent.View(kind="page", title="Tafelbild", url="https://tafel.example/"))
    monkeypatch.setattr(c, "_read_window", lambda w: pc_agent.View(kind="window", title=w.title, items=[pc_agent.Item(i, o.ROLE, t) for i, t in enumerate(words, 1)]))
    v = c._see()
    assert v.kind == kind and v.url == "https://tafel.example/" and v.title == "Tafelbild"
