"""A picture of a part of a window, by its name (pc_shot.py): which sentences ask for one, where its edges are, what becomes of it."""
import contextlib

import numpy as np
import pytest

import pc_agent
import pc_commands
import pc_shot
import win_ocr


@pytest.mark.parametrize("said, whole, rest", [
    ("Mach mir mal ein Screenshot von dem Warfen, bitte.", False, ""),
    ("Mach einen Screenshot vom Graphen", False, ""),
    ("Ich meine in Grafen, da ist ja so eine Tabelle, wo steht Unique Visitors und so, davon hätte ich gern ein Screenshot.", False, ""),
    ("Screenshot von der Tabelle bitte", False, ""),
    ("Kannst du die Überschrift abfotografieren", False, ""),
    ("Fotografier mir mal die Zahlenreihe oben", False, ""),
    ("Mach ein Bildschirmfoto von der Werbung rechts", False, ""),
    ("Can you screenshot the monitor deal for me", False, ""),
    ("Take a screenshot of the chart", False, ""),
    ("Ich brauche einen Screen Shot von dem Diagramm", False, ""),
    ("Kannst du mir ein Screenshot davon machen?", True, ""),
    ("Mach einen Screenshot vom Fenster", True, ""),
    ("Take a screenshot of this page", True, ""),
    ("Mach einen Screenshot von der Tabelle und schick ihn Anna per WhatsApp", False, "schick ihn Anna per WhatsApp"),
    ("Mach einen Screenshot vom Graphen und kopier ihn in die Zwischenablage", False, ""),
    ("Take a screenshot of the table and paste it into Word", False, "paste it into Word"),
])
def test_what_asks_for_a_picture_of_a_part(said, whole, rest):
    wish = pc_shot.wanted(said)
    assert wish is not None and wish.whole is whole and wish.rest == rest


@pytest.mark.parametrize("said", [
    "Mach einen Screenshot", "Screenshot", "Mach mal bitte einen Screenshot vom Bildschirm", "Mach einen Screenshot von einem Bereich", "Take a screenshot",   # keys of Windows
    "Öffne den letzten Screenshot", "Wo liegen meine Screenshots?", "Wie mache ich einen Screenshot von einem Fenster?", "Schick den Screenshot an Anna",       # none is to be taken
    "Lösch die alten Screenshots", "Geh auf mydealz und mach einen Screenshot vom ersten Angebot",                                                             # (something else comes first)
    "Mach die Tabelle größer", "Zeig mir den Graphen", ""])
def test_what_does_not(said):
    assert pc_shot.wanted(said) is None


def page(w=600, h=400):
    a = np.full((h, w, 4), 250, np.uint8)
    a[100:250, 150:450, :3] = 255                       # a white card with a grey frame, dark letters on it
    a[100:250, [150, 449], :3] = a[[100, 249], 150:450, :3] = 200
    a[120:130, 170:300, :3] = 30
    a[20:32, 40:560, :3] = 60                           # a line of words above it
    return win_ocr.Picture(a, 1000, 50)


@pytest.mark.parametrize("box", [(150, 100, 300, 150), (155, 106, 288, 138), (146, 95, 310, 160)])
def test_the_edges_go_around_the_card_and_not_through_it(box):
    x, y, w, h = pc_shot.edges(page(), box)
    assert 136 <= x <= 150 and 86 <= y <= 100 and 450 <= x + w <= 465 and 250 <= y + h <= 266


def test_a_picture_full_of_colours_keeps_the_place_the_model_gave():
    a = np.random.default_rng(1).integers(0, 255, (300, 300, 4), np.uint8)
    assert pc_shot.edges(win_ocr.Picture(a), (50, 60, 100, 80)) == (50, 60, 100, 80)


class Bridge:
    """A page that can be moved: each call shows the next picture."""
    def __init__(self, desk):
        self.desk, self.calls = desk, []

    def call(self, op, timeout=0, **args):
        self.calls.append((op, args.get("to")))
        self.desk.at += 1 if args["to"] == "down" else -self.desk.at
        return {"moved": True, "was": 0}


class Desk:
    def __init__(self, pictures, browser=True):
        self.pictures, self.at, self.browser, self.bridge = pictures, 0, browser, Bridge(self)

    def in_sight(self, w):
        return contextlib.nullcontext()

    def whole_picture(self, w):
        return self.pictures[min(self.at, len(self.pictures) - 1)]

    def is_browser(self, w):
        return self.browser


class Client:
    """What pc_shot needs of pc_agent.PcClient; answers: what the model says to each picture."""
    _model, response_id = None, "x"

    def __init__(self, desk, answers, cfg=None, out=False):
        self.desk, self.answers, self.cfg, self.out, self.asked = desk, list(answers), {"pc_pictures": True, **(cfg or {})}, out, []

    def _ask_model(self, messages, schema, max_tokens=0):
        self.asked.append(messages)
        return self.answers.pop(0)

    def _wait(self, fn, *args, limit=0):
        return fn(*args)

    def _first_window(self):
        import pc_windows
        return pc_windows.Window(5, 1, "Brave", "brave", "Plausible", 1000, 50, 600, 400)

    def _kept_out(self, w):
        return self.out

    def _hides(self, w):
        return False


@pytest.fixture
def kept(monkeypatch, tmp_path):
    """Nothing goes to the clipboard or the pictures of whoever runs the tests."""
    out = {}
    monkeypatch.setattr(pc_shot, "folder", lambda: tmp_path)
    monkeypatch.setattr(pc_shot, "to_clipboard", lambda pixels, data: out.update(size=(pixels.shape[1], pixels.shape[0]), data=data) or True)
    return out


CARD = {"name": "Karte", "there": True, "bbox_2d": [250, 250, 750, 625]}
NOWHERE = {"name": "Karte", "there": False, "bbox_2d": [0, 0, 0, 0]}


def test_the_part_is_cut_out_saved_and_copied(kept, tmp_path):
    from PyQt6.QtGui import QImage
    c = Client(Desk([page()]), [CARD])
    done = pc_shot.take(c, pc_shot.wanted("Mach einen Screenshot von der Karte"))
    assert done.ok and done.picture.name == "Karte" and "Karte" in done.text
    file, = tmp_path.iterdir()
    assert file.name.startswith("Karte ") and QImage(str(file)).width() == kept["size"][0] and 300 <= kept["size"][0] <= 325 and 150 <= kept["size"][1] <= 175
    assert "Screenshot von der Karte" in str(c.asked[0][1]["content"][1])


def test_further_down_the_page_is_moved_until_it_is_in_sight(kept):
    empty = win_ocr.Picture(np.full((400, 600, 4), 250, np.uint8), 1000, 50)
    empty.pixels[5:9, 5:200, :3] = 9
    c = Client(Desk([empty, page()]), [NOWHERE, {**NOWHERE, "word": ""}, CARD])
    assert pc_shot.take(c, pc_shot.Wish("Screenshot von der Karte")).ok
    assert c.desk.bridge.calls == [("scroll", "down")]


def test_what_is_nowhere_is_asked_about_and_the_page_goes_back(kept, tmp_path):
    other = [win_ocr.Picture(np.full((400, 600, 4), n, np.uint8), 1000, 50) for n in (1, 2, 3, 4, 5, 6, 7)]
    c = Client(Desk(other), [NOWHERE, {**NOWHERE, "word": ""}] + [NOWHERE] * 5)
    done = pc_shot.take(c, pc_shot.Wish("Screenshot von der Karte"))
    assert not done.ok and done.text.endswith("?") and not list(tmp_path.iterdir()) and not kept
    assert c.desk.bridge.calls == [("scroll", "down")] * pc_shot.SCREENS + [("scroll", "=0")]


def test_a_program_is_not_moved(kept):
    c = Client(Desk([page()], browser=False), [NOWHERE, {**NOWHERE, "word": "Tabelle"}])
    assert not pc_shot.take(c, pc_shot.Wish("Screenshot von der Karte")).ok and not c.desk.bridge.calls


def test_the_whole_window_needs_no_model(kept):
    c = Client(Desk([page()]), [])
    done = pc_shot.take(c, pc_shot.wanted("Mach einen Screenshot vom Fenster"))
    assert done.ok and kept["size"] == (600, 400) and not c.asked


def test_without_eyes_it_is_the_whole_window_and_it_says_so(kept):
    c = Client(Desk([page()]), [], cfg={"pc_pictures": False})
    done = pc_shot.take(c, pc_shot.Wish("Screenshot von der Karte"))
    assert done.ok and kept["size"] == (600, 400) and not c.asked and len(done.text) > 60


def test_a_program_brepper_keeps_out_of_is_not_photographed(kept, tmp_path):
    done = pc_shot.take(Client(Desk([page()]), [], out=True), pc_shot.Wish("x", whole=True))
    assert not done.ok and not kept and not list(tmp_path.iterdir())


def test_the_bitmap_for_the_clipboard_is_the_same_picture():
    import io
    Image = pytest.importorskip("PIL.Image")             # only this test needs it, the program does not
    a = np.random.default_rng(2).integers(0, 255, (7, 5, 4), np.uint8)
    data = pc_shot.bitmap(a)
    back = np.array(Image.open(io.BytesIO(b"BM" + (14 + len(data)).to_bytes(4, "little") + bytes(4) + (54).to_bytes(4, "little") + data)).convert("RGB"))
    assert (back == a[..., 2::-1]).all()


def test_two_pictures_of_one_second_do_not_replace_each_other(tmp_path):
    a, b = pc_shot.save(b"1", 'Top: "Sources"?', tmp_path), pc_shot.save(b"2", 'Top: "Sources"?', tmp_path)
    assert a != b and open(a, "rb").read() == b"1" and "Top Sources" in a


def test_a_step_with_the_keys_of_windows_becomes_a_picture_by_name():
    goal = "Geh auf mydealz und mach einen Screenshot vom ersten Angebot"
    assert pc_shot.meant({"action": "press", "text": "win+shift+s"}, goal) and pc_shot.meant({"action": "hand", "text": "Screenshot: das erste Angebot"}, goal)
    assert not pc_shot.meant({"action": "press", "text": "ctrl+s"}, goal) and not pc_shot.meant({"action": "press", "text": "win+shift+s"}, "Öffne die Einstellungen")
    assert "ersten Angebot" in pc_shot.said_in({"action": "press", "text": "win+shift+s"}, goal)


def test_the_time_is_told_and_a_window_that_opened_is_not():
    now = pc_commands.run(pc_commands.match("Wie spät ist es"))
    assert now.tells
    c = pc_agent.PcClient.__new__(pc_agent.PcClient)
    c.steps, c._heard, c._goal = [("command", "öffne den Rechner", "Rechner ist offen.")], False, ""
    for outcome, goal, steps, heard in (("answered", "", c.steps, False), ("answered", "", [], True), ("done", "Öffne die Seite mydealz", [], False), ("done", "Geh auf mydealz und sag mir, was die Lampe kostet", [], True),
                                        ("done", "Vergleich mal, was davon gute Preise sind", [], True), ("stopped", "x", [], False), ("asked", "x", [], True), ("gave up", "x", [], True), ("refused", "x", [], True)):
        c.outcome, c._goal, c.steps = outcome, goal, steps
        assert c.worth_hearing is heard, (outcome, goal)


def test_a_word_that_was_misheard_is_taken_for_one_that_sounds_like_it(kept):
    said = "Mach mir mal ein Screenshot von dem Warfen, bitte."
    c = Client(Desk([page()]), [NOWHERE, {**CARD, "name": "Graph", "word": "Graphen"}])
    assert pc_shot.take(c, pc_shot.wanted(said)).picture.name == "Graph"
    assert pc_shot.sounds_like("Tabelle", "Screenshot von der Tabele") and not pc_shot.sounds_like("Werbung", said) and not pc_shot.sounds_like("Graph", "Screenshot von der Karte")
