"""A task that goes on while the person works somewhere else (pc_place.py). The desk here has several windows and a person
at it; every real key and click is noted with the window that was in front just then, which must be the task's."""
import contextlib
import dataclasses
import threading
import time
from types import SimpleNamespace as NS

import pytest

import bot
import pc_agent
import pc_open
import pc_place
import win_controls
from test_pc_agent import CFG, Model, step, yes


@dataclasses.dataclass
class Win:
    hwnd: int
    title: str
    exe: str = "testapp"
    program: str = "Testprogramm"
    pid: int = 1
    own: bool = False
    minimized: bool = False
    kind: str = ""


class Shown(list):
    texts, dialog, document, scrolls, places, partial = (), False, "", None, (), False


class Watch(pc_agent.Watch):
    """What the person does is said by the test; nothing of the real mouse and keys is read."""

    def start(self):
        return self

    def catch_up(self):
        pass


class Desk(pc_agent.Desk):
    """Windows in the order they lie, the one in front first. real: what the mouse and the keys did, and in which window."""
    keeps_place = True

    def __init__(self, bridge=None, parts=(("field", "Name", ""), ("button", "Weiter", "")), exe="testapp"):
        super().__init__(bridge)
        self.watch = Watch()
        self.lies = [Win(77, "Aufgabe", exe), Win(5, "Brief der Person", "word", "Word", 2)]
        self.parts = [dict(role=r, name=n, value=v) for r, n, v in parts]
        self.quiet, self.real, self.fronts, self.after = [], [], [], {}
        self.needs_mouse = set()
        self.menu = self.refuses = False
        self.meanwhile = lambda what: None                  # what the person does right when something is done

    # -- the person
    def goes_to(self, hwnd):
        """They click on another window."""
        self._lift(hwnd)
        self.watch.note({0x01}, True)
        time.sleep(0.02)                                    # (one tick of the clock)

    def _lift(self, hwnd):
        w = self.window(hwnd)
        self.lies = [w, *(x for x in self.lies if x is not w)]

    # -- the windows
    def instant(self, *a):
        return None

    def first_part(self, said):
        return None

    def why_not(self):
        return ""

    def beyond(self, w):
        return ""

    def front(self):
        return self.lies[0] if self.lies else None

    def window(self, hwnd):
        return next((w for w in self.lies if w.hwnd == hwnd), None)

    def windows(self):
        return list(self.lies)

    def activate(self, w):
        self.meanwhile("activate")
        if self.refuses or self.window(w.hwnd) is None:
            return False
        self._lift(w.hwnd)
        self.fronts.append(w.hwnd)
        return True

    def in_front(self, w):
        return self.front() is not None and self.front().hwnd == w.hwnd

    def belongs(self, a, b):
        return False

    def dialog_of(self, w):
        return None

    def menu_of(self, w):
        return self.menu

    def uncovered(self, w):
        return False

    def under_pointer(self, w):
        return self.in_front(w)

    def pointer(self):
        return lambda: self.real.append(("pointer back", None))

    def is_browser(self, w):
        return w.exe == "chrome"

    def page_ready(self, w):
        return self.is_browser(w) and self.bridge is not None

    def controls(self, w):
        return Shown(NS(number=i, role=p["role"], name=p["name"], value=p["value"], group="", hint="", password=False, state=[f'holds "{p["value"]}"'] if p["value"] else [], part=p)
                     for i, p in enumerate(self.parts, 1)) if w.hwnd == 77 else Shown()

    def holds(self, ref):
        return ref.part["value"]

    def text_of(self, w):
        return f"text of {w.title}"

    def picture(self, w):
        return b"jpeg of " + w.title.encode()

    # -- what is done
    def _by_hand(self, what):
        self.meanwhile(what)
        self.real.append((what, self.front().hwnd))

    def act(self, ref, action, text="", mouse=True):
        if not mouse and (action, ref.name) in self.needs_mouse:
            raise win_controls.NeedsMouse("needs the mouse")
        if mouse:
            self._by_hand((action, ref.name))
        else:
            self.quiet.append((action, ref.name))
        if action == "set":
            ref.part["value"] = text
        self.after.pop((action, ref.name), lambda: None)()
        return "value" if action == "set" else "invoke"

    def press(self, keys, w=None):
        self._by_hand(("press", keys))
        return True

    def type_text(self, text, w=None):
        for n in range(len(text)):                          # letter by letter, as pc_windows.type_text does
            if self.sure is not None and not self.sure():
                return False
            self._by_hand(("type", text[:n + 1]))
        return True

    def scroll(self, w, to, mouse=True):
        if mouse:
            self._by_hand(("wheel", to))
        return mouse

    def mark(self, ref, words, w):
        self._by_hand(("mark", words))
        return "marked"

    def launch(self, target, front=True):
        self.opened = target, front
        new = Win(9, "Neues Fenster", "neu", "Neu", 3)
        self.lies.insert(0, new)                            # programs come to the front by themselves
        return NS(ok=True, text="offen", window=new)


class Browser:
    """The extension with its tabs: `shown` is the one the window shows, `held` the task's."""

    def __init__(self, knows=True):
        self.knows, self.pages, self.shown, self.held, self.key = knows, {1: "Laden", 2: "Zeitung der Person"}, 1, None, ""
        self.did, self.window = [], None

    def connected(self):
        return True

    def clients(self):
        return [{"browser": "Chrome"}]

    def _place(self, tab):
        if tab not in self.pages:
            raise RuntimeError("That tab is closed.")
        return {"tab": tab, "title": self.pages[tab], "url": f"https://x.example/{tab}", "active": tab == self.shown}

    def call(self, op, timeout=10, hold=None, behind=None, **a):
        self.did.append((op, hold, {**a, **({"behind": behind} if behind is not None else {})}))
        if op == "hold":
            if not self.knows:
                raise RuntimeError("unknown request")
            self.key, self.held = "key", None if a.get("none") else a.get("tab") or self.shown
            return {"hold": "key", **(self._place(self.held) if self.held else {})}
        if hold is not None and hold != self.key:
            raise RuntimeError("The tab of this task is no longer held.")
        if op == "let_go":
            self.key = ""
            return {}
        if op == "tabs":
            return {"tabs": [{**self._place(t), "active": t == self.shown} for t in self.pages]}
        tab = self.held if hold else self.shown
        if op == "held":
            return self._place(tab)
        if op in ("open", "activate"):
            was = self.shown
            if op == "open":
                tab = max(self.pages) + 1
                self.pages[tab] = "Neue Seite"
            elif a.get("tab"):
                tab = a["tab"]
            if hold:
                self.held = tab
            if not behind:
                self.shown = tab
                if self.window is not None:
                    self.window.title = self.pages[tab] + " - Chrome"
            return {**self._place(tab), "was": was}
        if tab is None:
            raise RuntimeError("No page is open in the browser.")
        at = self._place(tab)
        if op == "tree":
            import json
            return {"tree": json.dumps({"url": at["url"], "title": at["title"], "below": 0, "controls": [{"id": 1, "kind": "button", "name": "Kaufrat", "state": []}, {"id": 2, "kind": "textbox", "name": "Suche", "state": []}]}), "place": at}
        if op == "text":
            return {"text": f"text of {at['title']}", "title": at["title"], "url": at["url"], "place": at}
        self.pages_done = [*getattr(self, "pages_done", []), (op, tab)]
        return {"changed": True, "how": "clicked", "rest": {"why": "quiet"}}


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(pc_agent, "SETTLE_S", (0.0, 0.1))
    monkeypatch.setattr(pc_place, "IDLE_S", 0.05)
    monkeypatch.setattr(pc_place, "ELSEWHERE_S", 0.1)
    monkeypatch.setattr(pc_place, "DRAWN_S", 0.0)
    monkeypatch.setattr(pc_place, "_touched", [0.0])
    monkeypatch.setattr(pc_place, "_wrote", [0.0])
    monkeypatch.setattr(pc_place, "speaking", None)
    pc_agent._ready.pop("tab", None)


def client(model, desk, **cfg):
    return pc_agent.PcClient({**CFG, **cfg}, None, front=77, model=model, desk=desk)


def run(c, said="Mach das"):
    pieces = list(c.stream([{"role": "user", "content": said}]))
    return "".join(p for p in pieces if isinstance(p, str)), pieces


def in_browser(knows=True):
    browser = Browser(knows)
    desk = Desk(browser, exe="chrome")
    browser.window = desk.window(77)
    desk.window(77).title = "Laden - Chrome"
    desk.window(77).program = "Google Chrome"
    return desk, browser


@contextlib.contextmanager
def placed(desk, said_behind=False, **cfg):
    """A task that has a place, without a model: the client as it is in the middle of a turn."""
    c = client(Model([]), desk, **cfg)
    c._watching, desk.watch.stops = True, False
    c.desk = place = pc_place.Place(desk, c, said_behind)
    place.front()
    try:
        yield place, c
    finally:
        place.close()


class Then(Model):
    """A model that something happens to while it thinks about the first step: the person goes somewhere else."""

    def __init__(self, happens, *a, **k):
        super().__init__(*a, **k)
        self.happens = happens

    def json(self, messages, schema, *a, **k):
        if schema not in (pc_agent.SORT_SCHEMA, pc_agent.GENERAL_SCHEMA, pc_agent.ANSWERS_SCHEMA):
            happens, self.happens = self.happens, None
            if happens:
                happens()
        return super().json(messages, schema, *a, **k)


def ref(desk, n):
    return NS(name=desk.parts[n - 1]["name"], part=desk.parts[n - 1])


def all_in(desk, hwnd):
    assert desk.real and all(at in (hwnd, None) for _, at in desk.real), desk.real


# ---------------------------------------------------------------- what ends a task and what does not
def test_the_mouse_clicks_and_keys_somewhere_else_do_not_end_a_task():
    desk = Desk()

    def person():
        desk.watch.note(set(), True)                        # the mouse moves
        desk.goes_to(5)
        desk.watch.note({0x41})                             # an "a" in their letter
        desk.watch.note({0xA2, 0x11, 0x43})                 # Ctrl+C
    c = client(Then(person, [step("type", 1, "Mika"), step("click", 2), step("done", text="Mika")], [yes("Mika", "Fertig.")]), desk)
    text, _ = run(c)
    assert (c.outcome, text) == ("done", "Fertig.") and desk.parts[0]["value"] == "Mika"
    assert desk.quiet == [("set", "Name"), ("click", "Weiter")] and desk.real == [] and desk.fronts == [] and desk.front().hwnd == 5


def test_with_stop_in_the_settings_a_touch_ends_it_as_before():
    desk = Desk()
    c = client(Then(lambda: setattr(desk.watch, "taken", True), [step("click", 2)]), desk, pc_on_touch="stop")
    text, _ = run(c)
    assert c.outcome == "stopped" and "took over" in text and desk.watch.stops and not desk.real


@pytest.mark.parametrize("keys, ends", [({0x1B}, True), ({0x1B, 0xA2, 0x11}, False), ({0x1B, 0x12}, False), ({0x0D}, False), ({0x01}, False)])
def test_esc_ends_it_in_whatever_window(keys, ends):
    desk = Desk()

    def person():
        desk.goes_to(5)
        desk.watch.note(keys)
    c = client(Then(person, [step("click", 2), step("done", text="Aufgabe")], [yes("Aufgabe")]), desk)
    text, _ = run(c)
    assert (c.outcome == "stopped") is ends and ("Stopped" in text) is ends and (desk.quiet == []) is ends


def test_the_watch_tells_typing_from_going_somewhere_else():
    assert pc_place.types({0x41}) and pc_place.types({0x0D}) and pc_place.types({0xA0, 0x10, 0x41}) and pc_place.types({0x11, 0xA2, 0x56})
    assert pc_place.types({0x11, 0xA2, 0x12, 0xA5, 0x51})                                       # AltGr+Q: an @
    for keys in ({0x12, 0xA4, 0x09}, {0x5B, 0x44}, {0x11, 0xA2, 0x09}, {0x11, 0xA2, 0x43}, {0x11, 0xA2, 0x54}, {0x10, 0xA0}, {0xAF}, {0x01}, {0x1B}, {0x74}):
        assert not pc_place.types(keys), keys


def test_what_they_type_into_the_window_of_the_task_makes_it_wait_and_look_again():
    desk = Desk()

    def person():
        desk.parts[0]["value"] = "Ada"
        desk.watch.note({0x41})
    m = Then(person, [step("type", 1, "Mika"), step("click", 2), step("done", text="Ada")], [yes("Ada")])
    c = client(m, desk)
    run(c)
    assert c.outcome == "done" and desk.parts[0]["value"] == "Ada"                              # not written over by what was thought of before
    assert "wrote something in this window themselves" in str(m.asked[1]) and 'holds "Ada"' in str(m.asked[1])


def test_a_window_of_the_task_that_they_close_ends_it():
    desk = Desk()
    c = client(Then(lambda: (desk.goes_to(5), desk.lies.pop()), [step("click", 2)] * 4), desk)
    text, _ = run(c)
    assert c.outcome == "stopped" and "was closed" in text and not desk.quiet and not desk.real


# ---------------------------------------------------------------- a turn at the mouse and the keys
def test_what_needs_the_mouse_takes_a_turn_and_gives_their_window_back():
    desk = Desk()
    desk.needs_mouse.add(("click", "Weiter"))
    with placed(desk) as (place, _):
        desk.goes_to(5)
        place.act(ref(desk, 2), "click")
        assert desk.real == [(("click", "Weiter"), 77), ("pointer back", None)]
        assert desk.fronts == [77, 5] and desk.front().hwnd == 5
        place.press("ctrl+s", desk.window(77))
        place.type_text("Hallo", desk.window(77))
        place.scroll(desk.window(77), "down")
        all_in(desk, 77)
        assert desk.front().hwnd == 5


def test_a_turn_waits_until_they_pause_and_says_so(monkeypatch):
    monkeypatch.setattr(pc_place, "SAY_AFTER_S", 0.2)
    desk, busy = Desk(), threading.Event()

    def person():
        desk.goes_to(5)

        def works():
            end = time.monotonic() + 0.8
            while time.monotonic() < end:
                desk.watch.note({0x41})
                time.sleep(0.01)
            busy.set()
        threading.Thread(target=works, daemon=True).start()
    desk.meanwhile = lambda what: None if busy.is_set() else pytest.fail(f"{what} while they type")
    c = client(Then(person, [step("press", text="ctrl+s"), step("done", text="Aufgabe")], [yes("Aufgabe")]), desk)
    _, pieces = run(c)
    assert c.outcome == "done" and any("until you pause" in p.text for p in pieces if isinstance(p, bot.Progress))
    all_in(desk, 77)
    assert desk.front().hwnd == 5


def test_the_time_spent_waiting_for_them_is_no_time_the_step_took(monkeypatch):
    desk = Desk()
    with placed(desk) as (place, c):
        desk.goes_to(5)
        until = time.monotonic() + 0.6
        monkeypatch.setattr(desk.watch, "idle", lambda: 0.0 if time.monotonic() < until else 9.0)
        assert c._wait(place.press, "ctrl+s", limit=0.2) is True
        all_in(desk, 77)


@pytest.mark.parametrize("when", ["activate", ("press", "ctrl+a")])
def test_who_begins_to_type_again_gets_the_window_back_and_nothing_goes_into_it(when):
    """They pause, the task takes the front, and just then they go on typing."""
    desk = Desk()
    with placed(desk) as (place, _):
        desk.goes_to(5)

        def person(what):
            if what == when and desk.meanwhile is person:
                desk.meanwhile = lambda what: None
                desk.watch.note({0x41})
                typed.append((time.monotonic(), len(desk.real)))
        typed, times = [], []
        desk.meanwhile, by_hand = person, desk._by_hand
        desk._by_hand = lambda what: (by_hand(what), times.append(time.monotonic()))
        with contextlib.suppress(RuntimeError), place.turn():
            place.press("ctrl+a", desk.window(77))
            place.type_text("Hallo", desk.window(77))
        assert all(at in (77, None) for _, at in desk.real) and desk.front().hwnd == 5
        if when == "activate":                              # given back at once, and done in a later pause
            assert desk.fronts == [77, 5, 77, 5] and times[0] - typed[0][0] >= pc_place.ELSEWHERE_S and (("type", "Hallo"), 77) in desk.real
        else:                                               # broken off
            assert not any(isinstance(what, tuple) and what[0] == "type" for what, _ in desk.real)


def test_a_letter_of_the_person_ends_our_typing_in_the_middle_of_a_word():
    desk = Desk()
    with placed(desk) as (place, _):
        desk.goes_to(5)
        desk.meanwhile = lambda what: desk.watch.note({0x41}) if what == ("type", "Hal") else None
        with contextlib.suppress(RuntimeError):
            assert not place.type_text("Hallo", desk.window(77))
        assert [what[1] for what, _ in desk.real if isinstance(what, tuple)] == ["H", "Ha", "Hal"] and desk.front().hwnd == 5


def test_a_browser_that_does_not_show_the_tasks_tab_gets_no_keys():
    desk, browser = in_browser()
    with placed(desk) as (place, _):
        place.line.take()
        browser.shown = 2
        call = browser.call
        browser.call = lambda op, **a: {"tab": 1, "was": 2} if op == "activate" else call(op, **a)
        with pytest.raises(RuntimeError, match="does not come to the front"):
            place.press("enter", desk.window(77))
        assert not any(what != "pointer back" for what, _ in desk.real) and browser.shown == 2


def test_a_window_that_comes_up_between_two_keys_gets_none_of_them():
    desk = Desk()
    with placed(desk) as (place, _):
        desk.goes_to(5)
        desk.meanwhile = lambda what: desk.goes_to(5) if what == ("press", "ctrl+a") and desk.real.append(("they went back", None)) is None else None
        with pytest.raises(RuntimeError, match="something else"), place.turn():
            desk.meanwhile, person = lambda what: None, desk.meanwhile
            place.press("ctrl+a", desk.window(77))
            person(("press", "ctrl+a"))
            place.type_text("Hallo", desk.window(77))
        assert not any(isinstance(what, tuple) and what[0] == "type" for what, _ in desk.real)
        all_in(desk, 77)
        assert desk.front().hwnd == 5


def test_a_window_that_does_not_come_to_the_front_gets_no_keys_and_neither_does_the_one_in_front():
    desk = Desk()
    with placed(desk) as (place, _):
        desk.goes_to(5)
        desk.refuses = True
        for step_ in (lambda: place.press("enter", desk.window(77)), lambda: place.type_text("x", desk.window(77)), lambda: place.act(ref(desk, 2), "right")):
            with pytest.raises(RuntimeError, match="does not come to the front"):
                step_()
        assert desk.real == [] or all(what == "pointer back" for what, _ in desk.real)


def test_keys_for_a_window_the_task_is_not_in_any_more_are_not_pressed():
    desk = Desk()
    with placed(desk) as (place, _):
        with pytest.raises(RuntimeError, match="window changed"):
            place.press("enter", desk.window(5))
        assert desk.real == []


def test_brepper_itself_in_front_gets_no_keys_either():
    """front() leaves out Brepper's own windows; the keys would go into them all the same."""
    desk = Desk()
    answer = {"front": True}
    desk.in_front = lambda w: not answer["front"] and Desk.in_front(desk, w)
    real = desk.activate
    desk.activate = lambda w: answer.update(front=False) or real(w)
    with placed(desk) as (place, _):
        place.press("enter", desk.window(77))
        assert desk.fronts == [77] and not answer["front"]


def test_while_they_dictate_no_turn_begins(monkeypatch):
    desk, said = Desk(), {"speaking": True}
    monkeypatch.setattr(pc_place, "speaking", lambda: said["speaking"])
    threading.Timer(0.4, said.update, kwargs={"speaking": False}).start()
    with placed(desk) as (place, _):
        began = time.monotonic()
        place.press("ctrl+s", desk.window(77))
        assert time.monotonic() - began > 0.3


def test_an_open_menu_keeps_the_front_for_the_step_in_it():
    desk = Desk()
    desk.needs_mouse.update({("click", "Weiter"), ("click", "Name")})
    with placed(desk) as (place, _):
        desk.goes_to(5)
        desk.menu = True
        place.act(ref(desk, 2), "click")
        assert desk.front().hwnd == 77 and place.front().hwnd == 77
        place.act(ref(desk, 1), "click")                    # the entry; the menu closes with it
        desk.menu = False
        assert place.front().hwnd == 77 and desk.front().hwnd == 5
        all_in(desk, 77)


def test_a_person_at_the_task_itself_has_it_done_as_ever():
    desk = Desk()
    with placed(desk) as (place, _):
        place.act(ref(desk, 2), "click")                    # with the mouse, as it always went
        place.press("enter", desk.window(77))
        assert desk.fronts == [] and [w for w, _ in desk.real] == [("click", "Weiter"), ("press", "enter")]
        desk.watch.note(set(), True)                        # the mouse moves just now: the button is pressed without it
        place.act(ref(desk, 2), "click")
        assert desk.quiet == [("click", "Weiter")]


# ---------------------------------------------------------------- whose window came to the front
def test_a_window_that_came_after_our_step_is_the_tasks_and_one_after_a_click_is_theirs():
    desk = Desk()
    with placed(desk) as (place, _):
        place.begins()
        desk.lies.insert(0, Win(8, "Speichern unter"))
        assert place.front().hwnd == 8 and not place.away()
        desk.goes_to(5)
        assert place.front().hwnd == 8 and place.away()
        desk.lies.remove(desk.window(8))                    # closed: the one before it
        assert place.front().hwnd == 77


def test_a_dialog_that_comes_up_behind_their_window_gets_out_of_their_way():
    desk = Desk()
    with placed(desk) as (place, _):
        desk.goes_to(5)
        place.begins()
        desk.lies.insert(0, Win(8, "Wirklich?"))            # of the same program, over their letter
        assert place.front().hwnd == 8 and desk.front().hwnd == 5
        place.begins()
        desk.lies.insert(0, Win(6, "Anruf", "teams", "Teams", 4))
        assert place.front().hwnd == 8 and desk.front().hwnd == 6                               # none of ours: left where it is


def test_a_program_opened_while_they_are_elsewhere_stays_behind():
    desk = Desk()
    with placed(desk) as (place, _):
        desk.goes_to(5)
        place.launch(NS(kind="program"))
        assert desk.opened[1] is False and place.front().hwnd == 9 and desk.front().hwnd == 5


def test_who_writes_in_the_window_they_spoke_in_keeps_it_when_a_program_opens():
    """"Open the calculator and work out ...", and they go on with their letter: 45 letters of it went into the calculator."""
    desk = Desk()
    with placed(desk) as (place, _):
        desk.watch.typed = desk.watch.acted = time.monotonic()
        began = time.monotonic()
        place.launch(NS(kind="program"))
        assert time.monotonic() - began >= pc_place.IDLE_S      # not in the middle of a word
        assert desk.opened[1] is False and desk.front().hwnd == 77 and place.front().hwnd == 9 and place.elsewhere


def test_who_only_waits_for_it_sees_the_program_in_front():
    desk = Desk()
    with placed(desk) as (place, _):
        place.launch(NS(kind="program"))
        assert desk.opened[1] is True and desk.front().hwnd == 9


@pytest.mark.parametrize("clicks", [False, True])
def test_a_program_that_takes_the_front_later_gives_it_back_unless_they_went_there_themselves(clicks, monkeypatch):
    monkeypatch.setattr(pc_place, "SETTLES_S", 0.05)
    desk = Desk()

    def slow(target, front=True):
        new = Win(9, "Neues Fenster", "neu", "Neu", 3)
        desk.lies.append(new)
        return NS(ok=True, text="offen", window=new)
    desk.launch = slow
    with placed(desk) as (place, _):
        desk.goes_to(5)
        place.launch(NS(kind="program"))
        assert desk.front().hwnd == 5
        if clicks:
            desk.goes_to(9)
        else:
            desk._lift(9)                                   # a second after its window was there
        time.sleep(0.15)
        assert desk.front().hwnd == (9 if clicks else 5)
        place._guard = None


def test_the_hooks_tell_that_somebody_writes_and_the_speech_key_ends_that():
    letter, blank, copy, f5 = NS(char="a"), NS(name="space"), NS(char="\x03"), NS(name="f5")
    for key, writing in ((letter, True), (blank, True), (copy, False), (f5, False), (None, False)):
        pc_place._wrote[0] = 0.0
        pc_place.touched(key)
        assert (pc_place._wrote[0] > 0) is writing, key
    pc_place.touched(letter)
    desk = Desk()
    with placed(desk) as (place, _):
        assert place.comes() == "window"
        pc_place.touched(NS(name="shift"), speaks=True)
        assert place.comes() is False


def test_who_writes_in_a_page_keeps_its_tab():
    desk, browser = in_browser()
    with placed(desk) as (place, _):
        pc_place.touched(NS(char="a"))
        assert place.comes() == "tab"


def test_during_a_question_what_they_do_is_noted_but_does_not_count_against_the_task():
    desk = Desk()
    with placed(desk) as (place, _):
        place.begins()
        with desk.watch.asking():
            desk.goes_to(5)
            desk.watch.note({0x1B})
        assert not desk.watch.taken and place.front().hwnd == 77 and place.away()


# ---------------------------------------------------------------- the tab
def test_a_task_in_a_page_goes_on_in_its_tab_while_they_read_another_one():
    desk, browser = in_browser()

    def person():
        browser.shown = 2
        desk.window(77).title = "Zeitung der Person - Chrome"
        desk.watch.note({0x01}, True)
    m = Then(person, [step("click", 1), step("done", text="text of Laden")], [yes("text of Laden")])
    c = client(m, desk)
    run(c)
    assert c.outcome == "done" and browser.pages_done == [("click", 1)] and browser.shown == 2 and desk.fronts == [] and desk.real == []
    assert all("Zeitung" not in str(a) for a in m.asked)                                        # nothing of their page went to the model
    assert browser.did[-1][0] == "let_go"


def test_keys_for_a_page_nobody_sees_are_pressed_with_its_tab_in_front_and_theirs_comes_back():
    desk, browser = in_browser()
    seen = []
    desk.meanwhile = lambda what: seen.append((what, browser.shown))
    with placed(desk) as (place, _):
        place.line.take()
        browser.shown = 2
        desk.goes_to(5)
        place.press("pagedown", desk.window(77))
        assert (("press", "pagedown"), 1) in seen and desk.real[0] == (("press", "pagedown"), 77)
        assert browser.shown == 2 and desk.front().hwnd == 5


def test_the_window_is_not_read_while_it_shows_their_tab():
    desk, browser = in_browser()
    with placed(desk) as (place, _):
        place.line.take()
        assert place.text_of(desk.window(77)) and place.picture(desk.window(77))
        browser.shown = 2
        for read in (place.text_of, place.controls):
            with pytest.raises(RuntimeError, match="not the one in front"):
                read(desk.window(77))
        assert place.picture(desk.window(77)) == b"" and place.same_page("Laden", desk.window(77)) and place.front().title.startswith("Laden")
        with place.in_sight(desk.window(77)):
            assert browser.shown == 1 and place.picture(desk.window(77))
        assert browser.shown == 2


@pytest.mark.parametrize("said, behind", [("Öffne im Hintergrund die Seite x.example/neu", "tab"), ("Öffne die Seite x.example/neu", False)])
def test_pages_open_in_the_background_when_that_was_said(said, behind):
    desk, browser = in_browser()
    desk.launch = lambda target, **kw: pc_agent.Desk.launch(desk, target, **kw)
    c = client(Model([step("open", text="https://x.example/neu"), step("done", text="text of Neue Seite")], [yes("text of Neue Seite")]), desk)
    real = pc_open._browser_window
    pc_open._browser_window = lambda bridge: desk.window(77)
    activate, pc_open.pc_windows.activate = pc_open.pc_windows.activate, desk.activate
    try:
        run(c, said)
    finally:
        pc_open._browser_window, pc_open.pc_windows.activate = real, activate
    opened = next(a for op, _, a in browser.did if op == "open")
    assert c.outcome == "done" and opened["behind"] == behind and browser.shown == (1 if behind else 3) and desk.fronts == ([] if behind else [77])


def test_their_closing_the_tab_ends_the_task_and_no_other_page_is_touched(monkeypatch):
    monkeypatch.setattr(pc_place, "JUST_NOW_S", 0.0)
    desk, browser = in_browser()

    def person():
        browser.shown = 2
        del browser.pages[1]
        desk.watch.note({0x01}, True)
    c = client(Then(person, [step("click", 1)] * 3), desk)
    text, _ = run(c)
    assert c.outcome == "stopped" and "was closed" in text and not getattr(browser, "pages_done", [])


def test_an_extension_from_before_works_as_it_did_and_a_click_in_the_browser_ends_the_task():
    desk, browser = in_browser(knows=False)
    c = client(Model([step("click", 1), step("done", text="text of Laden")], [yes("text of Laden")]), desk)
    run(c)
    assert c.outcome == "done" and browser.pages_done == [("click", 1)] and not any(h for _, h, _ in browser.did)
    desk, browser = in_browser(knows=False)

    def person():
        browser.shown = 2
        desk.watch.note({0x01}, True)
    c = client(Then(person, [step("click", 1)]), desk)
    text, _ = run(c)
    assert c.outcome == "stopped" and "took over" in text and not getattr(browser, "pages_done", [])


def test_the_tab_they_spoke_in_is_the_tasks_also_when_they_left_it_before_it_began(monkeypatch):
    desk, browser = in_browser()
    pc_agent._ready["tab"] = 77, 1, time.monotonic()
    browser.shown = 2
    c = client(Model([step("click", 1), step("done", text="text of Laden")], [yes("text of Laden")]), desk)
    run(c)
    assert browser.pages_done == [("click", 1)] and browser.shown == 2


def test_open_tabs_are_told_with_the_tasks_own_as_the_active_one():
    desk, browser = in_browser()
    with placed(desk) as (place, _):
        place.line.take()
        browser.shown = 2
        assert [t["tab"] for t in place.bridge.call("tabs")["tabs"] if t["active"]] == [1]


# ---------------------------------------------------------------- the picture, and the hand that goes by it
class Hand:
    """screen_hand.ScreenHand, as far as it matters who has the front while it works."""

    def __init__(self, desk, browser):
        self.desk, self.browser, self.did, self.shows = desk, browser, [], None

    def call(self, op, *wait, **args):
        self.did.append((op, self.desk.front().hwnd, self.browser.shown))
        return {"how": "clicked"}

    def close(self):
        pass


def test_every_grip_of_the_hand_is_made_with_the_tasks_window_and_tab_in_front():
    desk, browser = in_browser()
    with placed(desk) as (place, _):
        place.line.take()
        browser.shown = 2
        desk.goes_to(5)
        hand = pc_place.Turns(Hand(desk, browser), place, desk.window(77))
        assert hand.shows() is False                        # it is not to bring the window up by itself
        for op in ("frame", "click_at", "wheel", "keys"):
            hand.call(op)
            assert hand.did[-1] == (op, 77, 1) and desk.front().hwnd == 5 and browser.shown == 2
        for op in ("grab", "drag", "let_go"):               # held down in between: one turn from grab to let go
            hand.call(op)
            assert hand.did[-1] == (op, 77, 1) and (desk.front().hwnd == 77) is (op != "let_go")
        assert browser.shown == 2


def test_the_hand_does_nothing_when_the_window_does_not_come_up_or_the_person_goes_on():
    desk, browser = in_browser()
    with placed(desk) as (place, _):
        desk.goes_to(5)
        desk.refuses = True
        hand = pc_place.Turns(Hand(desk, browser), place, desk.window(77))
        assert "does not come to the front" in hand.call("click_at")["busy"] and "busy" in hand.call("grab") and hand.did == []


def test_what_a_click_did_to_a_picture_nobody_sees_is_not_taken_for_nothing():
    """A map that comes nearer: it would be clicked again and again."""
    desk, browser = in_browser()
    tree = browser.call

    def call(op, **a):
        r = tree(op, **a)
        if op == "tree":
            r["tree"] = r["tree"].replace("Kaufrat", "Vergr\\u00f6\\u00dfern")
        return r
    browser.call = call

    def person():
        browser.shown = 2
        desk.goes_to(5)
    m = Then(person, [step("click", 1), step("done", text="text of Laden")], [yes("text of Laden")])
    c = client(m, desk)
    run(c, "Zoom die Karte näher ran")
    assert c.steps[0][0] == "click" and "cannot be seen just now" in c.steps[0][2] and browser.pages_done == [("click", 1)]


def test_a_look_that_decides_brings_the_page_up_and_one_in_passing_does_not():
    desk, browser = in_browser()
    with placed(desk) as (place, _):
        place.line.take()
        browser.shown = 2
        desk.goes_to(5)
        assert place.picture(desk.window(77)) == b"" and desk.fronts == []
        assert b"Laden" in place.seen(desk.window(77)) and desk.fronts == [77, 5] and browser.shown == 2


def test_a_screenshot_and_an_answer_are_of_the_tasks_page_and_not_of_the_one_they_went_to(monkeypatch):
    import pc_shot
    desk, browser = in_browser()
    shown = []
    desk.whole_picture = lambda w: shown.append((w.hwnd, browser.shown, desk.front().hwnd)) or "a picture"
    with placed(desk) as (place, c):
        place.line.take()
        browser.shown = 2
        desk.goes_to(5)
        assert pc_shot.grab(c, place.window(77)) == "a picture" and shown == [(77, 1, 77)] and browser.shown == 2 and desk.front().hwnd == 5
        assert c._front_text() == "text of Laden"
        "".join(p for p in c._look("Was steht hier?", pc_agent.Talk()) if isinstance(p, str))
        assert "text of Laden" in str(c._model.asked) and "Zeitung" not in str(c._model.asked)


# ---------------------------------------------------------------- the words
@pytest.mark.parametrize("said, rest", [
    ("Öffne im Hintergrund wikipedia.de", "Öffne wikipedia.de"), ("Im Hintergrund, öffne bitte wikipedia.de", "Öffne bitte wikipedia.de"),
    ("Such im Hintergrund nach einem Rezept.", "Such nach einem Rezept."), ("Open wikipedia.org in the background", "Open wikipedia.org"),
    ("Open localhost/list in the background, then write butter there", "Open localhost/list, then write butter there"),
    ("Mach mir bitte einfach im Hintergrund die Zeitung auf", "Mach mir die Zeitung auf")])
def test_in_the_background_is_said_of_the_work(said, rest):
    assert pc_place.behind(said) == (rest, True)


@pytest.mark.parametrize("said", ["Welche Programme laufen im Hintergrund?", "Was ist das für ein Berg im Hintergrund?", "Beende die Prozesse, die im Hintergrund laufen",
                                  "Such ein Foto mit einem Berg im Hintergrund", "Im Hintergrund", "Öffne wikipedia.de", ""])
def test_and_not_of_a_picture_or_of_programs(said):
    assert pc_place.behind(said) == (said, False)


def test_stop_said_alone_is_the_end_of_a_task_and_nothing_else_is():
    for words in ("Stopp", "Stop!", "Stopp bitte", "Hör auf", "hör bitte damit auf", "Brich ab", "Brich das ab", "Abbrechen", "cancel that", "Lass es", "Halt, stopp".replace("Halt, ", "")):
        assert pc_place.says_end(words), words
    for words in ("Stopp die Musik", "Halte das Video an", "Lass das Fenster offen", "Brich den Upload ab und geh zurück", "Stop at the red light", ""):
        assert not pc_place.says_end(words), words
