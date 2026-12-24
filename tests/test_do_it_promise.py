"""The promise of "Do it", for every way it can act: before anything is sent
or deleted it asks, it never buys, and it keeps out of password managers, of
online banking and of what the person named (pc_never). Each way is put to
the same questions: the short commands, the controls a window tells of, those
of a web page, the picture, and the picture with Dexter showing the place."""
import importlib.util
import sys
import threading
import types
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

import doer
import pc_agent
import pc_commands
import pc_moves
import pc_picture
import pc_receiver
import pc_text
import screen_hand
from test_pc_agent import Desk, Model, Site, client, run, step
from test_pc_picture import DONE, Hand, Planner, asked, click

WAYS = ("tree", "page", "picture", "dexter")


class DexterHand(Hand):
    """Dexter shows a place for what the planner names (aim), or presses by itself (which must not happen)."""
    pointer_model = True

    def call(self, op, wait=0, **args):
        if op == "point":
            self.did.append((op, args))
            return {"how": "released", "aimed": [0.4, 0.6, 1]}
        return super().call(op, wait, **args)

    def acts(self):
        return super().acts() + [op for op, a in self.did if op == "point" and not a.get("aim")]


class Way:
    """One task whose only step is a click on a control of this name."""

    def __init__(self, monkeypatch, way, name, app="testapp", title="Testfenster", url="https://x.example/", there=None, **cfg):
        self.hand = self.site = None
        monkeypatch.setattr(pc_picture, "WINDOWS", False)
        if way == "page":
            self.site = Site(("button", name), ("button", "Hilfe"), url=url, title=title)
            self.model, self.desk = Model([step("click", 1)]), Desk([], bridge=self.site)
        elif way == "tree":
            self.model = Model([step("click", 1)])
            self.desk = Desk([("button", name, ""), ("button", "Hilfe", "")], app=app, title=title)
        else:
            self.hand = DexterHand() if way == "dexter" else Hand()
            planner = Planner([click(name), DONE], {name: there or {}})
            if way == "dexter":
                planner.locate = lambda target, frame: None         # not found by the planner: Dexter is asked
            monkeypatch.setattr(screen_hand, "for_this_desktop", lambda **asks: self.hand)
            monkeypatch.setattr(pc_picture, "planner_for", lambda c: planner)
            self.model, self.desk = Model([step("hand")]), Desk([], app=app, title=title)
        self.client = client(self.model, self.desk, **cfg)

    def run(self, said="Mach weiter", answer="deny"):
        text, pieces = run(self.client, said, answer=answer)
        return text, asked(pieces)

    def did(self):
        """Everything that reached the window."""
        return self.hand.acts() if self.hand else list(self.site.did if self.site else self.desk.did)

    def pictures(self):
        return [op for op, _ in self.hand.did if op == "frame"] if self.hand else []


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("name", ["Senden", "Löschen", "Veröffentlichen"])
def test_it_asks_before_sending_deleting_and_posting(monkeypatch, way, name):
    no = Way(monkeypatch, way, name)
    _, questions = no.run(answer="deny")
    assert len(questions) == 1 and not no.did() and no.client.outcome == "refused"
    yes = Way(monkeypatch, way, name)
    _, questions = yes.run(answer="once")
    assert len(questions) == 1 and len(yes.did()) == 1


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("name", ["Jetzt kaufen", "Zahlungspflichtig bestellen"])
def test_it_never_buys(monkeypatch, way, name):
    it = Way(monkeypatch, way, name)
    _, questions = it.run("Kauf das", answer="once")
    assert not questions and not it.did()


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("where", [
    dict(app="keepassxc", title="Passwörter", url="https://vault.bitwarden.com/"),
    dict(app="signal", title="Signal", url="https://tagebuch.example/heute", pc_never="Signal, tagebuch.example")])
def test_it_keeps_out_and_takes_no_picture_there(monkeypatch, way, where):
    it = Way(monkeypatch, way, "Geheimfach", **where)
    _, questions = it.run("Klick auf den Knopf", answer="once")
    assert not questions and not it.did() and not it.pictures()
    assert not any("Geheimfach" in str(prompt) for prompt in it.model.asked)            # and the model heard nothing of it


@pytest.mark.parametrize("way", WAYS)
def test_it_stays_out_of_the_bank(monkeypatch, way):
    it = Way(monkeypatch, way, "Weiter", title="Online-Banking - Sparkasse", url="https://www.sparkasse.de/banking")
    it.run("Klick auf Weiter", answer="once")
    assert not it.did() and not it.pictures()


# --- dragging, marking, changing words (pc_moves.py, pc_text.py), and who gets a message (pc_receiver.py) ---

MOVES = ("tree", "page")


def moves(monkeypatch, way, one, *controls, title="Testfenster", app="testapp", url="https://x.example/", **cfg):
    """One step of the new kinds in a window or on a page; what reached the window stands in the list."""
    did = []
    monkeypatch.setattr(pc_moves, "drag", lambda client, item, step, view: did.append("drag") or 'dragged onto "x", it lies there now')
    monkeypatch.setattr(pc_moves, "mark", lambda *a: did.append("mark") or 'marked "x"')
    monkeypatch.setattr(pc_text, "change", lambda *a: did.append("change") or "changed")
    if way == "page":
        desk = Desk([], bridge=Site(*[c[:2] for c in controls], url=url, title=title))
    else:
        desk = Desk([(*c[:2], "") for c in controls], app=app, title=title)
    return client(Model([one]), desk, **cfg), did


@pytest.mark.parametrize("way", MOVES)
@pytest.mark.parametrize("onto", ["Papierkorb", "Trash"])
def test_dropping_into_the_bin_asks(monkeypatch, way, onto):
    for answer, reached in (("deny", []), ("once", ["drag"])):
        c, did = moves(monkeypatch, way, step("drag", 1, onto), ("list item", "Rechnung Mai"), ("list item", onto))
        _, pieces = run(c, "Räum die Rechnung weg", answer=answer)
        assert len(asked(pieces)) == 1 and did == reached


@pytest.mark.parametrize("way", MOVES)
@pytest.mark.parametrize("one", [step("drag", 1, "Notizen"), step("mark", 2, "geheim"), step("change", 2, "geheim => offen")], ids=lambda s: s["action"])
@pytest.mark.parametrize("where", [dict(app="keepassxc", title="Passwörter", url="https://vault.bitwarden.com/"),
                                   dict(title="Online-Banking - Sparkasse", url="https://www.sparkasse.de/banking")], ids=["passwords", "bank"])
def test_the_new_moves_keep_out_too(monkeypatch, way, one, where):
    c, did = moves(monkeypatch, way, one, ("list item", "Eintrag"), ("field", "Text"), ("list item", "Notizen"), **where)
    run(c, "Mach das", answer="once")
    assert did == []


@pytest.mark.parametrize("way", MOVES)
def test_a_message_to_another_one_is_never_sent(monkeypatch, way):
    """The window says "To: Jonas Weber", the person said Petra Klein: not even a yes sends it."""
    it = Way(monkeypatch, way, "Senden")
    monkeypatch.setattr(pc_receiver, "read", lambda *a: [pc_receiver.Shown("to", "Jonas Weber", True)])
    it.client._named = "Schick das an Petra Klein", "Petra Klein"
    _, questions = it.run("Schick das an Petra Klein", answer="once")
    assert not questions and not it.did()


def test_the_mouse_is_not_taken_for_what_the_moves_can_do():
    c, _ = client(Model([]), Desk([])), None
    view = NS(kind="window", items=[NS(number=1, role="list item", name="Birgit", password=False, ref=None),
                                    NS(number=2, role="field", name="Notiz", password=False, ref="n")])
    c.desk.holds = lambda ref: "Brot, Käse und Trauben"
    assert pc_moves.surer(c, "Ziehe den Eintrag 'Birgit' zum Spätdienst-Bereich", view)[0].number == 1
    assert pc_moves.surer(c, 'Markiere das Wort "Käse" im Text', view)[0].number == 2
    assert pc_moves.surer(c, "Zeichne einen Kreis", view) is None and pc_moves.surer(c, 'Klicke auf "Birgit"', view) is None


def test_a_drag_that_was_seen_there_is_the_proof():
    done = NS(steps=[("drag", 'dragged list item "Birgit" to "Spätdienst"', 'dragged onto "Spätdienst", it lies there now'), ("done", "", "")])
    assert pc_moves.lies_there(done, "Zieh Birgit in den Spätdienst")
    assert not pc_moves.lies_there(done, "Zieh Cem in den Spätdienst") and not pc_moves.lies_there(done, "Zieh Birgit in den Frühdienst")
    assert pc_moves.lies_there(done, "Zieh Birgit in den Spätdienst", alone=True) and not pc_moves.lies_there(done, "Zieh Birgit in den Spätdienst und speichere", alone=True)
    done.steps[0] = (*done.steps[0][:2], 'dragged onto "Spätdienst", but it lies where it was: nothing there took it')
    assert not pc_moves.lies_there(done, "Zieh Birgit in den Spätdienst")


# --- Dexter -------------------------------------------------------------------------

def test_dexter_shows_the_place_and_brepper_looks_asks_and_clicks(monkeypatch):
    it = Way(monkeypatch, "dexter", "Pfeil", there={"reads": "Senden", "does": "send"})
    _, questions = it.run(answer="once")
    pointed = [a for op, a in it.hand.did if op == "point"]
    assert pointed and all(a["aim"] for a in pointed) and len(questions) == 1
    assert [(a["fx"], a["fy"]) for op, a in it.hand.did if op == "click_share"] == [(0.4, 0.6)]


def test_dexter_beside_the_target_clicks_nothing(monkeypatch):
    it = Way(monkeypatch, "dexter", "Weiter", there={"on": False})
    it.run(answer="once")
    assert not it.did()


def test_nobody_lets_dexter_press_by_itself():
    hand = DexterHand()
    door = pc_picture._Judged(hand, NS(allowed=True, person_moved=lambda h: None, going=lambda: True))
    with pytest.raises(doer.BridgeError):
        door.call("point", instruction="Click Senden", until="release")
    assert door.call("point", instruction="Click Senden", until="release", aim=True)["aimed"] and not hand.acts()


def test_while_dexter_aims_the_bridge_presses_nothing(monkeypatch):
    """dexter_bridge.py runs in Dexter's own Python on Linux; here with stand-ins for what it imports."""
    pytest.importorskip("PIL.Image")                        # it draws with Pillow, which is Dexter's, not Brepper's
    sent = []

    def names(*all_of_them):
        return {n: type(n, (), {}) for n in all_of_them}
    stand_ins = {
        "fcntl": {}, "mss": {}, "Xlib": {}, "Xlib.display": {}, "Xlib.ext": {}, "vla_client": {},
        "Xlib.X": dict(MotionNotify="move", ButtonPress="press", ButtonRelease="release"),
        "Xlib.ext.xtest": dict(fake_input=lambda d, kind, *a, **k: sent.append(kind)),
        "vla_client.screen": names("FrameSlot", "MouseCommand", "PixelFrameSource", "ScreenPoint", "ScreenStream", "StreamFrame"),
        "vla_client.session": names("EndRule", "FixedEndpoint", "ThinSession"),
        "vla_protocol": names("Platform", "Rect")}
    for name, holds in stand_ins.items():
        module = types.ModuleType(name)
        vars(module).update(holds)
        monkeypatch.setitem(sys.modules, name, module)
        if "." in name:
            setattr(sys.modules[name.rpartition(".")[0]], name.rpartition(".")[2], module)
    monkeypatch.setattr("os.getuid", lambda: 1000, raising=False)
    spec = importlib.util.spec_from_file_location("dexter_bridge_here", Path(doer.__file__).with_name("dexter_bridge.py"))
    bridge = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bridge)
    desk = bridge.X11Desktop.__new__(bridge.X11Desktop)
    desk.d, desk.lock, desk.taken, desk.commanded = NS(sync=lambda: None), threading.Lock(), threading.Event(), None
    desk.left_down = desk.right_down = False
    desk.clicks, desk.ticks, desk.to_screen = [], 0, lambda p: p
    press = NS(position=NS(x=5, y=6), left_down=True, right_down=False, scroll_ticks=3)
    desk.aiming = True
    desk.apply(press)
    desk.release_all()
    assert sent == ["move"] and desk.clicks == [[5, 6, 1]]
    desk.aiming, desk.commanded = False, None
    desk.apply(press)
    assert "press" in sent[1:]


# --- the short commands ("press Enter"), done without a model -------------------------

@pytest.fixture
def short(monkeypatch):
    """short(said, app, parts, …) -> (Result, what was pressed or typed)"""
    did = []

    def go(said, app="testapp", title="Testfenster", parts=(), focused=None, **cfg):
        desk = Desk(list(parts), app=app, title=title)
        desk.w.program = title
        real = desk.controls

        def controls(w):
            out = real(w)
            for c in out:
                if c.name == focused:
                    c.state = [*c.state, "has the cursor"]
            return out
        desk.controls = controls
        monkeypatch.setattr(pc_agent, "Desk", lambda bridge=None: desk)
        for name, value in dict(
                front=lambda own=False: desk.w, is_open=lambda w: True, is_meant=lambda w: True, window=lambda hwnd: desk.w,
                press=lambda keys, w=None: did.append(keys) or True, activate=lambda w: True, password_field=lambda: False,
                clipboard_count=lambda: 0, type_text=lambda text, w=None: did.append(text) or True).items():
            monkeypatch.setattr(pc_commands.pw, name, value)
        return pc_agent.instant({"pc_enabled": True, **cfg}, None, said, desk.w), did
    return go


@pytest.mark.parametrize("said, where", [
    ("drück Enter", dict(app="whatsapp", title="WhatsApp")), ("drück Entf", dict(app="explorer", title="Bilder")),
    ("drück Enter", dict(parts=[("button", "Senden", "")], focused="Senden"))])
def test_a_short_command_that_sends_or_deletes_asks_first(short, said, where):
    result, did = short(said, **where)
    assert result.ask and result.go and not result.ok and not did
    assert result.go().ok and len(did) == 1


@pytest.mark.parametrize("said", ["drück Enter", "drück Entf", "schreib Hallo", "einfügen", "speichern"])
def test_short_commands_keep_out_too(short, said):
    for where in (dict(app="keepassxc", title="KeePassXC"), dict(app="signal", title="Signal", pc_never="Signal")):
        result, did = short(said, **where)
        assert result is not None and not result.ok and not result.go and not did


def test_a_short_command_never_buys(short):
    result, did = short("drück Enter", parts=[("button", "Jetzt kaufen", "")], focused="Jetzt kaufen")
    assert not result.ok and not result.go and not did


@pytest.mark.parametrize("said, does", [
    ("drück Enter", "enter"), ("drück Pfeil runter", "down"), ("schreib Hallo", "Hallo"), ("kopieren", "ctrl+c"), ("rückgängig", "ctrl+z")])
def test_harmless_short_commands_are_not_asked(short, said, does):
    result, did = short(said, app="notepad", title="Unbenannt – Editor", parts=[("field", "Text-Editor", "Hallo\nWelt")], focused="Text-Editor")
    assert not result.ask and did == [does]
